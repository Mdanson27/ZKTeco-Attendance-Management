"""Read-only two-source collector. Dry-run by default; explicit per-device credentials for upload.

Run on an approved VPN-connected host. No scanner configuration, clock setting,
user enrollment, deletion or biometric-template retrieval is performed.
"""
import argparse
from dataclasses import dataclass
from datetime import datetime, date
from getpass import getpass
import os
import re
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import httpx

TZ = ZoneInfo("Africa/Kampala")
SERIAL = re.compile(r"[A-Za-z0-9_-]{1,80}")
CODES = re.compile(r"[0-9]{1,32}")

@dataclass(frozen=True)
class Event:
    pin: str
    stamp: datetime
    punch: str
    verify: str
    work: str = "0"

    def line(self):
        if not self.pin or len(self.pin) > 64 or any(ord(c)<32 for c in self.pin):
            raise ValueError("Invalid device PIN")
        if self.stamp.tzinfo is not None:
            raise ValueError("Expected unadjusted local device time")
        if any(not CODES.fullmatch(c) for c in (self.punch,self.verify,self.work)):
            raise ValueError("Invalid numeric device code")
        return "\t".join((self.pin,self.stamp.strftime("%Y-%m-%d %H:%M:%S"),
                          self.punch,self.verify,self.work))

def serial_check(value):
    if not SERIAL.fullmatch(value):
        raise ValueError("Invalid serial")
    return value

def biotime_event(row):
    if row.get("emp_code") is None or row.get("emp_code")=="":
        raise ValueError("Missing employee code")
    return Event(str(row["emp_code"]),datetime.strptime(row["punch_time"],"%Y-%m-%d %H:%M:%S"),
                 str(row["punch_state"]),str(row["verify_type"]),str(row.get("work_code") or "0"))

def f18_event(row):
    # pyzk punch is the recorded action; status is verification mode.
    # Preserve unknown values (including 255); never infer in/out here.
    if row.user_id is None or row.user_id=="":
        raise ValueError("Missing device user ID")
    return Event(str(row.user_id),row.timestamp,str(row.punch),str(row.status))

def bio_read(client, serial, start):
    serial_check(serial)
    path="/iclock/api/transactions/"
    params={"start_time":f"{start.isoformat()} 00:00:00","page":1,"page_size":100}
    seen=set()
    events=[]
    for page in range(1,2001):
        params["page"]=page
        response=client.get(path,params=params)
        response.raise_for_status()
        result=response.json()
        if not isinstance(result.get("data"),list) or "next" not in result:
            raise ValueError("Unexpected BioTime page")
        for row in result["data"]:
            key=row["id"]
            if key in seen:
                raise ValueError("Pagination changed; retry snapshot")
            seen.add(key)
            if row.get("terminal_sn")==serial:
                event=biotime_event(row)
                if event.stamp.date()>=start:
                    event.line()
                    events.append(event)
        if not result["next"]:
            return events
        # Do not follow returned absolute localhost URLs or send credentials elsewhere.
        if urlsplit(result["next"]).path != path:
            raise ValueError("Unexpected pagination path")
    raise ValueError("Pagination limit exceeded; narrow import range")

def f18_read(host, serial, start, comm_key=0):
    from zk import ZK
    serial_check(serial)
    conn=ZK(host,port=4370,timeout=15,password=comm_key,ommit_ping=True).connect()
    try:
        if str(conn.get_serialnumber()).strip()!=serial:
            raise ValueError("F18 serial mismatch")
        events=[]
        for row in conn.get_attendance():
            event=f18_event(row)
            if event.stamp.date()>=start:
                event.line()
                events.append(event)
        return events
    finally:
        conn.disconnect()

def send(client, serial, token, events):
    serial_check(serial)
    if not token:
        raise ValueError("Device token missing")
    for offset in range(0,len(events),200):
        batch=events[offset:offset+200]
        body="\n".join(e.line() for e in batch).encode()
        r=client.post("/iclock/cdata",params={"SN":serial,"table":"ATTLOG"},
                      headers={"X-Device-Token":token},content=body)
        r.raise_for_status()
        if r.text.strip()!=f"OK: {len(batch)}":
            raise ValueError("Unexpected ingestion acknowledgement")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",choices=["biotime","f18","both"],default="both")
    p.add_argument("--since",type=date.fromisoformat,required=True)
    p.add_argument("--once",action="store_true")
    p.add_argument("--send",action="store_true",help="Enable only after registry, data and clock review")
    p.add_argument("--interval",type=int,default=90)
    a=p.parse_args()
    if a.since>datetime.now(TZ).date():
        p.error("Start date cannot be in the future")
    if a.interval<60:
        p.error("Use at least 60 seconds between full reads")
    sources=["biotime","f18"] if a.source=="both" else [a.source]
    settings={}
    for source in sources:
        prefix="BIOTIME" if source=="biotime" else "F18"
        serial=serial_check(os.environ[prefix+"_SERIAL"])
        host=os.environ[prefix+"_HOST"]
        # Host must be a literal IP or hostname, not a URL or path.
        if not re.fullmatch(r"[A-Za-z0-9.-]+",host):
            p.error("Invalid source host")
        settings[source]=(host,serial,os.environ.get(prefix+"_INGEST_TOKEN",""))
    if a.send:
        base=os.environ["ATTENDANCE_INGEST_URL"]
        parsed=urlsplit(base)
        if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("","/") or parsed.query or parsed.fragment:
            p.error("Ingestion URL must be an HTTPS origin")
        if any(not settings[s][2] for s in sources):
            p.error("All sources require dedicated device tokens")
    else:
        base=None
    client=None
    sink=None
    try:
        if "biotime" in sources:
            host=settings["biotime"][0]
            client=httpx.Client(base_url="http://"+host,timeout=45,follow_redirects=False,trust_env=False)
            user=input("BioTime authorized read-only username: ")
            password=getpass("BioTime password: ")
            try:
                response=client.post("/api-token-auth/",json={"username":user,"password":password})
                response.raise_for_status()
                token=response.json()["token"]
                client.headers["Authorization"]="Token "+token
            finally:
                del password
        comm_key=int(getpass("F18 communication key (blank only if approved as unset): ") or "0") if "f18" in sources else 0
        if base:
            sink=httpx.Client(base_url=base,timeout=45,follow_redirects=False,trust_env=False)
        acknowledged={s:set() for s in sources}
        while True:
            failed=False
            for source in sources:
                host,serial,token=settings[source]
                try:
                    rows=bio_read(client,serial,a.since) if source=="biotime" else f18_read(host,serial,a.since,comm_key)
                    # Stable per-device dedup matches the existing receiver's raw-punch identity.
                    unique={e.line():e for e in rows}
                    pending=[e for key,e in unique.items() if key not in acknowledged[source]]
                    if sink and pending:
                        send(sink,serial,token,pending)
                        acknowledged[source].update(e.line() for e in pending)
                    print(f"{source}: {len(rows)} rows read, {len(unique)} distinct punches, "
                          f"{len(pending)} {'acknowledged' if sink else 'eligible (dry-run)'}",flush=True)
                except Exception as exc:
                    failed=True
                    # No personal data, credentials, URLs or server response bodies in logs.
                    status=getattr(getattr(exc,"response",None),"status_code",None)
                    print(f"{source}: read/upload failed ({type(exc).__name__}, HTTP {status}); retry next cycle",flush=True)
            if a.once:
                return int(failed)
            time.sleep(a.interval)
    finally:
        if client: client.close()
        if sink: sink.close()

if __name__=="__main__":
    raise SystemExit(main())
