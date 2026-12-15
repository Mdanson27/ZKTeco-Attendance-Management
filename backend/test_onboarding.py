from contextlib import contextmanager
from uuid import uuid4
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from . import onboarding as ob
from .receiver import app

HEADER=",".join(ob.HEADERS)+"\n"
STATION,DEPT,DEVICE=uuid4(),uuid4(),uuid4()
def refs():
    return {"stations":[{"id":STATION,"code":"HQ","name":"Head office"}],
            "departments":[{"id":DEPT,"name":"Finance"}],
            "scanners":[{"id":DEVICE,"serial_number":"SCAN1","label":"Front","branch_id":STATION}],
            "employees":[],"hr_ids":[],"pins":[],"emails":[]}

def parse(line):
    return ob.parse_csv(HEADER+line)

def test_csv_quoted_names_and_leading_zeros():
    rows=parse('0007,"Doe, Jane",HQ,Finance,Clerk,Head Office Shift,jane@example.test,SCAN1,009,Verified HR roster')
    checked=ob.validate(rows,refs(),True,True)
    assert checked[0]["errors"]==[]
    assert checked[0]["hr_staff_id"]=="0007" and checked[0]["aa_staff_id"]=="AA-0007" and checked[0]["scanner_pin"]=="009"
    assert checked[0]["branch_id"]==STATION and checked[0]["device_id"]==DEVICE

@pytest.mark.parametrize("text",["staff_number,full_name\na,b",HEADER,HEADER+"a,b,c",HEADER+"1,A,HQ,Finance,Clerk,Shift,,,,extra,too",HEADER+("1,A,HQ,Finance,Clerk,Shift,,,,\n"*501)])
def test_bad_csv_rejected(text):
    with pytest.raises(HTTPException):ob.parse_csv(text)

def test_email_attestation_and_missing_pin():
    checked=ob.validate(parse("1,A,HQ,Finance,Clerk,Shift,a@example.test,SCAN1,,"),refs(),False)
    assert "HR must confirm work emails have been verified" in checked[0]["errors"]
    assert "Scanner serial and PIN must both be supplied" in checked[0]["errors"]

def test_existing_staff_pin_email_and_duplicate_rows():
    r=refs();r["hr_ids"]=[{"hr_staff_id":"001"}]
    r["pins"]=[{"device_id":DEVICE,"device_pin":"004"}]
    r["emails"]=[{"email":"a@example.test"}]
    checked=ob.validate(parse("001,A,HQ,Finance,Clerk,Shift,a@example.test,SCAN1,004,Verified roster\nAA-001,B,HQ,Finance,Clerk,Shift,A@example.test,SCAN1,004,Verified roster"),r,True,True)
    assert all(len(row["errors"])==3 for row in checked)

def test_cross_station_scanner_and_unknown_references():
    r=refs();r["scanners"][0]["branch_id"]=uuid4()
    checked=ob.validate(parse("1,A,HQ,Unknown,Clerk,Shift,,SCAN1,01,Verified roster"),r,False)
    assert "Unknown or missing department" in checked[0]["errors"]
    assert "Scanner is not assigned to employee station" in checked[0]["errors"]

def test_preview_and_invalid_commit_do_not_write(monkeypatch):
    @contextmanager
    def hr(actor):yield object(),"tenant"
    monkeypatch.setattr(ob,"hr",hr)
    monkeypatch.setattr(ob,"lock",lambda *a:None)
    monkeypatch.setattr(ob,"references",lambda *a:refs())
    monkeypatch.setattr(ob,"_insert",lambda *a:pytest.fail("unexpected insert"))
    good=ob.Batch(csv_text=HEADER+"1,A,HQ,Finance,Clerk,Shift,,,,")
    assert ob.process(good,"actor")["invalid"]==0
    bad=ob.Batch(csv_text=HEADER+"1,A,UNKNOWN,Finance,Clerk,Shift,,,,")
    with pytest.raises(HTTPException) as e:ob.process(bad,"actor",True)
    assert e.value.status_code==409

def test_commit_creates_linked_records(monkeypatch):
    class Cursor:
        def __init__(self):self.statements=[]
        def execute(self,sql,args):self.statements.append((sql,args))
    cur=Cursor();employee=uuid4()
    @contextmanager
    def hr(actor):yield cur,"tenant"
    monkeypatch.setattr(ob,"hr",hr)
    monkeypatch.setattr(ob,"lock",lambda *a:None)
    monkeypatch.setattr(ob,"references",lambda *a:refs())
    monkeypatch.setattr(ob,"_insert",lambda *a:{"id":employee})
    monkeypatch.setattr(ob,"audit",lambda *a:None)
    body=ob.Batch(csv_text=HEADER+"0001,A,HQ,Finance,Clerk,Shift,a@example.test,SCAN1,009,Verified roster",verified_emails=True,verified_scanners=True)
    assert ob.process(body,"actor",True)=={"created":1}
    assert len(cur.statements)==4
    assert "employee.roster_imported" in cur.statements[0][0]
    assert '"hr_staff_id": "0001"' in cur.statements[0][1][-1]
    assert cur.statements[1][1]==("tenant",employee,"a@example.test")
    assert cur.statements[2][1]==("tenant",DEVICE,employee,"009")
    assert "employee.map_pin_verified" in cur.statements[3][0]

def test_onboarding_endpoints_require_auth():
    c=TestClient(app)
    for route in ("preview","commit"):
        assert c.post("/api/gaz/onboarding/"+route,json={"csv_text":HEADER+"1,A,HQ,Finance,Clerk,Shift,,,,"}).status_code==401

def test_invalid_hr_id_and_unverified_scanner():
    checked=ob.validate(parse("AB12,A,HQ,Finance,Clerk,Shift,,SCAN1,009,"),refs(),False)
    assert "Invalid official HR Staff ID" in checked[0]["errors"]
    assert "HR must confirm scanner ownership" in checked[0]["errors"]
    assert "Scanner verification reference required" in checked[0]["errors"]
