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
            "employees":[],"pins":[],"emails":[]}

def parse(line):
    return ob.parse_csv(HEADER+line)

def test_csv_quoted_names_and_leading_zeros():
    rows=parse('0007,"Doe, Jane",HQ,Finance,jane@example.test,SCAN1,009')
    checked=ob.validate(rows,refs(),True)
    assert checked[0]["errors"]==[]
    assert checked[0]["staff_number"]=="0007" and checked[0]["scanner_pin"]=="009"
    assert checked[0]["branch_id"]==STATION and checked[0]["device_id"]==DEVICE

@pytest.mark.parametrize("text",["staff_number,full_name\na,b",HEADER,HEADER+"a,b,c",HEADER+"1,A,HQ,,,,extra,too",HEADER+("1,A,HQ,,,,\n"*501)])
def test_bad_csv_rejected(text):
    with pytest.raises(HTTPException):ob.parse_csv(text)

def test_email_attestation_and_missing_pin():
    checked=ob.validate(parse("1,A,HQ,Finance,a@example.test,SCAN1,"),refs(),False)
    assert "HR must confirm work emails have been verified" in checked[0]["errors"]
    assert "Scanner serial and PIN must both be supplied" in checked[0]["errors"]

def test_existing_staff_pin_email_and_duplicate_rows():
    r=refs();r["employees"]=[{"employee_number":"Ab1"}]
    r["pins"]=[{"device_id":DEVICE,"device_pin":"004"}]
    r["emails"]=[{"email":"a@example.test"}]
    checked=ob.validate(parse("ab1,A,HQ,Finance,a@example.test,SCAN1,004\nAB1,B,HQ,Finance,A@example.test,SCAN1,004"),r,True)
    assert all(len(row["errors"])==3 for row in checked)

def test_cross_station_scanner_and_unknown_references():
    r=refs();r["scanners"][0]["branch_id"]=uuid4()
    checked=ob.validate(parse("1,A,HQ,Unknown,,SCAN1,01"),r,False)
    assert "Unknown department" in checked[0]["errors"]
    assert "Scanner is not assigned to employee station" in checked[0]["errors"]

def test_preview_and_invalid_commit_do_not_write(monkeypatch):
    @contextmanager
    def hr(actor):yield object(),"tenant"
    monkeypatch.setattr(ob,"hr",hr)
    monkeypatch.setattr(ob,"lock",lambda *a:None)
    monkeypatch.setattr(ob,"references",lambda *a:refs())
    monkeypatch.setattr(ob,"_insert",lambda *a:pytest.fail("unexpected insert"))
    good=ob.Batch(csv_text=HEADER+"1,A,HQ,,,,")
    assert ob.process(good,"actor")["invalid"]==0
    bad=ob.Batch(csv_text=HEADER+"1,A,UNKNOWN,,,,")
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
    body=ob.Batch(csv_text=HEADER+"0001,A,HQ,Finance,a@example.test,SCAN1,009",verified_emails=True)
    assert ob.process(body,"actor",True)=={"created":1}
    assert len(cur.statements)==2
    assert cur.statements[0][1]==("tenant",employee,"a@example.test")
    assert cur.statements[1][1]==("tenant",DEVICE,employee,"009")

def test_onboarding_endpoints_require_auth():
    c=TestClient(app)
    for route in ("preview","commit"):
        assert c.post("/api/gaz/onboarding/"+route,json={"csv_text":HEADER+"1,A,HQ,,,,"}).status_code==401
