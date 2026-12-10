import pytest
from .biotime import capture_biotime
from .collector import line_for

def setup(monkeypatch):
    monkeypatch.setenv("BIO_TEST_TOKEN","test-only")
    return {"serial":"FACE","api_base":"http://100.112.42.123","api_token_env":"BIO_TEST_TOKEN"}

def row(id,serial="FACE"):
    return {"id":id,"terminal_sn":serial,"emp_code":"009","punch_time":"2026-12-10 07:45:00","punch_state":"0","verify_type":15,"work_code":"0"}

def test_paginated_filter_and_original_codes(monkeypatch):
    d=setup(monkeypatch)
    pages=iter([{"count":3,"data":[row(1),row(2,"OTHER")],"next":"http://localhost/iclock/api/transactions/?page=2"},{"count":3,"data":[row(3)],"next":None}])
    calls=[]
    def fetch(base,q,t):
        calls.append((base,q));return next(pages)
    result=capture_biotime(d,fetch)
    assert len(result)==2
    assert all(base==d["api_base"] for base,q in calls)
    assert line_for(result[0])=="009\t2026-12-10 07:45:00\t0\t15\t0"

def test_repeated_id_rejected(monkeypatch):
    d=setup(monkeypatch)
    with pytest.raises(ValueError):
        capture_biotime(d,lambda *a:{"count":2,"data":[row(1),row(1)],"next":None})

def test_incomplete_snapshot_rejected(monkeypatch):
    d=setup(monkeypatch)
    with pytest.raises(ValueError):
        capture_biotime(d,lambda *a:{"count":2,"data":[row(1)],"next":None})

def test_non_tailnet_base_rejected(monkeypatch):
    d=setup(monkeypatch);d["api_base"]="http://192.168.5.201"
    with pytest.raises(ValueError):capture_biotime(d,lambda *a:pytest.fail("Must reject before request"))

def test_unexpected_pagination_rejected(monkeypatch):
    d=setup(monkeypatch)
    with pytest.raises(ValueError):
        capture_biotime(d,lambda *a:{"count":2,"data":[row(1)],"next":"http://localhost/other/?page=2"})
