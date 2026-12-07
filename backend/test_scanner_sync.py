from datetime import date, datetime
from types import SimpleNamespace
import httpx
import pytest
from .scanner_sync import Event, biotime_event, f18_event, bio_read, send

def test_bio_mapping():
    e=biotime_event(dict(emp_code="001",punch_time="2026-12-07 08:00:00",
                         punch_state="0",verify_type=15,work_code="0"))
    assert e.line()=="001\t2026-12-07 08:00:00\t0\t15\t0"

def test_f18_unknown_action():
    e=f18_event(SimpleNamespace(user_id="9",timestamp=datetime(2026,12,7,8),punch=255,status=1))
    assert e.punch=="255" and e.verify=="1"

def test_invalid_pin():
    with pytest.raises(ValueError):
        Event("x\t1",datetime(2026,12,7),"0","1").line()

def test_biotime_pagination_and_serial():
    def handler(req):
        assert req.url.host=="source"
        page=req.url.params["page"]
        row=dict(id=int(page),emp_code="001",punch_time="2026-12-07 08:00:00",
                 punch_state="0",verify_type=15,work_code="0",
                 terminal_sn="TEST_A" if page=="1" else "OTHER")
        return httpx.Response(200,json={"data":[row],"next":"http://localhost/iclock/api/transactions/?page=2" if page=="1" else None})
    with httpx.Client(base_url="http://source",transport=httpx.MockTransport(handler)) as client:
        assert len(bio_read(client,"TEST_A",date(2026,12,7)))==1

def test_send():
    def handler(req):
        assert req.headers["X-Device-Token"]=="test"
        assert req.url.params["SN"]=="TEST_A"
        assert req.content==b"1\t2026-12-07 08:00:00\t255\t1\t0"
        return httpx.Response(200,text="OK: 1")
    with httpx.Client(base_url="https://sink",transport=httpx.MockTransport(handler)) as client:
        send(client,"TEST_A","test",[Event("1",datetime(2026,12,7,8),"255","1")])

def test_bad_ack():
    with httpx.Client(base_url="https://sink",transport=httpx.MockTransport(lambda req:httpx.Response(200,text="OK"))) as client:
        with pytest.raises(ValueError):
            send(client,"TEST_A","test",[Event("1",datetime(2026,12,7,8),"0","1")])
