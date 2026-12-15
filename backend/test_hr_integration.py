from datetime import date, datetime, timezone
from uuid import UUID

import pytest
from fastapi import HTTPException
from backend import hr_integration as h

ACTOR="00000000-0000-0000-0000-000000000001"
READ="r"*40
WRITE="w"*40

@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("GAZ_HR_INTEGRATION_ENABLED","true")
    monkeypatch.setenv("GAZ_HR_INTEGRATION_READ_TOKEN",READ)
    monkeypatch.setenv("GAZ_HR_INTEGRATION_WRITE_TOKEN",WRITE)
    monkeypatch.setenv("GAZ_HR_INTEGRATION_SUBJECT",ACTOR)

def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("GAZ_HR_INTEGRATION_ENABLED",raising=False)
    with pytest.raises(HTTPException) as e:
        h.authorize("read","Bearer "+READ)
    assert e.value.status_code==503

def test_scoped_credentials(configured):
    assert h.authorize("read","Bearer "+READ)==ACTOR
    assert h.authorize("write","Bearer "+WRITE)==ACTOR
    for scope,token in [("read",WRITE),("write",READ),("read","wrong")]:
        with pytest.raises(HTTPException) as e:
            h.authorize(scope,"Bearer "+token)
        assert e.value.status_code==401

def test_equal_credentials_rejected(configured,monkeypatch):
    monkeypatch.setenv("GAZ_HR_INTEGRATION_WRITE_TOKEN",READ)
    with pytest.raises(HTTPException) as e:
        h.credentials("read")
    assert e.value.status_code==503

@pytest.mark.parametrize("value",["AA-001","1.0"," 001","١",""])
def test_invalid_external_id(value):
    with pytest.raises(HTTPException):
        h.external_id(value)

def test_leading_zero_preserved():
    assert h.external_id("001")=="001"

def test_export_minimizes_data_and_excludes_unresolved():
    row={"id":UUID(ACTOR),"employee_id":UUID(ACTOR),"hr_staff_id":"001","occurred_at":datetime(2026,12,15,6,tzinfo=timezone.utc),"branch":"Head Office","work_date":date(2026,12,15),"interpretation":"check_in","processing_status":"policy_derived","device_pin":"999","email":"private@example.test"}
    records,excluded=h.export_observations([row,{**row,"employee_id":None},{**row,"interpretation":"duplicate_scan"},{**row,"processing_status":"pending"}])
    assert excluded==3
    assert records==[{"event_id":ACTOR,"hr_staff_id":"001","occurred_at":"2026-12-15T09:00:00+03:00","work_date":date(2026,12,15),"event_type":"check_in","station":"Head Office","verification":"policy_derived_observation"}]

def test_leave_event_and_replay():
    body=h.Change(event_id="leave-1",hr_staff_id="001",kind="leave",status="approved",effective_date=date(2026,12,15),end_date=date(2026,12,16))
    payload=h.change_payload(body)
    assert payload["hr_staff_id"]=="001"
    assert h.duplicate_response(payload,payload)["duplicate"] is True
    with pytest.raises(HTTPException) as e:
        h.duplicate_response(payload,{**payload,"status":"cancelled"})
    assert e.value.status_code==409

def test_employment_and_invalid_leave():
    body=h.Change(event_id="emp-1",hr_staff_id="001",kind="employment",status="inactive",effective_date=date(2026,12,15))
    assert h.change_payload(body)["status"]=="inactive"
    for values in [{"kind":"leave","status":"approved"},{"kind":"employment","status":"approved"},{"end_date":date(2026,12,16)}]:
        with pytest.raises(HTTPException):
            h.change_payload(body.model_copy(update=values))
