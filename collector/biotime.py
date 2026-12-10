"""Read-only BioTime 9.5 snapshot adapter for a trusted private tailnet."""
import ipaddress
import json
import os
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, build_opener
from .collector import NoRedirect

PATH="/iclock/api/transactions/"
MAX_PAGES=10000
MAX_RESPONSE=8*1024*1024

def validate_config(d):
    base=d["api_base"].rstrip("/")
    u=urlsplit(base)
    if u.scheme not in ("http","https") or u.username or u.password or u.path or u.query or u.fragment:
        raise ValueError("Expected private BioTime origin")
    ip=ipaddress.ip_address(u.hostname)
    if ip not in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("BioTime must use an authorized Tailscale IP")
    if not os.environ[d["api_token_env"]].strip():
        raise ValueError("BioTime token required")
    return base

def fetch(base,query,token):
    req=Request(base+PATH+"?"+query,headers={"Authorization":"Token "+token,"Accept":"application/json"})
    with build_opener(NoRedirect()).open(req,timeout=45) as r:
        data=r.read(MAX_RESPONSE+1)
    if len(data)>MAX_RESPONSE:raise ValueError("BioTime response too large")
    return json.loads(data)

def parse_row(row,serial):
    if row.get("terminal_sn")!=serial:return None
    stamp=datetime.fromisoformat(row["punch_time"])
    if stamp.tzinfo is not None:raise ValueError("Unexpected timezone in BioTime timestamp")
    pin=str(row["emp_code"]).strip()
    if not pin or pin=="None":raise ValueError("Missing BioTime PIN")
    # Retain real source codes, including work code if supplied.
    codes=[str(row[k]) for k in ("punch_state","verify_type")]
    work=row.get("work_code")
    work="" if work is None else str(work)
    return SimpleNamespace(user_id=pin,timestamp=stamp,punch=codes[0],status=codes[1],work_code=work)

def capture_biotime(d,fetch_page=fetch):
    base=validate_config(d)
    token=os.environ[d["api_token_env"]]
    query=urlencode({"page":1,"page_size":100})
    seen_queries=set();seen_ids=set();expected=None;rows=[];total=0
    for _ in range(MAX_PAGES):
        if query in seen_queries:raise ValueError("Repeated BioTime page")
        seen_queries.add(query)
        page=fetch_page(base,query,token)
        count=page["count"]
        if type(count) is not int or count<0:raise ValueError("Invalid BioTime count")
        if expected is None:expected=count
        if expected!=count:raise ValueError("BioTime count changed; retry")
        data=page["data"]
        if not isinstance(data,list):raise ValueError("Invalid BioTime data")
        for row in data:
            ident=row["id"]
            if ident is None or ident in seen_ids:raise ValueError("Repeated BioTime transaction; retry")
            seen_ids.add(ident);total+=1
            event=parse_row(row,d["serial"])
            if event is not None:rows.append(event)
        nxt=page.get("next")
        if not nxt:
            if total!=expected:raise ValueError("Incomplete BioTime snapshot")
            return rows
        # Never send credentials to pagination URLs supplied by the server.
        link=urlsplit(nxt)
        if link.path!=PATH or not link.query or link.fragment:raise ValueError("Unexpected BioTime pagination")
        query=link.query
    raise ValueError("BioTime page limit exceeded")
