from datetime import date, datetime, timezone
from uuid import uuid4
from fastapi.testclient import TestClient
from .compliance import candidates, groups, message
from .receiver import app

def test_candidates_exclude_today_and_unverified_is_only_candidate():
    now=datetime(2026,12,6,12,tzinfo=timezone.utc)
    rows=[{"work_date":date(2026,12,5),"late_seconds":None,"status":"coverage_unverified"},
          {"work_date":date(2026,12,6),"late_seconds":None,"status":"coverage_unverified"},
          {"work_date":date(2026,12,5),"late_seconds":0,"status":"complete"}]
    assert [kind for _,kind,_ in candidates(rows,now)]==["absence"]

def test_groups_separate_month_kind_and_excuses(monkeypatch):
    monkeypatch.setenv("GAZ_LATE_THRESHOLD","3")
    monkeypatch.setenv("GAZ_ABSENCE_THRESHOLD","3")
    employee=uuid4()
    def row(day,kind="late",status="unexcused",locked=False,month=12):
        return dict(employee_id=employee,assignment_id=uuid4(),kind=kind,status=status,locked=locked,
                    work_date=date(2026,month,day),full_name="Test employee",department="Test",evidence="test")
    rows=[row(1),row(2),row(3),row(4,status="excused"),row(5,locked=True),row(6,"absence"),row(7,month=11)]
    result=groups(rows,{employee:"test@example.com"})
    assert len(result)==1 and result[0]["dates"]==[date(2026,12,i) for i in (1,2,3)]
    assert "2026-12-03" in message(result[0])[1]
    assert not groups(rows[:2],{})

def test_unauthenticated_routes():
    client=TestClient(app)
    assert client.get("/api/gaz/compliance").status_code==401
    assert client.get("/api/gaz/compliance/hod").status_code==401
    assert client.post("/api/gaz/compliance/send/"+str(uuid4())).status_code==401

def test_hod_without_grant_is_denied(monkeypatch):
    from contextlib import nullcontext
    from . import compliance
    class Cursor:
        def execute(self,sql,args):
            pass
        def fetchall(self):
            return []
    class Connection:
        def cursor(self):
            return nullcontext(Cursor())
    monkeypatch.setenv("DATABASE_URL","unused")
    monkeypatch.setattr(compliance.psycopg,"connect",lambda *a,**k:nullcontext(Connection()))
    app.dependency_overrides[compliance.identity]=lambda:{"id":str(uuid4()),"email":"not-granted@example.test"}
    try:
        assert TestClient(app).get("/api/gaz/compliance/hod").status_code==403
    finally:
        app.dependency_overrides.pop(compliance.identity,None)
