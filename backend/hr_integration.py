"""Proposed GAZ HR integration contract. No automatic employment or leave changes."""
import hmac
import json
import os
import re
from datetime import date
from typing import Literal
from uuid import UUID
from contextlib import nullcontext

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from .gaz import safe, report_data, TZ
from .gaz_auth import gaz_subject
from .compliance import hr, lock

router=APIRouter(prefix="/api/gaz-integration/v1")
admin_router=APIRouter(prefix="/api/gaz/hr-integration")
ACTION="hr.integration.change_received"

def credentials(scope):
    if os.getenv("GAZ_HR_INTEGRATION_ENABLED")!="true":
        raise HTTPException(503,"HR integration disabled")
    read=os.getenv("GAZ_HR_INTEGRATION_READ_TOKEN","")
    write=os.getenv("GAZ_HR_INTEGRATION_WRITE_TOKEN","")
    if min(len(read),len(write))<32 or hmac.compare_digest(read.encode(),write.encode()):
        raise HTTPException(503,"Integration credentials not configured")
    try:
        actor=str(UUID(os.getenv("GAZ_HR_INTEGRATION_SUBJECT","")))
    except ValueError:
        raise HTTPException(503,"Integration service membership not configured")
    return actor,read if scope=="read" else write

def authorize(scope,authorization):
    actor,token=credentials(scope)
    if len(authorization)>8192 or not authorization.startswith("Bearer ") or not hmac.compare_digest(authorization[7:].encode(),token.encode()):
        raise HTTPException(401,"Invalid integration credentials")
    return actor

def read_actor(authorization:str=Header(default="")):
    return authorize("read",authorization)

def write_actor(authorization:str=Header(default="")):
    return authorize("write",authorization)

def external_id(value):
    if not value or len(value)>64 or not value.isascii() or not value.isdigit():
        raise HTTPException(400,"Use the exact GAZ HR Staff ID without AA prefix; preserve leading zeros")
    return value

def lookup(cur,org,staff_id):
    cur.execute("""WITH latest AS (
        SELECT DISTINCT ON (entity_id) entity_id,metadata FROM attendance.audit_logs
        WHERE organization_id=%s AND action='employee.roster_imported'
        ORDER BY entity_id,id DESC)
        SELECT e.id,e.active,a.metadata->'hr_profile'->>'hr_staff_id' AS staff_id
        FROM latest a JOIN attendance.employees e ON a.entity_id=e.id::text
        WHERE e.organization_id=%s AND a.metadata->'hr_profile'->>'hr_staff_id'=%s""",(org,org,staff_id))
    rows=cur.fetchall()
    if not rows: raise HTTPException(404,"HR Staff ID not found")
    if len(rows)!=1: raise HTTPException(409,"HR Staff ID requires reconciliation")
    return rows[0]

@router.get("/employees/{staff_id}")
def employee(staff_id:str,actor=Depends(read_actor)):
    staff_id=external_id(staff_id)
    def run():
        with hr(actor) as (cur,org):
            row=lookup(cur,org,staff_id)
            return {"hr_staff_id":row["staff_id"],"workforce_active":row["active"]}
    return safe(run)

def export_observations(rows):
    # Only linked, policy-derived clock observations are exported. No biometric data,
    # personal contact details, raw scanner PINs or unverified identity assignments.
    records=[]
    excluded=0
    for row in rows:
        staff=row.get("hr_staff_id")
        if not isinstance(staff,str) or not staff.isascii() or not staff.isdigit() or not row.get("employee_id") or row.get("processing_status")!="policy_derived" or row.get("interpretation") not in ("check_in","check_out"):
            excluded+=1
            continue
        records.append({"event_id":str(row["id"]),"hr_staff_id":staff,
                        "occurred_at":row["occurred_at"].astimezone(TZ).isoformat(),
                        "work_date":row.get("work_date"),"event_type":row["interpretation"],
                        "station":row["branch"],"verification":"policy_derived_observation"})
    return records,excluded

@router.get("/attendance")
def attendance(start:date,end:date,hr_staff_id:str|None=None,actor=Depends(read_actor)):
    if not 0<=(end-start).days<=6: raise HTTPException(400,"Select up to seven local calendar dates")
    if hr_staff_id is not None: external_id(hr_staff_id)
    def run():
        with hr(actor) as (cur,org):
            employee_id=lookup(cur,org,hr_staff_id)["id"] if hr_staff_id is not None else None
            rows=report_data(actor,start,end,None,None,employee_id,session_factory=lambda:nullcontext((cur,org,{})))
            records,excluded=export_observations(rows)
            return {"version":"1","timezone":"Africa/Kampala","start":start,"end":end,"records":records,
                    "excluded_transactions":excluded,"notice":"Clock observations only, not approved hours, absence, or payroll. Event IDs are stable for consumer upsert; classifications may change on reconciliation."}
    return safe(run)

class Change(BaseModel):
    event_id:str=Field(min_length=1,max_length=128,pattern=r"^[A-Za-z0-9_.:-]+$")
    hr_staff_id:str=Field(min_length=1,max_length=64)
    kind:Literal["leave","employment"]
    status:Literal["approved","cancelled","active","inactive"]
    effective_date:date
    end_date:date|None=None

def change_payload(body):
    external_id(body.hr_staff_id)
    if body.kind=="leave":
        if body.status not in ("approved","cancelled") or body.end_date is None or body.end_date<body.effective_date:
            raise HTTPException(400,"Leave requires approved/cancelled status and a valid date range")
    elif body.status not in ("active","inactive") or body.end_date is not None:
        raise HTTPException(400,"Employment requires active/inactive status and one effective date")
    return body.model_dump(mode="json")

def duplicate_response(existing,payload):
    if existing!=payload: raise HTTPException(409,"Event ID already received with different content")
    return {"event_id":payload["event_id"],"state":"pending_hr_review","duplicate":True}

@router.post("/changes")
def receive_change(body:Change,actor=Depends(write_actor)):
    payload=change_payload(body)
    def run():
        with hr(actor) as (cur,org):
            lock(cur,org)
            cur.execute("""SELECT metadata FROM attendance.audit_logs WHERE organization_id=%s AND action=%s AND entity_type='hr_integration_event' AND entity_id=%s ORDER BY id DESC LIMIT 1""",(org,ACTION,body.event_id))
            existing=cur.fetchone()
            if existing: return duplicate_response(existing["metadata"],payload)
            lookup(cur,org,body.hr_staff_id)
            cur.execute("""INSERT INTO attendance.audit_logs(organization_id,actor_subject,action,entity_type,entity_id,metadata)
                VALUES (%s,%s,%s,'hr_integration_event',%s,%s::jsonb)""",(org,actor,ACTION,body.event_id,json.dumps(payload)))
            return {"event_id":body.event_id,"state":"pending_hr_review","duplicate":False}
    return safe(run)

@admin_router.get("/status")
def integration_status(actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            try:
                credentials("read")
                configured=True
            except HTTPException:
                configured=False
            cur.execute("""SELECT occurred_at,metadata FROM attendance.audit_logs WHERE organization_id=%s AND action=%s
                ORDER BY id DESC LIMIT 100""",(org,ACTION))
            rows=cur.fetchall()
            return {"version":"1","configuration_ready":configured,"connection_verified":False,
                    "staged_changes":rows,"notice":"Proposed contract. Received changes are stored for review only; no leave or employment changes are automatically applied."}
    return safe(run)
