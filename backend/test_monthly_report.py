import csv,io,re
from contextlib import contextmanager
from datetime import date,datetime,timezone
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from . import monthly_report as report,monthly_delivery as delivery
from .receiver import app

def test_cycle_and_due():
    assert report.cycle(date(2026,1,21))==(date(2025,12,20),date(2026,1,19))
    assert report.cycle(date(2026,3,21))==(date(2026,2,20),date(2026,3,19))
    assert not delivery.due(datetime(2026,12,20,9,tzinfo=timezone.utc))
    assert not delivery.due(datetime(2026,12,21,4,59,tzinfo=timezone.utc))
    assert delivery.due(datetime(2026,12,21,5,tzinfo=timezone.utc))
    assert not delivery.due(datetime(2026,12,22,9,tzinfo=timezone.utc))

def test_classification_conservative():
    assert report.classify([], {})[0]=="O"
    s={"id":"x","status":"coverage_unverified","first_in":None}
    assert report.classify([s],{})[0]=="U"
    assert report.classify([s],{"x":{"absence":"unexcused"}})[0]=="A"
    assert report.classify([s],{"x":{"absence":"excused"}})[0]=="V"
    p={"id":"y","status":"complete","first_in":datetime.now(timezone.utc),"late_seconds":120}
    assert report.classify([p],{})[0]=="L"
    assert report.classify([p],{"y":{"absence":"unexcused"}})[0]=="U"
    assert report.classify([p,s],{"x":{"absence":"unexcused"}})[0]=="U"

def sample():
    issue=date(2026,11,21);start,end=report.cycle(issue)
    rows=[]
    for i in range(12):
        for j,d in enumerate(report.days(start,end)):
            code=["P","P","L","A","V","U","O"][j%7]
            rows.append(dict(employee_id=str(i),staff_number=f"D-{i:03}",employee_name=f"Demo Employee {i:02}",station="Station "+str(i%3),department="Department "+str(i%4),date=d,scheduled=code!="O",shift_start="08:00" if code!="O" else "",shift_end="17:00" if code!="O" else "",time_in="08:05" if code in ("P","L") else "",time_out="17:00" if code in ("P","L") else "",worked_minutes=475 if code in ("P","L") else None,late_minutes=5 if code=="L" else None,status_code=code,review_note="Fixture"))
    return rows,start,end,issue

def test_single_csv_totals_and_pdf_structure():
    rows,start,end,issue=sample()
    t=report.totals(rows)
    assert t["scheduled"]==t["present"]+t["absent"]+t["leave"]+t["pending"]
    assert t["present"]==t["on_time"]+t["late"]
    csvdata=report.csv_bytes(rows,start,end)
    records=list(csv.DictReader(io.StringIO(csvdata.decode("utf-8-sig"))))
    summaries=[r for r in records if r["record_type"]=="EMPLOYEE_SUMMARY"]
    detail=[r for r in records if r["record_type"]=="DAILY_DETAIL"]
    assert len(summaries)==12 and len(detail)==372
    assert sum(int(r["monthly_present"]) for r in summaries)==t["present"]
    assert not any(r["monthly_present"] for r in detail)
    pdf=report.pdf_bytes(rows,start,end,issue)
    assert pdf.startswith(b"%PDF") and len(re.findall(rb"/Type /Page\b",pdf))==4
    assert len(re.findall(rb"/Type /Page\b",report.pdf_bytes(rows,start,end,issue,compact=False)))==10
    msg=delivery.message("demo@example.test",issue,start,end,t,pdf,csvdata,"sender@example.test")
    at=list(msg.iter_attachments())
    assert len(at)==2 and at[0].get_payload(decode=True)==pdf and at[1].get_payload(decode=True)==csvdata
    assert msg.get_body(preferencelist=("html",)) is not None

def test_recipient_validation():
    with pytest.raises(HTTPException):delivery.validated_settings(delivery.Settings(recipients=["a@example.test"],enabled=True))
    with pytest.raises(HTTPException):delivery.validated_settings(delivery.Settings(recipients=[],enabled=True))
    assert delivery.validated_settings(delivery.Settings(recipients=["A@example.test","a@example.test"],enabled=True,verified=True))=={"recipients":["a@example.test"],"enabled":True}
    assert delivery.reference(date(2026,11,21),"a@example.test")!=delivery.reference(date(2026,12,21),"a@example.test")

def test_routes_require_auth():
    c=TestClient(app)
    assert c.get("/api/gaz/monthly-report/settings").status_code==401
    assert c.get("/api/gaz/monthly-report/preview/pdf").status_code==401
    assert c.post("/api/gaz/monthly-report/settings",json={"recipients":[]}).status_code==401

def test_dispatch_claim_before_send_and_no_duplicate(monkeypatch):
    rows,start,end,issue=sample();state={};events=[]
    monkeypatch.setattr(delivery,"delivery_enabled",lambda:True)
    monkeypatch.setattr(delivery,"ready_smtp",lambda:True)
    monkeypatch.setenv("GAZ_SMTP_FROM","sender@example.test")
    monkeypatch.setenv("GAZ_SMTP_HOST","unused")
    monkeypatch.setenv("GAZ_SMTP_USER","unused")
    monkeypatch.setenv("GAZ_SMTP_PASSWORD","unused")
    @contextmanager
    def session(snapshot_mode=False):
        yield object(),"org"
    monkeypatch.setattr(delivery,"session",session)
    monkeypatch.setattr(delivery,"settings",lambda *a:{"recipients":["a@example.test"],"enabled":True})
    monkeypatch.setattr(delivery,"lock",lambda *a:None)
    monkeypatch.setattr(delivery,"claimed",lambda cur,org,ref:ref in state)
    monkeypatch.setattr(delivery,"snapshot",lambda *a:(rows,start,end))
    monkeypatch.setattr(delivery,"pdf_bytes",lambda *a:b"%PDF sample")
    def audit(cur,org,actor,action,ref,metadata):
        state[ref]=action;events.append(action)
    monkeypatch.setattr(delivery,"audit",audit)
    class SMTP:
        def __init__(self,*a,**k):pass
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def starttls(self,**k):pass
        def login(self,*a):pass
        def send_message(self,msg):
            assert events[-1]==delivery.PREFIX+"sending"
            assert len(list(msg.iter_attachments()))==2
            events.append("smtp");raise OSError("ambiguous")
    monkeypatch.setattr(delivery.smtplib,"SMTP",SMTP)
    now=datetime(2026,11,21,5,tzinfo=timezone.utc)
    assert delivery.send_monthly(now)=="processed"
    assert events==[delivery.PREFIX+"sending","smtp",delivery.PREFIX+"uncertain"]
    assert delivery.send_monthly(now)=="nothing_due"

def test_individual_register():
    rows,start,end,issue=sample()
    one=[r for r in rows if r["employee_id"]=="0"]
    one[0].update(status_code="C",scan_count=2,first_scan="08:03",last_scan="17:08")
    t=report.totals(one)
    assert t["observed_unrostered"]==1
    assert t["scheduled"]==t["present"]+t["absent"]+t["leave"]+t["pending"]
    pdf=report.employee_pdf_bytes(one,start,end,issue)
    assert pdf.startswith(b"%PDF") and len(re.findall(rb"/Type /Page\b",pdf))==1

def test_first_last_policy():
    from .attendance_processing import first_last
    a=datetime(2026,12,2,8,tzinfo=timezone.utc)
    b=datetime(2026,12,2,17,tzinfo=timezone.utc)
    assert first_last([])==(None,None)
    assert first_last([a,a])==(a,None)
    assert first_last([b,a,b])==(a,b)

def test_station_independent_policy_and_overnight():
    from datetime import time,timedelta
    from .attendance_processing import scan_groups,classify_scan_groups
    a=datetime(2026,12,2,5,tzinfo=timezone.utc)
    b=a+timedelta(hours=9)
    rows=[dict(id=i,employee_id="e",occurred_at=t,branch_id=branch) for i,(t,branch) in enumerate([(b,"B"),(a,"A"),(a,"A"),(a+timedelta(hours=1),"B")])]
    classify_scan_groups(scan_groups(rows,[],"Africa/Kampala"),b+timedelta(hours=1))
    assert [r["policy_interpretation"] for r in rows]==["check_out","check_in","duplicate_scan","additional_scan"]
    assert all(r["policy_first_in"]==a and r["policy_last_out"]==b for r in rows)
    sh=dict(id="s",employee_id="e",work_date=date(2026,12,2),starts_at=time(20),ends_at=time(6))
    a=datetime(2026,12,2,17,tzinfo=timezone.utc)
    b=a+timedelta(hours=9)
    rows=[dict(id=i,employee_id="e",occurred_at=t) for i,t in enumerate([a,b])]
    groups=scan_groups(rows,[sh],"Africa/Kampala")
    assert len(groups)==1 and ("e",date(2026,12,2),"s") in groups
    classify_scan_groups(groups,b+timedelta(hours=1))
    assert [r["policy_interpretation"] for r in rows]==["check_in","check_out"]
