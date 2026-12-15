"""Attendance compliance: candidate detection, scoped review and explicit HR dispatch."""
import os, re, smtplib, ssl
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timezone
from email.message import EmailMessage
from uuid import UUID
import psycopg
from psycopg.rows import dict_row
from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel, Field
from .gaz import safe, timesheet_data, TZ
from .gaz_auth import GAZ_ORG, gaz_subject
from .attendance_processing import shift_window
from .dashboard import verified_identity
from .device_management import device_session

router=APIRouter(prefix="/api/gaz/compliance")
def email_address(value):
    value=value.strip().lower()
    if len(value)>254 or not re.fullmatch(r"[^\s@<>;,]+@[^\s@<>;,]+\.[^\s@<>;,]+",value):
        raise HTTPException(400,"Enter a valid single email address")
    return value

def threshold(kind):
    n=int(os.getenv("GAZ_"+kind.upper()+"_THRESHOLD","3"))
    if not 1<=n<=30: raise HTTPException(503,"Invalid compliance threshold configuration")
    return n

def candidates(rows, now):
    for r in rows:
        if r["work_date"]>=now.astimezone(TZ).date(): continue
        if r.get("starts_at") is not None and r.get("ends_at") is not None:
            _,end=shift_window(r["work_date"],r["starts_at"],r["ends_at"],"Africa/Kampala")
            if now<end: continue
        if r["status"] in ("scheduled","awaiting_punch","in_progress"): continue
        if r["late_seconds"] and r["late_seconds"]>0:
            yield r,"late",f'Observed arrival {r["first_in"].astimezone(TZ):%H:%M}; {r["late_seconds"]//60} minutes after shift start. Verify punch accuracy.'
        elif r["status"]=="coverage_unverified":
            yield r,"absence","No mapped punches in shift window. Verify coverage, leave and field assignments before confirming."

@contextmanager
def hr(actor):
    with device_session(GAZ_ORG,actor,write=True) as (cur,org,m):
        if m["branch_id"] is not None: raise PermissionError()
        yield cur,org

def lock(cur,org):
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",("compliance:"+org,))

def audit(cur,org,actor,action,ref):
    cur.execute("INSERT INTO attendance.audit_logs(organization_id,actor_subject,action,entity_type,entity_id) VALUES (%s,%s,%s,'compliance',%s)",(org,actor,action,str(ref)))

async def identity(authorization:str=Header(default="")):
    return await verified_identity(authorization)

@contextmanager
def hod(user):
    with psycopg.connect(os.environ["DATABASE_URL"],row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.organization_id',%s,true)",(GAZ_ORG,))
            lock(cur,GAZ_ORG)
            cur.execute("SELECT department_id FROM attendance.compliance_hods WHERE organization_id=%s AND email=%s",(GAZ_ORG,user["email"]))
            departments=[r["department_id"] for r in cur.fetchall()]
            if not departments: raise PermissionError()
            yield cur,GAZ_ORG,departments

class Period(BaseModel):
    start:date
    end:date
class Review(BaseModel):
    status:str
    reason:str=Field(max_length=1000)
class Contact(BaseModel):
    employee_id:UUID
    email:str
class HODGrant(BaseModel):
    department_id:UUID
    email:str
class Approval(BaseModel):
    employee_id:UUID
    kind:str
    assignment_ids:list[UUID]=Field(min_length=1,max_length=30)

def reconcile(cur,org,actor,start,end,now):
    # Both manual and scheduled refreshes hold the same tenant lock before reading.
    rows=timesheet_data(actor,start,end,session_factory=lambda:nullcontext((cur,org,{})))
    found=list(candidates(rows,now))
    for r,kind,evidence in found:
        cur.execute("""INSERT INTO attendance.compliance_incidents(organization_id,assignment_id,employee_id,work_date,kind,evidence)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(organization_id,assignment_id,kind) DO NOTHING""",
        (org,r["id"],r["employee_id"],r["work_date"],kind,evidence))
    # Withdraw candidates no longer supported, unless already attached to an approved warning.
    current={(str(r["id"]),k):ev for r,k,ev in found}
    cur.execute("""SELECT i.assignment_id,i.kind,i.evidence,i.status FROM attendance.compliance_incidents i
        WHERE i.organization_id=%s AND i.work_date BETWEEN %s AND %s AND NOT EXISTS
        (SELECT 1 FROM attendance.compliance_warning_items w WHERE (w.organization_id,w.assignment_id,w.kind)=(i.organization_id,i.assignment_id,i.kind))""",(org,start,end))
    for i in cur.fetchall():
        ev=current.get((str(i["assignment_id"]),i["kind"]))
        if ev is None or ev!=i["evidence"] or i["status"]=="withdrawn":
            cur.execute("""UPDATE attendance.compliance_incidents SET status=%s,evidence=COALESCE(%s,evidence),reason=NULL,reviewed_by=NULL,reviewed_at=NULL
            WHERE organization_id=%s AND assignment_id=%s AND kind=%s""",
            ("pending" if ev else "withdrawn",ev,org,i["assignment_id"],i["kind"]))
    audit(cur,org,actor,"compliance.refresh",start)
    return {"candidates":len(found)}

@router.post("/refresh")
def refresh(body:Period,actor=Depends(gaz_subject)):
    if not 0<=(body.end-body.start).days<=90: raise HTTPException(400,"Select up to 91 days")
    def run():
        with hr(actor) as (cur,org):
            lock(cur,org)
            return reconcile(cur,org,actor,body.start,body.end,datetime.now(timezone.utc))
    return safe(run)


def incident_rows(cur,org,depts=None):
    cur.execute("""SELECT i.*,e.full_name,e.employee_number,d.name department,
       EXISTS(SELECT 1 FROM attendance.compliance_warning_items w WHERE (w.organization_id,w.assignment_id,w.kind)=(i.organization_id,i.assignment_id,i.kind)) AS locked
       FROM attendance.compliance_incidents i JOIN attendance.employees e ON (i.organization_id,i.employee_id)=(e.organization_id,e.id)
       LEFT JOIN attendance.departments d ON (e.organization_id,e.department_id)=(d.organization_id,d.id)
       WHERE i.organization_id=%s AND (%s::uuid[] IS NULL OR e.department_id=ANY(%s::uuid[]))
       ORDER BY i.work_date DESC,e.full_name LIMIT 5001""",(org,depts,depts))
    rows=cur.fetchall()
    if len(rows)>5000: raise HTTPException(413,"Compliance history exceeds current review limit")
    return rows

def groups(rows,contacts):
    buckets={}
    for r in sorted(rows,key=lambda r:(r["work_date"],str(r["assignment_id"]))):
        if r["status"]!="unexcused" or r["locked"]: continue
        key=(r["employee_id"],r["kind"],r["work_date"].strftime("%Y-%m"))
        buckets.setdefault(key,[]).append(r)
    out=[]
    for (employee,kind,month),rs in buckets.items():
        n=threshold(kind)
        if len(rs)<n: continue
        chosen=rs[:n]
        out.append({"employee_id":employee,"full_name":rs[0]["full_name"],"department":rs[0]["department"],"kind":kind,"month":month,
            "dates":[r["work_date"] for r in chosen],"assignment_ids":[r["assignment_id"] for r in chosen],
            "recipient":contacts.get(employee),"evidence":[r["evidence"] for r in chosen]})
    return out

def contacts(cur,org):
    cur.execute("SELECT employee_id,email FROM attendance.compliance_contacts WHERE organization_id=%s",(org,))
    return {r["employee_id"]:r["email"] for r in cur.fetchall()}

@router.get("")
def overview(actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            rows=incident_rows(cur,org)
            cur.execute("""SELECT w.*,e.full_name FROM attendance.compliance_warnings w JOIN attendance.employees e ON (w.organization_id,w.employee_id)=(e.organization_id,e.id) WHERE w.organization_id=%s ORDER BY w.approved_at DESC LIMIT 500""",(org,))
            warnings=cur.fetchall()
            cur.execute("SELECT department_id,email FROM attendance.compliance_hods WHERE organization_id=%s ORDER BY email",(org,))
            grants=cur.fetchall()
            return {"incidents":rows,"queue":groups(rows,contacts(cur,org)),"warnings":warnings,"hods":grants,"thresholds":{"late":threshold("late"),"absence":threshold("absence")},"smtp_enabled":os.getenv("GAZ_EMAIL_ENABLED")=="true"}
    return safe(run)

def diagnostic_flags(row,now):
    """Observation only; never convert incomplete scan evidence to misconduct."""
    _,end=shift_window(row["work_date"],row["starts_at"],row["ends_at"],"Africa/Kampala")
    if now<end: return []
    flags=[]
    if row.get("late_seconds",0) and row["late_seconds"]>0: flags.append("observed_late_arrival")
    if row.get("early_departure_seconds",0) and row["early_departure_seconds"]>0: flags.append("possible_early_departure")
    if row.get("checkout_missing"): flags.append("missing_clock_out")
    if row.get("status") in ("coverage_unverified","absent"): flags.append("no_linked_punches")
    if row.get("status")=="review" and not row.get("checkout_missing"): flags.append("punch_review")
    return flags

@router.get("/diagnostics")
def diagnostics(start:date,end:date,branch:UUID|None=None,department:UUID|None=None,actor=Depends(gaz_subject)):
    if not 0<=(end-start).days<=90: raise HTTPException(400,"Select up to 91 days")
    def run():
        with hr(actor) as (cur,org):
            cur.execute("""SELECT e.id,e.full_name,b.name AS branch,d.name AS department
                FROM attendance.employees e JOIN attendance.branches b ON (e.organization_id,e.branch_id)=(b.organization_id,b.id)
                LEFT JOIN attendance.departments d ON (e.organization_id,e.department_id)=(d.organization_id,d.id)
                WHERE e.organization_id=%s AND e.active
                AND (%s::uuid IS NULL OR e.branch_id=%s) AND (%s::uuid IS NULL OR e.department_id=%s)
                ORDER BY e.full_name""",(org,branch,branch,department,department))
            employees=cur.fetchall()
            ids={str(e["id"]) for e in employees}
            rows=timesheet_data(actor,start,end,branch,department,session_factory=lambda:nullcontext((cur,org,{})))
            rows=[r for r in rows if str(r["employee_id"]) in ids]
            now=datetime.now(timezone.utc)
            covered={str(r["employee_id"]) for r in rows}
            missing=[e for e in employees if str(e["id"]) not in covered]
            counts={k:0 for k in ("observed_late_arrival","possible_early_departure","missing_clock_out","no_linked_punches","punch_review")}
            items=[]
            completed=0
            for row in rows:
                _,shift_end=shift_window(row["work_date"],row["starts_at"],row["ends_at"],"Africa/Kampala")
                if shift_end<=now: completed+=1
                flags=diagnostic_flags(row,now)
                if not flags: continue
                for flag in flags: counts[flag]+=1
                items.append({k:row.get(k) for k in ("employee_id","aa_staff_id","full_name","branch","department","work_date","shift","starts_at","ends_at","first_in","last_out","late_seconds","early_departure_seconds","status")} | {"flags":flags})
            return {"active_employees":len(employees),"employees_with_assignments":len(covered),"employees_without_assignments":missing,
                "assignments":len(rows),"ended_assignments":completed,"counts":counts,"observations":items,
                "notice":"Current active membership. Counts are observations, not disciplinary findings or verified absences. Leave, coverage and roster accuracy require HR review."}
    return safe(run)

@router.get("/hod")
def hod_list(user=Depends(identity)):
    def run():
        with hod(user) as (cur,org,depts): return incident_rows(cur,org,depts)
    return safe(run)

def review(cur,org,actor,assignment,kind,body,depts=None):
    if body.status not in ("excused","unexcused","pending") or not body.reason.strip():
        raise HTTPException(400,"Select a review status and record the justification or verification evidence")
    lock(cur,org)
    cur.execute("""UPDATE attendance.compliance_incidents i SET status=%s,reason=%s,reviewed_by=%s,reviewed_at=now()
       FROM attendance.employees e WHERE (i.organization_id,i.employee_id)=(e.organization_id,e.id)
       AND i.organization_id=%s AND i.assignment_id=%s AND i.kind=%s AND i.status<>'withdrawn'
       AND (%s::uuid[] IS NULL OR e.department_id=ANY(%s::uuid[]))
       AND NOT EXISTS(SELECT 1 FROM attendance.compliance_warning_items w WHERE (w.organization_id,w.assignment_id,w.kind)=(i.organization_id,i.assignment_id,i.kind))
       RETURNING i.assignment_id""",(body.status,body.reason.strip(),actor,org,assignment,kind,depts,depts))
    if not cur.fetchone(): raise HTTPException(409,"Incident unavailable, outside scope or already attached to a warning")
    audit(cur,org,actor,"compliance.review."+body.status,assignment)
    return {"saved":True}

@router.post("/review/{assignment}/{kind}")
def hr_review(assignment:UUID,kind:str,body:Review,actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org): return review(cur,org,actor,assignment,kind,body)
    return safe(run)

@router.post("/hod/review/{assignment}/{kind}")
def hod_review(assignment:UUID,kind:str,body:Review,user=Depends(identity)):
    def run():
        with hod(user) as (cur,org,depts): return review(cur,org,user["id"],assignment,kind,body,depts)
    return safe(run)

@router.post("/contact")
def contact(body:Contact,actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            lock(cur,org)
            cur.execute("""INSERT INTO attendance.compliance_contacts VALUES (%s,%s,%s)
                ON CONFLICT(organization_id,employee_id) DO UPDATE SET email=EXCLUDED.email""",(org,body.employee_id,email_address(body.email)))
            audit(cur,org,actor,"compliance.contact",body.employee_id)
        return {"saved":True}
    return safe(run)

@router.post("/hod-grant")
def grant(body:HODGrant,actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            lock(cur,org)
            cur.execute("INSERT INTO attendance.compliance_hods VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",(org,body.department_id,email_address(body.email)))
            audit(cur,org,actor,"compliance.hod.grant",body.department_id)
        return {"saved":True}
    return safe(run)

@router.post("/hod-revoke")
def revoke(body:HODGrant,actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            lock(cur,org)
            cur.execute("DELETE FROM attendance.compliance_hods WHERE organization_id=%s AND department_id=%s AND email=%s",(org,body.department_id,email_address(body.email)))
            audit(cur,org,actor,"compliance.hod.revoke",body.department_id)
        return {"saved":True}
    return safe(run)

def message(case):
    label="late arrivals" if case["kind"]=="late" else "absences"
    dates="\n".join("- "+str(d) for d in case["dates"])
    return ("GAZ attendance notice",f'Dear {case["full_name"]},\n\nFollowing attendance review, the following {label} were recorded as unexcused:\n{dates}\n\nPlease contact your Head of Department or HR if you believe any record is incorrect.\n\nHuman Resources | GAZ')

@router.post("/approve")
def approve(body:Approval,actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            lock(cur,org)
            matches=[c for c in groups(incident_rows(cur,org),contacts(cur,org)) if c["employee_id"]==body.employee_id and c["kind"]==body.kind and set(c["assignment_ids"])==set(body.assignment_ids)]
            if len(matches)!=1 or not matches[0]["recipient"]: raise HTTPException(409,"Queue changed or employee email missing; refresh")
            case=matches[0];subject,text=message(case)
            cur.execute("""INSERT INTO attendance.compliance_warnings(organization_id,employee_id,kind,recipient,subject,body,approved_by)
                VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",(org,body.employee_id,body.kind,case["recipient"],subject,text,actor))
            warning=cur.fetchone()["id"]
            for assignment in case["assignment_ids"]:
                cur.execute("INSERT INTO attendance.compliance_warning_items VALUES (%s,%s,%s,%s)",(org,assignment,body.kind,warning))
            audit(cur,org,actor,"compliance.approve",warning)
            return {"id":warning,"status":"approved"}
    return safe(run)

@router.post("/cancel/{warning}")
def cancel(warning:UUID,actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            lock(cur,org)
            cur.execute("UPDATE attendance.compliance_warnings SET status='cancelled' WHERE organization_id=%s AND id=%s AND status='approved' RETURNING id",(org,warning))
            if not cur.fetchone(): raise HTTPException(409,"Only an unsent approved warning can be cancelled")
            audit(cur,org,actor,"compliance.cancel",warning)
            return {"status":"cancelled"}
    return safe(run)

@router.post("/send/{warning}")
def send(warning:UUID,actor=Depends(gaz_subject)):
    # Explicit authorization and separate dispatch. Never retry an uncertain SMTP outcome automatically.
    if os.getenv("GAZ_EMAIL_ENABLED")!="true": raise HTTPException(503,"Email dispatch disabled")
    host=os.getenv("GAZ_SMTP_HOST"); sender=os.getenv("GAZ_SMTP_FROM"); username=os.getenv("GAZ_SMTP_USER"); password=os.getenv("GAZ_SMTP_PASSWORD")
    if not all((host,sender,username,password)): raise HTTPException(503,"SMTP configuration incomplete")
    sender=email_address(sender)
    def run():
        with hr(actor) as (cur,org):
            lock(cur,org)
            cur.execute("""UPDATE attendance.compliance_warnings w SET status='sending'
                WHERE w.organization_id=%s AND w.id=%s AND w.status='approved' AND EXISTS
                (SELECT 1 FROM attendance.compliance_contacts c WHERE c.organization_id=w.organization_id AND c.employee_id=w.employee_id AND c.email=w.recipient)
                RETURNING w.recipient,w.subject,w.body""",(org,warning))
            row=cur.fetchone()
            if not row: raise HTTPException(409,"Warning not approved, already dispatched, or recipient changed")
            audit(cur,org,actor,"compliance.send.start",warning)
        status="uncertain"
        try:
            msg=EmailMessage();msg["From"]=sender;msg["To"]=row["recipient"];msg["Subject"]=row["subject"];msg["Message-ID"]=f"<gaz-{warning}@{sender.split('@')[1]}>";msg.set_content(row["body"])
            with smtplib.SMTP(host,int(os.getenv("GAZ_SMTP_PORT","587")),timeout=20) as smtp:
                smtp.starttls(context=ssl.create_default_context());smtp.login(username,password)
                if not smtp.send_message(msg): status="sent"
        except (OSError,smtplib.SMTPException,ValueError):
            pass
        with hr(actor) as (cur,org):
            cur.execute("UPDATE attendance.compliance_warnings SET status=%s,sent_at=CASE WHEN %s='sent' THEN now() ELSE NULL END WHERE organization_id=%s AND id=%s AND status='sending'",(status,status,org,warning))
            audit(cur,org,actor,"compliance.send."+status,warning)
        return {"status":status}
    return safe(run)
