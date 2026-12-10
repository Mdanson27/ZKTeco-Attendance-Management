"""Continuous, read-only ZKTeco attendance collector for a trusted tailnet host."""
import argparse
import json
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

LOG=logging.getLogger("gaz.collector")
SERIAL=re.compile(r"[A-Za-z0-9_-]{1,80}")
MAX_BATCH=500

def config():
    url=os.environ["GAZ_COLLECTOR_URL"].rstrip("/")
    parsed=urllib.parse.urlsplit(url)
    if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        raise ValueError("A dedicated HTTPS receiver origin is required")
    devices=json.loads(os.environ["GAZ_COLLECTOR_DEVICES"])
    if not isinstance(devices,list) or not devices or len(devices)>20:
        raise ValueError("Configure one to twenty devices")
    serials=set()
    for d in devices:
        serial=d["serial"]
        if not SERIAL.fullmatch(serial) or serial in serials:raise ValueError("Invalid or repeated serial")
        serials.add(serial)
        if len(os.environ[d["token_env"]])<32:raise ValueError("Device token too short")
        if d.get("kind","sdk")=="biotime":
            from .biotime import validate_config
            validate_config(d)
        elif d.get("kind","sdk")=="sdk":
            int(os.environ[d["com_key_env"]])
        else:raise ValueError("Unknown collector type")
    return url,devices

def open_queue(path):
    db=sqlite3.connect(path,timeout=20)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS queue(serial TEXT NOT NULL,line TEXT NOT NULL,acked INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(serial,line))")
    return db

def line_for(event):
    pin=str(event.user_id).strip()
    if not pin or len(pin)>64 or any(ord(c)<32 for c in pin):raise ValueError("Invalid PIN")
    stamp=event.timestamp
    if not isinstance(stamp,datetime) or stamp.tzinfo is not None:raise ValueError("Expected scanner local timestamp")
    punch=str(event.punch);verify=str(event.status)
    if not all(x.isascii() and x.isdigit() and len(x)<=32 for x in (punch,verify)):
        raise ValueError("Invalid scanner codes")
    # Match server parser: PIN, local stamp, punch code, verification code.
    work=str(getattr(event,"work_code",""))
    if work and (not work.isascii() or not work.isdigit() or len(work)>32):
        raise ValueError("Invalid work code")
    return "\t".join((pin,stamp.strftime("%Y-%m-%d %H:%M:%S"),punch,verify,work))

def enqueue(db,serial,events):
    lines=[line_for(e) for e in events]
    with db:
        db.executemany("INSERT OR IGNORE INTO queue(serial,line) VALUES (?,?)",((serial,line) for line in lines))

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def request(url,serial,token,lines=None):
    path="/collector/heartbeat" if lines is None else "/collector/attlog"
    params={"SN":serial}
    data=None if lines is None else ("\n".join(lines)+"\n").encode()
    req=urllib.request.Request(url+path+"?"+urllib.parse.urlencode(params),data=data,headers={"X-Device-Token":token,"Content-Type":"text/plain; charset=utf-8"})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=30) as res:
        reply=res.read(128).decode().strip()
        expected="OK" if lines is None else "OK: "+str(len(lines))
        if reply!=expected:raise RuntimeError("Receiver did not acknowledge batch")

def flush(db,url,serial,token,send=request):
    sent=0
    while True:
        lines=[r[0] for r in db.execute("SELECT line FROM queue WHERE serial=? AND acked=0 ORDER BY rowid LIMIT ?",(serial,MAX_BATCH))]
        if not lines:return sent
        send(url,serial,token,lines)
        with db:
            db.executemany("UPDATE queue SET acked=1 WHERE serial=? AND line=?",((serial,line) for line in lines))
        sent+=len(lines)

def capture_snapshot(d,zk_factory=None):
    if zk_factory is None:
        if d.get("framed_tcp"):
            from .framed_tcp import FramedZK
            zk_factory=FramedZK
        else:
            from zk import ZK
            zk_factory=ZK
    zk=zk_factory(d["host"],port=int(d.get("port",4370)),timeout=45,password=int(os.environ[d["com_key_env"]]),force_udp=False,ommit_ping=True)
    conn=zk.connect()
    try:
        if conn.get_serialnumber().strip()!=d["serial"]:raise RuntimeError("Scanner identity mismatch")
        conn.read_sizes()
        # Optional conservative chunk limit for troubleshooting legacy firmware.
        chunk=int(d.get("chunk_size",0))
        if chunk:
            if not 256<=chunk<=4096:raise ValueError("Invalid chunk size")
            original=conn._ZK__read_chunk
            def read(start,size):
                blocks=[]
                for offset in range(0,size,chunk):
                    n=min(chunk,size-offset);b=original(start+offset,n)
                    if b is None or len(b)!=n:raise RuntimeError("Incomplete scanner chunk")
                    blocks.append(b)
                return b"".join(blocks)
            conn._ZK__read_chunk=read
        records=conn.get_attendance()
        expected=conn.records
        if len(records)!=expected:raise RuntimeError("Snapshot count mismatch")
        conn.read_sizes()
        if conn.records!=expected:raise RuntimeError("Scanner changed during snapshot; retry")
        if "sdk_work_code" in d:
            from types import SimpleNamespace
            records=[SimpleNamespace(user_id=r.user_id,timestamp=r.timestamp,punch=r.punch,status=r.status,work_code=d["sdk_work_code"]) for r in records]
        return records
    finally:
        try:conn.disconnect()
        except Exception:LOG.warning("%s disconnect not confirmed",d["serial"])

def worker(d,url,root,stop,once=False):
    serial=d["serial"];token=os.environ[d["token_env"]]
    db=open_queue(root/(serial+".sqlite3"))
    delay=15
    try:
        while not stop.is_set():
            try:
                # Only upload genuinely captured records, never generated demo events.
                try:flush(db,url,serial,token)
                except Exception as exc:LOG.warning("%s pending delivery (%s)",serial,type(exc).__name__)
                if d.get("kind","sdk")=="biotime":
                    from .biotime import capture_biotime
                    records=capture_biotime(d)
                else:
                    records=capture_snapshot(d)
                enqueue(db,serial,records)
                sent=flush(db,url,serial,token)
                request(url,serial,token)
                LOG.info("%s snapshot=%d newly acknowledged=%d",serial,len(records),sent)
                delay=15
                if once:return
                stop.wait(max(60,int(d.get("poll_seconds",300))))
            except Exception as exc:
                # No raw records, credentials or exception payloads in logs.
                LOG.warning("%s recovery incomplete (%s); retry scheduled",serial,type(exc).__name__)
                if once:raise
                stop.wait(delay);delay=min(300,delay*2)
    finally:db.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true",help="Single read-only scanner recovery and authenticated delivery")
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    url,devices=config()
    root=Path(os.environ["GAZ_COLLECTOR_STATE"]).expanduser()
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    stop=threading.Event()
    if args.once:
        for d in devices:worker(d,url,root,stop,once=True)
        return
    threads=[threading.Thread(target=worker,args=(d,url,root,stop),daemon=True) for d in devices]
    for t in threads:t.start()
    try:
        while all(t.is_alive() for t in threads):stop.wait(5)
    except KeyboardInterrupt:pass
    finally:
        stop.set()
        for t in threads:t.join()
    if not all(not t.is_alive() for t in threads):raise RuntimeError("Worker shutdown incomplete")
    # Unexpected worker exit should be restarted by the host supervisor.
    raise SystemExit(1)

if __name__=="__main__":main()
