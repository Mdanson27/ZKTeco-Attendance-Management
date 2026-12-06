from datetime import date, datetime, time, timezone
from uuid import uuid4
from contextlib import nullcontext
import pytest
from fastapi.testclient import TestClient
from . import compliance_automation as job
from .compliance import candidates
from .receiver import app

UTC=timezone.utc

def test_scan_window_eat_and_month_boundary():
    assert job.scan_window(datetime(2026,12,1,5,59,tzinfo=UTC)) is None
    assert job.scan_window(datetime(2026,12,1,6,tzinfo=UTC))==(date(2026,11,24),date(2026,11,30))

def test_pending_and_overdue_exclude_resolved_and_locked():
    rows=[{"status":"pending","locked":False,"work_date":date(2026,12,4)},
          {"status":"pending","locked":False,"work_date":date(2026,12,5)},
          {"status":"pending","locked":True,"work_date":date(2026,12,1)},
          {"status":"excused","locked":False,"work_date":date(2026,12,1)},
          {"status":"withdrawn","locked":False,"work_date":date(2026,12,1)}]
    assert job.review_summary(rows,date(2026,12,6))=={"pending":2,"overdue":1,"oldest":date(2026,12,4)}

def test_open_overnight_shift_not_flagged():
    row={"work_date":date(2026,12,5),"starts_at":time(20),"ends_at":time(9),
         "status":"review","late_seconds":60,"first_in":datetime(2026,12,5,17,1,tzinfo=UTC)}
    assert not list(candidates([row],datetime(2026,12,6,5,59,tzinfo=UTC)))
    assert [k for _,k,_ in candidates([row],datetime(2026,12,6,6,tzinfo=UTC))]==["late"]

class FakeCursor:
    def __init__(self,state):
        self.state=state
        self.result=None
    def execute(self,sql,args=None):
        if "pg_try_advisory" in sql:
            self.result={"acquired":not self.state.get("busy",False)}
        elif "SELECT 1 FROM attendance.audit_logs" in sql:
            self.result={"exists":1} if self.state.get("done") else None
    def fetchone(self):
        return self.result

def configure(monkeypatch,state):
    monkeypatch.setenv("DATABASE_URL","unused")
    monkeypatch.setenv("GAZ_AUTOMATION_ENABLED","true")
    cursor=FakeCursor(state)
    class Connection:
        def cursor(self):
            return nullcontext(cursor)
        def __enter__(self):return self
        def __exit__(self,kind,value,tb):
            state["committed"]=kind is None
            if kind is not None:state["done"]=False
    monkeypatch.setattr(job.psycopg,"connect",lambda *a,**k:Connection())
    def reconcile(cur,org,actor,start,end,now):
        assert org==job.GAZ_ORG and actor==job.SYSTEM_ACTOR and start==end
        state.setdefault("days",[]).append(start)
        if state.get("fail"):raise RuntimeError("test failure")
    def audit(cur,org,actor,action,day):
        assert action==job.SCAN_ACTION and day==date(2026,12,6)
        state["done"]=True
    monkeypatch.setattr(job,"reconcile",reconcile)
    monkeypatch.setattr(job,"audit",audit)

def test_scan_once_and_no_duplicate_after_restart(monkeypatch):
    state={}
    configure(monkeypatch,state)
    now=datetime(2026,12,6,7,tzinfo=UTC)
    assert job.scan_once(now)=="completed"
    assert len(state["days"])==7 and state["committed"]
    assert job.scan_once(now)=="already_done"
    assert len(state["days"])==7

def test_scan_busy_does_not_refresh(monkeypatch):
    state={"busy":True}
    configure(monkeypatch,state)
    assert job.scan_once(datetime(2026,12,6,7,tzinfo=UTC))=="busy"
    assert "days" not in state

def test_failed_scan_does_not_mark_complete(monkeypatch):
    state={"fail":True}
    configure(monkeypatch,state)
    with pytest.raises(RuntimeError):job.scan_once(datetime(2026,12,6,7,tzinfo=UTC))
    assert not state["committed"] and not state["done"]

def test_disabled_scheduler(monkeypatch):
    monkeypatch.setenv("GAZ_AUTOMATION_ENABLED","false")
    monkeypatch.setenv("DATABASE_URL","unused")
    assert job.scan_once(datetime(2026,12,6,7,tzinfo=UTC))=="not_due"

def test_notification_routes_require_auth():
    c=TestClient(app)
    assert c.get("/api/gaz/compliance/notifications").status_code==401
    assert c.get("/api/gaz/compliance/hod/notifications").status_code==401

def test_hod_notification_scope(monkeypatch):
    from contextlib import contextmanager
    dept=uuid4()
    @contextmanager
    def fake_hod(user):
        yield object(),job.GAZ_ORG,[dept]
    def rows(cur,org,depts):
        assert org==job.GAZ_ORG and depts==[dept]
        return [{"status":"pending","locked":False,"work_date":date(2026,12,1)}]
    monkeypatch.setattr(job,"hod",fake_hod)
    monkeypatch.setattr(job,"incident_rows",rows)
    app.dependency_overrides[job.identity]=lambda:{"id":str(uuid4()),"email":"hod@example.test"}
    try:
        r=TestClient(app).get("/api/gaz/compliance/hod/notifications")
        assert r.status_code==200 and r.json()["pending"]==1
        assert set(r.json())=={"pending","overdue","oldest"}
    finally:app.dependency_overrides.pop(job.identity,None)
