"""Isolated presentation API. Disabled unless a private presentation key is set."""
import os,hmac
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Header,HTTPException,Depends
from pydantic import BaseModel
from typing import Literal

import psycopg
from psycopg.rows import dict_row
from .receiver import transact
router=APIRouter(prefix="/api/presentation")
ORG="d0000000-0000-4000-8000-000000000001"
DEVICES={"TESTKLA01":"001"}

def authorize(x_presentation_key:str=Header(default="")):
    key=os.getenv("PRESENTATION_KEY","")
    if len(key)<24 or len(x_presentation_key)>512 or not hmac.compare_digest(key.encode(),x_presentation_key.encode()):
        raise HTTPException(403,"Presentation access denied")

class Scan(BaseModel):
    device:Literal["TESTKLA01"]
    direction:Literal["in","out"]

@router.get("/state",dependencies=[Depends(authorize)])
def state():
    try:
        with psycopg.connect(os.environ["DATABASE_URL"],row_factory=dict_row,connect_timeout=8) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('app.organization_id',%s,true)",(ORG,))
                cur.execute("""SELECT d.serial_number,d.label,d.model,d.firmware,d.protocol_version,d.last_seen_at,b.name AS branch
                FROM attendance.devices d JOIN attendance.branches b ON b.id=d.branch_id AND b.organization_id=d.organization_id
                WHERE d.organization_id=%s AND d.test_only AND d.enabled AND d.serial_number='TESTKLA01' ORDER BY d.label""",(ORG,))
                devices=cur.fetchall()
                cur.execute("""SELECT r.id,r.occurred_at,r.received_at,r.punch_code,b.name AS branch,e.full_name
                FROM attendance.raw_events r JOIN attendance.branches b ON b.id=r.branch_id AND b.organization_id=r.organization_id
                LEFT JOIN attendance.device_employee_mappings m ON (m.organization_id,m.device_id,m.device_pin)=(r.organization_id,r.device_id,r.device_pin)
                LEFT JOIN attendance.employees e ON (e.organization_id,e.id)=(m.organization_id,m.employee_id)
                WHERE r.organization_id=%s AND r.source='protocol_test' AND r.device_id IN (SELECT id FROM attendance.devices WHERE organization_id=r.organization_id AND serial_number='TESTKLA01' AND test_only AND enabled) ORDER BY r.received_at DESC LIMIT 100""",(ORG,))
                events=cur.fetchall()
                return {"mode":"synthetic","devices":devices,"events":events}
    except (psycopg.Error,KeyError):
        raise HTTPException(503,"Database unavailable")

@router.post("/scan",dependencies=[Depends(authorize)])
def scan(payload:Scan):
    stamp=datetime.now(ZoneInfo("Africa/Kampala")).strftime("%Y-%m-%d %H:%M:%S")
    code="0" if payload.direction=="in" else "1"
    body=f"{DEVICES[payload.device]}\t{stamp}\t{code}\t1\t0".encode()
    try:
        result=transact(payload.device,ORG,"upload",body,synthetic_only=True)
    except (psycopg.Error,KeyError):
        raise HTTPException(503,"Database unavailable")
    return {"acknowledgement":result,"mode":"synthetic"}
