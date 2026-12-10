from datetime import datetime
from types import SimpleNamespace
import pytest
from . import collector as c

def event():
    return SimpleNamespace(user_id="009",timestamp=datetime(2026,12,9,7,45),punch=0,status=1)

def test_original_timestamp_and_codes():
    assert c.line_for(event())=="009\\t2026-12-09 07:45:00\\t0\\t1\\t".replace("\\t","\t")

def test_queue_persists_until_ack(tmp_path):
    p=tmp_path/"queue.sqlite3";db=c.open_queue(p)
    c.enqueue(db,"serial",[event(),event()])
    def fail(*args):raise OSError("offline")
    with pytest.raises(OSError):c.flush(db,"https://example.test","serial","token",fail)
    db.close();db=c.open_queue(p);sent=[]
    def success(url,serial,token,lines):sent.extend(lines)
    assert c.flush(db,"https://example.test","serial","token",success)==1
    c.enqueue(db,"serial",[event()])
    assert c.flush(db,"https://example.test","serial","token",success)==0
    assert len(sent)==1

def test_reject_invalid_pin():
    e=event();e.user_id="9\tbad"
    with pytest.raises(ValueError):c.line_for(e)

def test_count_mismatch_disconnect(monkeypatch):
    monkeypatch.setenv("TEST_COM","0")
    class Device:
        records=2
        disconnected=False
        def connect(self):return self
        def get_serialnumber(self):return "serial"
        def read_sizes(self):pass
        def get_attendance(self):return [event()]
        def disconnect(self):self.disconnected=True
    d=Device()
    with pytest.raises(RuntimeError):c.capture_snapshot({"host":"test","serial":"serial","com_key_env":"TEST_COM"},lambda *a,**k:d)
    assert d.disconnected

def test_serial_mismatch_never_read(monkeypatch):
    monkeypatch.setenv("TEST_COM","0")
    class Device:
        def connect(self):return self
        def get_serialnumber(self):return "other"
        def get_attendance(self):pytest.fail("Wrong scanner must not be read")
        def disconnect(self):pass
    with pytest.raises(RuntimeError):c.capture_snapshot({"host":"test","serial":"serial","com_key_env":"TEST_COM"},lambda *a,**k:Device())
