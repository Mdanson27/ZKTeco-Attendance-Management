"""Internal, tenant-scoped scheduled candidate detection and live action reminders."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import psycopg
from psycopg.rows import dict_row
from fastapi import APIRouter, Depends
from .gaz import TZ, safe
from .gaz_auth import GAZ_ORG, gaz_subject
from .compliance import audit, reconcile, hr, hod, identity, incident_rows, groups, contacts
from .monthly_delivery import send_monthly, delivery_enabled

router=APIRouter(prefix="/api/gaz/compliance")
log=logging.getLogger(__name__)
SCAN_ACTION="compliance.automation.completed"
SYSTEM_ACTOR="system:compliance-scheduler"
LOOKBACK_DAYS=7
SCAN_HOUR=9
POLL_SECONDS=300
REVIEW_DAYS=2

def enabled():
    return os.getenv("GAZ_AUTOMATION_ENABLED","true").lower()=="true" and bool(os.getenv("DATABASE_URL"))

def scan_window(now):
    local=now.astimezone(TZ)
    if local.hour<SCAN_HOUR:
        return None
    return local.date()-timedelta(days=LOOKBACK_DAYS),local.date()-timedelta(days=1)

def scan_once(now=None):
    """No HTTP route or user impersonation; only the internal GAZ tenant job."""
    now=now or datetime.now(timezone.utc)
    window=scan_window(now)
    if not enabled() or not window:
        return "not_due"
    today=now.astimezone(TZ).date()
    with psycopg.connect(os.environ["DATABASE_URL"],row_factory=dict_row,connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.organization_id',%s,true)",(GAZ_ORG,))
            cur.execute("SET LOCAL statement_timeout = '30s'")
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS acquired",("compliance:"+GAZ_ORG,))
            if not cur.fetchone()["acquired"]:
                return "busy"
            cur.execute("SELECT 1 FROM attendance.audit_logs WHERE organization_id=%s AND action=%s AND entity_id=%s LIMIT 1",(GAZ_ORG,SCAN_ACTION,str(today)))
            if cur.fetchone():
                return "already_done"
            start,end=window
            # Small day-sized scans avoid large reports; any error rolls back the whole run.
            for offset in range((end-start).days+1):
                day=start+timedelta(days=offset)
                reconcile(cur,GAZ_ORG,SYSTEM_ACTOR,day,day,now)
            audit(cur,GAZ_ORG,SYSTEM_ACTOR,SCAN_ACTION,today)
    return "completed"

async def loop(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(scan_once)
        except Exception as exc:
            # Avoid leaking records, credentials or employee details in logs.
            log.error("GAZ compliance scheduled scan failed (%s); will retry",type(exc).__name__)
        try:
            await asyncio.to_thread(send_monthly)
        except Exception as exc:
            log.error("GAZ monthly report job failed (%s)",type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(),timeout=POLL_SECONDS)
        except asyncio.TimeoutError:
            pass

@asynccontextmanager
async def lifespan(app):
    stop=asyncio.Event()
    task=asyncio.create_task(loop(stop)) if enabled() or delivery_enabled() else None
    try:
        yield
    finally:
        stop.set()
        if task:
            await task

def review_summary(rows,today):
    pending=[r for r in rows if r["status"]=="pending" and not r["locked"]]
    overdue=[r for r in pending if (today-r["work_date"]).days>=REVIEW_DAYS]
    return {"pending":len(pending),"overdue":len(overdue),
            "oldest":min((r["work_date"] for r in pending),default=None)}

def scheduler_status(cur,org):
    cur.execute("SELECT occurred_at,entity_id FROM attendance.audit_logs WHERE organization_id=%s AND action=%s ORDER BY occurred_at DESC LIMIT 1",(org,SCAN_ACTION))
    row=cur.fetchone()
    local=datetime.now(TZ)
    is_enabled=enabled()
    return {"enabled":is_enabled,"scan_due":is_enabled and local.hour>=SCAN_HOUR and (not row or row["entity_id"]!=str(local.date())),"last_success":row["occurred_at"] if row else None,
            "last_scan_date":row["entity_id"] if row else None,"hour_eat":SCAN_HOUR,
            "lookback_days":LOOKBACK_DAYS,"reminder_days":REVIEW_DAYS}

@router.get("/notifications")
def hr_notifications(actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            today=datetime.now(TZ).date()
            rows=incident_rows(cur,org)
            cases=groups(rows,contacts(cur,org))
            cur.execute("SELECT status,count(*) AS total FROM attendance.compliance_warnings WHERE organization_id=%s AND status IN ('approved','sending','uncertain') GROUP BY status",(org,))
            counts={r["status"]:r["total"] for r in cur.fetchall()}
            departments={}
            for r in rows:
                departments.setdefault(r["department"] or "Unassigned",[]).append(r)
            return {"reviews":review_summary(rows,today),
                    "departments":[{"department":d,**review_summary(rs,today)} for d,rs in sorted(departments.items()) if any(r["status"]=="pending" and not r["locked"] for r in rs)],
                    "warnings_ready":len(cases),"missing_email":sum(not c["recipient"] for c in cases),
                    "approved":counts.get("approved",0),"uncertain":counts.get("sending",0)+counts.get("uncertain",0),
                    "scheduler":scheduler_status(cur,org)}
    return safe(run)

@router.get("/hod/notifications")
def hod_notifications(user=Depends(identity)):
    def run():
        with hod(user) as (cur,org,depts):
            return review_summary(incident_rows(cur,org,depts),datetime.now(TZ).date())
    return safe(run)
