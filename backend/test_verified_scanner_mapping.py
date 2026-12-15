from uuid import UUID

import pytest
from fastapi import HTTPException
from backend import gaz

EMPLOYEE=UUID("00000000-0000-0000-0000-000000000001")
DEVICE=UUID("00000000-0000-0000-0000-000000000002")

def payload(**kw):
    return gaz.VerifiedPinMapping(**dict(
        {"employee_id":EMPLOYEE,"device_id":DEVICE,"pin":"007",
         "hr_staff_id":"AA-001","evidence_reference":"Verified GAZ scanner register",
         "confirmed":True},**kw))

def test_unconfirmed_mapping_rejected(monkeypatch):
    monkeypatch.setattr(gaz,"map_pin",lambda *a: pytest.fail("Must not map without confirmation"))
    with pytest.raises(HTTPException) as err:
        gaz.verified_mapping(payload(confirmed=False),"test-actor")
    assert err.value.status_code==400

def test_exact_hr_id_and_pin_preserved(monkeypatch):
    calls=[]
    monkeypatch.setattr(gaz,"map_pin",lambda *a: calls.append(a) or {"mapped":True})
    assert gaz.verified_mapping(payload(),"test-actor")=={"mapped":True}
    assert calls[0][2:]==(EMPLOYEE,DEVICE,"007","001","Verified GAZ scanner register")

def test_invalid_hr_id_rejected(monkeypatch):
    monkeypatch.setattr(gaz,"map_pin",lambda *a: pytest.fail("Invalid ID must not map"))
    with pytest.raises(HTTPException) as err:
        gaz.verified_mapping(payload(hr_staff_id="AA-abc"),"test-actor")
    assert err.value.status_code==400
