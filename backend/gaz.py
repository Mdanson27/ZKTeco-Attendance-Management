"""Authenticated GAZ HR workspace; all data scoped to one organization."""
import csv, io, os, hashlib, json
from datetime import date, datetime, time, timedelta, timezone
from collections import defaultdict
from uuid import UUID
from pathlib import Path
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
import psycopg
from .gaz_auth import GAZ_ORG, OWNER_EMAIL, gaz_subject
from .device_management import device_session, list_devices
from .employee_management import register_employee, create_department, map_pin, set_employee_active
from .attendance_processing import Event, shift_window, summarize, first_last, scan_groups, classify_scan_groups
from .dashboard import csv_cell

router = APIRouter(prefix="/api/gaz")
TZ = ZoneInfo("Africa/Kampala")

def query(actor, sql, params=()):
    with device_session(GAZ_ORG, actor) as (cur, org, member):
        cur.execute(sql, (org, *params))
        return cur.fetchall()

def safe(fn, *args):
    try:
        return fn(*args)
    except PermissionError:
        raise HTTPException(403,"GAZ workspace membership required")
    except (ValueError, LookupError):
        raise HTTPException(400,"Invalid or unavailable record")
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409,"Record already exists")
    except psycopg.Error:
        raise HTTPException(503,"Database operation unavailable")

@router.get("/config")
def config():
    return {"authUrl":os.environ.get("NEON_AUTH_URL","")}

@router.get("/session")
def session(actor=Depends(gaz_subject)):
    def access():
        with device_session(GAZ_ORG, actor) as (cur,org,member):
            return {"email":OWNER_EMAIL,"role":member["role"],"organization":"GAZ"}
    return safe(access)

@router.get("/catalog")
def catalog(actor=Depends(gaz_subject)):
    def load():
        with device_session(GAZ_ORG,actor) as (cur,org,m):
            result={}
            for name,sql in {
                "branches":"SELECT id,name,code,active FROM attendance.branches WHERE organization_id=%s ORDER BY name",
                "departments":"SELECT id,name FROM attendance.departments WHERE organization_id=%s ORDER BY name",
                "shifts":"SELECT id,name,starts_at::text,ends_at::text,grace_minutes FROM attendance.shifts WHERE organization_id=%s ORDER BY name",
                "employees":"SELECT e.id,e.employee_number,e.full_name,e.active,e.branch_id,e.department_id,b.name AS branch_name,d.name AS department_name FROM attendance.employees e JOIN attendance.branches b ON (e.organization_id,e.branch_id)=(b.organization_id,b.id) LEFT JOIN attendance.departments d ON (e.organization_id,e.department_id)=(d.organization_id,d.id) WHERE e.organization_id=%s ORDER BY e.full_name,e.id LIMIT 5000",
                "devices":"SELECT id,label,model,enabled,last_seen_at,serial_number,branch_id FROM attendance.devices WHERE organization_id=%s AND NOT test_only ORDER BY label"
            }.items():
                cur.execute(sql,(org,))
                result[name]=cur.fetchall()
            cur.execute("""SELECT m.employee_id,m.device_pin,d.serial_number,d.label,b.name AS station
                FROM attendance.device_employee_mappings m JOIN attendance.devices d
                ON (m.organization_id,m.device_id)=(d.organization_id,d.id)
                JOIN attendance.branches b ON (d.organization_id,d.branch_id)=(b.organization_id,b.id)
                WHERE m.organization_id=%s AND NOT d.test_only ORDER BY d.label,m.device_pin""",(org,))
            result["scanner_links"]=cur.fetchall()
            cur.execute("""SELECT DISTINCT ON (entity_id) entity_id AS serial_number,metadata
                FROM attendance.audit_logs WHERE organization_id=%s AND action='device.roster_observed'
                ORDER BY entity_id,id DESC""",(org,))
            result["observed_rosters"]=cur.fetchall()
            # Current official roster metadata is recorded by the audited roster import.
            # Keep archived employee identities and original scanner records available.
            cur.execute("""SELECT DISTINCT ON (a.entity_id) a.entity_id AS employee_id,
                a.metadata->>'official_hr_id' AS official_hr_id,
                a.metadata->>'job_title' AS job_title,
                a.metadata->>'declared_shift' AS declared_shift,
                a.metadata->>'match_state' AS match_state,
                a.metadata->>'effective_date' AS effective_date,
                a.metadata->'hr_profile'->>'hr_staff_id' AS hr_staff_id,
                'AA-' || NULLIF(a.metadata->'hr_profile'->>'hr_staff_id','') AS aa_staff_id,
                a.metadata->'hr_profile'->>'hr_name' AS hr_name,
                a.metadata->'hr_profile'->>'hr_department' AS hr_department,
                a.metadata->'hr_profile'->>'hr_station' AS hr_station,
                CASE WHEN %s THEN COALESCE(c.email,a.metadata->'hr_profile'->>'email') END AS hr_email,
                CASE WHEN %s THEN a.metadata->'hr_profile'->>'username' END AS hr_username,
                CASE WHEN %s THEN a.metadata->'hr_profile'->>'phone' END AS hr_phone,
                CASE WHEN %s THEN a.metadata->'hr_profile'->>'gender' END AS hr_gender
                FROM attendance.audit_logs a
                JOIN attendance.employees e ON a.organization_id=e.organization_id AND a.entity_id=e.id::text
                LEFT JOIN attendance.compliance_contacts c ON (c.organization_id,c.employee_id)=(e.organization_id,e.id)
                WHERE a.organization_id=%s AND a.action='employee.roster_imported'
                ORDER BY a.entity_id,a.id DESC""",(m["role"] in ("owner","hr_admin"),)*4+(org,))
            result["official_roster"]=cur.fetchall()
            return result
    return safe(load)

class Branch(BaseModel):
    name: str=Field(min_length=1,max_length=120)
    code: str=Field(min_length=1,max_length=32)

class Department(BaseModel):
    name: str=Field(min_length=1,max_length=120)

class Employee(BaseModel):
    hr_staff_id: str=Field(min_length=1,max_length=64)
    full_name: str=Field(min_length=1,max_length=200)
    station_code: str=Field(min_length=1,max_length=32)
    department: str=Field(min_length=1,max_length=120)
    designation: str=Field(min_length=1,max_length=120)
    hr_shift: str=Field(min_length=1,max_length=120)
    work_email: str=Field(default="",max_length=254)
    scanner_serial: str=Field(default="",max_length=120)
    scanner_pin: str=Field(default="",max_length=64)
    scanner_evidence: str=Field(default="",max_length=500)
    verified_emails: bool=False
    verified_scanners: bool=False

class Shift(BaseModel):
    name: str=Field(min_length=1,max_length=120)
    starts_at: time
    ends_at: time
    grace_minutes: int=Field(ge=0,le=180)

class Assignment(BaseModel):
    employee_id: UUID
    shift_id: UUID
    work_date: date

class BulkAssignment(BaseModel):
    employee_ids: list[UUID]=Field(min_length=1,max_length=200)
    shift_id: UUID
    start: date
    end: date
    weekdays: list[int]=Field(min_length=1,max_length=7)
    preview_token: str|None=Field(default=None,max_length=64)

class PinMapping(BaseModel):
    employee_id: UUID
    device_id: UUID
    pin: str=Field(min_length=1,max_length=64)

class Active(BaseModel):
    active: bool

def insert_audited(actor, sql, params, entity, action):
    with device_session(GAZ_ORG,actor,write=True) as (cur,org,m):
        if m["branch_id"] is not None:
            raise PermissionError()
        cur.execute(sql,(org,*params))
        row=cur.fetchone()
        if not row:
            raise ValueError()
        cur.execute("INSERT INTO attendance.audit_logs(organization_id,actor_subject,action,entity_type,entity_id) VALUES (%s,%s,%s,%s,%s)",
                    (org,actor,action,entity,str(row["id"])))
        return row

@router.post("/branches")
def branch_add(body:Branch,actor=Depends(gaz_subject)):
    return safe(insert_audited,actor,"INSERT INTO attendance.branches(organization_id,name,code) VALUES (%s,%s,%s) RETURNING id,name,code",
                (body.name.strip(),body.code.strip().upper()),"branch","branch.create")

@router.post("/departments")
def department_add(body:Department,actor=Depends(gaz_subject)):
    return safe(create_department,GAZ_ORG,actor,body.name)

@router.post("/employees")
def employee_add(body:Employee,actor=Depends(gaz_subject)):
    # Same validated transaction as CSV onboarding, including duplicate HR ID checks.
    from .onboarding import HEADERS, Batch, process
    stream=io.StringIO(newline="")
    writer=csv.DictWriter(stream,fieldnames=HEADERS)
    writer.writeheader()
    writer.writerow({key:getattr(body,key) for key in HEADERS})
    batch=Batch(csv_text=stream.getvalue(),verified_emails=body.verified_emails,verified_scanners=body.verified_scanners)
    return safe(process,batch,actor,True)

@router.patch("/employees/{employee_id}")
def employee_active(employee_id:UUID,body:Active,actor=Depends(gaz_subject)):
    return safe(set_employee_active,GAZ_ORG,actor,employee_id,body.active)

@router.post("/mappings")
def mapping_add(body:PinMapping,actor=Depends(gaz_subject)):
    return safe(map_pin,GAZ_ORG,actor,body.employee_id,body.device_id,body.pin)

@router.post("/shifts")
def shift_add(body:Shift,actor=Depends(gaz_subject)):
    if body.starts_at==body.ends_at or body.starts_at.tzinfo or body.ends_at.tzinfo:
        raise HTTPException(400,"Enter distinct local shift times")
    return safe(insert_audited,actor,"INSERT INTO attendance.shifts(organization_id,name,starts_at,ends_at,grace_minutes) VALUES (%s,%s,%s,%s,%s) RETURNING id,name",
                (body.name.strip(),body.starts_at,body.ends_at,body.grace_minutes),"shift","shift.create")

@router.post("/assignments")
def assign(body:Assignment,actor=Depends(gaz_subject)):
    def run():
        with device_session(GAZ_ORG,actor,write=True) as (cur,org,m):
            if m["branch_id"] is not None:
                raise PermissionError()
            # Serialize per employee so overlapping assignments cannot be inserted concurrently.
            cur.execute("SELECT id FROM attendance.employees WHERE organization_id=%s AND id=%s AND active FOR UPDATE",(org,body.employee_id))
            if not cur.fetchone(): raise ValueError()
            cur.execute("SELECT starts_at,ends_at FROM attendance.shifts WHERE organization_id=%s AND id=%s",(org,body.shift_id))
            sh=cur.fetchone()
            if not sh: raise ValueError()
            start,end=shift_window(body.work_date,sh["starts_at"],sh["ends_at"],"Africa/Kampala")
            cur.execute("SELECT a.work_date,s.starts_at,s.ends_at FROM attendance.shift_assignments a JOIN attendance.shifts s ON (a.organization_id,a.shift_id)=(s.organization_id,s.id) WHERE a.organization_id=%s AND a.employee_id=%s AND a.work_date BETWEEN %s AND %s",(org,body.employee_id,body.work_date-timedelta(days=1),body.work_date+timedelta(days=1)))
            for old in cur.fetchall():
                a,b=shift_window(old["work_date"],old["starts_at"],old["ends_at"],"Africa/Kampala")
                if a<end and start<b: raise HTTPException(409,"Overlapping employee shift")
            cur.execute("INSERT INTO attendance.shift_assignments(organization_id,employee_id,shift_id,work_date) VALUES (%s,%s,%s,%s) RETURNING id",(org,body.employee_id,body.shift_id,body.work_date))
            row=cur.fetchone()
            cur.execute("INSERT INTO attendance.audit_logs(organization_id,actor_subject,action,entity_type,entity_id) VALUES (%s,%s,'shift.assign','shift_assignment',%s)",(org,actor,str(row["id"])))
            return row
    return safe(run)

def bulk_work_dates(start,end,weekdays):
    if end<start or (end-start).days>92:
        raise HTTPException(400,"Select a schedule of at most 93 days")
    if not weekdays or any(d not in range(7) for d in weekdays) or len(set(weekdays))!=len(weekdays):
        raise HTTPException(400,"Select distinct weekdays (Monday=0 through Sunday=6)")
    dates=[start+timedelta(days=i) for i in range((end-start).days+1) if (start+timedelta(days=i)).weekday() in weekdays]
    if not dates: raise HTTPException(400,"No work dates match the selected weekdays")
    return dates

def bulk_assignment_status(day,shift_id,shift,existing):
    start,end=shift_window(day,shift["starts_at"],shift["ends_at"],"Africa/Kampala")
    exact=False
    for old in existing:
        if abs((old["work_date"]-day).days)>1: continue
        if old["work_date"]==day:
            if str(old["shift_id"])==str(shift_id): exact=True
            else: return "conflict"
        else:
            a,b=shift_window(old["work_date"],old["starts_at"],old["ends_at"],"Africa/Kampala")
            if a<end and start<b: return "conflict"
    return "existing" if exact else "new"

@router.post("/assignments/bulk")
def bulk_assign(body:BulkAssignment,actor=Depends(gaz_subject)):
    dates=bulk_work_dates(body.start,body.end,body.weekdays)
    ids=sorted(set(body.employee_ids))
    if len(ids)!=len(body.employee_ids):
        raise HTTPException(400,"Duplicate employee selections")
    if len(ids)*len(dates)>10000:
        raise HTTPException(400,"Select at most 10000 employee work dates at a time")
    def run():
        with device_session(GAZ_ORG,actor,write=True) as (cur,org,m):
            if m["branch_id"] is not None: raise PermissionError()
            # Same lock order as individual assignment; a preview does not insert records.
            cur.execute("SELECT id FROM attendance.employees WHERE organization_id=%s AND id=ANY(%s::uuid[]) AND active ORDER BY id FOR UPDATE",(org,ids))
            if len(cur.fetchall())!=len(ids): raise HTTPException(400,"All selected employees must be active and belong to this organization")
            cur.execute("SELECT id,name,starts_at,ends_at,grace_minutes FROM attendance.shifts WHERE organization_id=%s AND id=%s FOR SHARE",(org,body.shift_id))
            shift=cur.fetchone()
            if not shift: raise HTTPException(400,"Shift template not found")
            cur.execute("""SELECT a.employee_id,a.work_date,a.shift_id,s.starts_at,s.ends_at
                FROM attendance.shift_assignments a JOIN attendance.shifts s ON (a.organization_id,a.shift_id)=(s.organization_id,s.id)
                WHERE a.organization_id=%s AND a.employee_id=ANY(%s::uuid[]) AND a.work_date BETWEEN %s AND %s""",
                (org,ids,dates[0]-timedelta(days=1),dates[-1]+timedelta(days=1)))
            prior=defaultdict(list)
            for row in cur.fetchall(): prior[str(row["employee_id"])].append(row)
            plan=[(str(e),day.isoformat(),bulk_assignment_status(day,body.shift_id,shift,prior[str(e)])) for e in ids for day in dates]
            counts={status:sum(p[2]==status for p in plan) for status in ("new","existing","conflict")}
            token=hashlib.sha256(json.dumps([str(body.shift_id),str(shift["starts_at"]),str(shift["ends_at"]),shift["grace_minutes"],plan],separators=(",",":")).encode()).hexdigest()
            result={"employees":len(ids),"work_dates":len(dates),"dates":[d.isoformat() for d in dates],"shift":shift["name"],"starts_at":str(shift["starts_at"]),"ends_at":str(shift["ends_at"]),"grace_minutes":shift["grace_minutes"],**counts,"conflicts":[{"employee_id":e,"work_date":d} for e,d,s in plan if s=="conflict"],"preview_token":token,"created":0}
            if body.preview_token is None: return result
            if body.preview_token!=token: raise HTTPException(409,"Schedule changed; preview again")
            if counts["conflict"]: raise HTTPException(409,"Conflicting shifts must be resolved before saving")
            new_rows=[(org,e,body.shift_id,date.fromisoformat(d)) for e,d,s in plan if s=="new"]
            for args in new_rows:
                cur.execute("INSERT INTO attendance.shift_assignments(organization_id,employee_id,shift_id,work_date) VALUES (%s,%s,%s,%s) RETURNING id",args)
                row=cur.fetchone()
                cur.execute("INSERT INTO attendance.audit_logs(organization_id,actor_subject,action,entity_type,entity_id) VALUES (%s,%s,'shift.assign','shift_assignment',%s)",(org,actor,str(row["id"])))
            result["created"]=len(new_rows)
            return result
    return safe(run)

def period(start,end):
    if end<start or (end-start).days>92:
        raise HTTPException(400,"Select a period of at most 93 days")
    a=datetime.combine(start,time.min,TZ)
    b=datetime.combine(end+timedelta(days=1),time.min,TZ)
    return a,b

def normalize_hr_staff_id(value):
    # Keep identifiers as strings: 001 is not 1.
    value = value.strip()
    if value.upper().startswith("AA-"):
        value = value[3:]
    if not value or len(value)>64 or not value.isascii() or not value.isdigit():
        raise HTTPException(400,"Supply the exact HR Staff ID or AA-prefixed identifier")
    return value

def resolve_hr_employee(actor,value):
    hr_id=normalize_hr_staff_id(value)
    rows=query(actor,"""WITH latest AS (
        SELECT DISTINCT ON (entity_id) entity_id,metadata FROM attendance.audit_logs
        WHERE organization_id=%s AND action='employee.roster_imported'
        ORDER BY entity_id,id DESC)
        SELECT e.id FROM latest a JOIN attendance.employees e ON e.id::text=a.entity_id
        WHERE e.organization_id=attendance.current_organization()
        AND a.metadata->'hr_profile'->>'hr_staff_id'=%s""",(hr_id,))
    if not rows: raise HTTPException(404,"HR Staff ID not found")
    if len(rows)!=1: raise HTTPException(409,"HR Staff ID requires reconciliation")
    return rows[0]["id"]

def raw_report_data(actor,start,end,branch=None,department=None,employee=None,*,session_factory=None):
    a,b=period(start,end)
    with (session_factory() if session_factory else device_session(GAZ_ORG,actor)) as (cur,org,m):
        cur.execute("""SELECT r.id,r.occurred_at,r.device_pin,r.punch_code,r.verify_code,r.branch_id,b.name AS branch,d.label AS device,d.serial_number,
          e.id AS employee_id,e.full_name,e.employee_number,e.department_id,
          h.hr_staff_id, 'AA-' || h.hr_staff_id AS aa_staff_id,
          COALESCE(p.interpretation,'unresolved') interpretation,COALESCE(p.processing_status,'pending') processing_status
          FROM attendance.raw_events r JOIN attendance.branches b ON (r.organization_id,r.branch_id)=(b.organization_id,b.id)
          JOIN attendance.devices d ON (r.organization_id,r.device_id)=(d.organization_id,d.id)
          LEFT JOIN attendance.processed_events p ON (r.organization_id,r.id)=(p.organization_id,p.raw_event_id)
          LEFT JOIN attendance.employees e ON (p.organization_id,p.employee_id)=(e.organization_id,e.id)
          LEFT JOIN LATERAL (SELECT NULLIF(a.metadata->'hr_profile'->>'hr_staff_id','') AS hr_staff_id
            FROM attendance.audit_logs a WHERE a.organization_id=e.organization_id
            AND a.entity_id=e.id::text AND a.action='employee.roster_imported'
            ORDER BY a.id DESC LIMIT 1) h ON true
          WHERE r.organization_id=%s AND r.source='device' AND NOT d.test_only
          AND r.occurred_at >= %s AND r.occurred_at < %s
          AND (%s::uuid IS NULL OR r.branch_id=%s) AND (%s::uuid IS NULL OR e.department_id=%s)
          AND (%s::uuid IS NULL OR e.id=%s) ORDER BY r.occurred_at DESC,r.id DESC LIMIT 20001""",
          (org,a,b,branch,branch,department,department,employee,employee))
        rows=cur.fetchall()
        if len(rows)>20000: raise HTTPException(413,"Narrow report period; maximum 20,000 rows")
        return rows

def report_data(actor,start,end,branch=None,department=None,employee=None,*,session_factory=None):
    period(start,end)
    # Derive across all authorized stations before applying the display station filter.
    roster=roster_data(actor,start-timedelta(days=1),end+timedelta(days=1),None,department,employee,session_factory=session_factory) if (end-start).days<=90 else roster_data(actor,start,end,None,department,employee,session_factory=session_factory)
    rows=raw_report_data(actor,start,end,None,department,employee,session_factory=session_factory)
    if any(sh["ends_at"]<sh["starts_at"] for sh in roster):
        rows=raw_report_data(actor,start-timedelta(days=1),end+timedelta(days=1),None,department,employee,session_factory=session_factory) if (end-start).days<=90 else rows
    now=datetime.now(timezone.utc)
    classify_scan_groups(scan_groups(rows,roster,"Africa/Kampala"),now)
    for r in rows:
        r["source_interpretation"]=r["interpretation"]
        r["source_processing_status"]=r["processing_status"]
        if r.get("policy_interpretation") and r["policy_interpretation"]!="unresolved":
            r["interpretation"]=r["policy_interpretation"]
            r["processing_status"]="policy_derived"
        else:
            r["interpretation"]="unresolved"
    return [r for r in rows if start<=r["occurred_at"].astimezone(TZ).date()<=end and (branch is None or r["branch_id"]==branch)]

def member_scope_data(actor,start,end,branch=None,department=None):
    # Membership is the current operational assignment, not the scanner location.
    if (branch is None)==(department is None):
        raise HTTPException(400,"Select exactly one station or department")
    staff=query(actor,"""SELECT id FROM attendance.employees WHERE organization_id=%s AND active
        AND (%s::uuid IS NULL OR branch_id=%s) AND (%s::uuid IS NULL OR department_id=%s)""",
        (branch,branch,department,department))
    ids={str(r["id"]) for r in staff}
    if not ids: return []
    return [r for r in report_data(actor,start,end,None,None,None) if str(r.get("employee_id")) in ids]

@router.get("/attendance")
def attendance(start:date,end:date,branch:UUID|None=None,department:UUID|None=None,employee:UUID|None=None,hr_staff_id:str|None=None,member_scope:bool=False,actor=Depends(gaz_subject)):
    if member_scope:
        if employee is not None or hr_staff_id is not None: raise HTTPException(400,"Choose one report scope")
        return safe(member_scope_data,actor,start,end,branch,department)
    if employee is not None and hr_staff_id is not None:
        raise HTTPException(400,"Choose one employee identifier")
    if hr_staff_id is not None:
        employee=safe(resolve_hr_employee,actor,hr_staff_id)
    return safe(report_data,actor,start,end,branch,department,employee)

def roster_data(actor,start,end,branch=None,department=None,employee=None,*,session_factory=None):
    period(start,end)
    with (session_factory() if session_factory else device_session(GAZ_ORG,actor)) as (cur,org,m):
        cur.execute("""SELECT a.id,a.work_date,e.id employee_id,e.employee_number,e.full_name,b.name AS branch,
          h.hr_staff_id,'AA-' || h.hr_staff_id AS aa_staff_id,
          d.name AS department,s.name AS shift,s.starts_at,s.ends_at,s.grace_minutes
          FROM attendance.shift_assignments a JOIN attendance.employees e ON (a.organization_id,a.employee_id)=(e.organization_id,e.id)
          JOIN attendance.shifts s ON (a.organization_id,a.shift_id)=(s.organization_id,s.id)
          JOIN attendance.branches b ON (e.organization_id,e.branch_id)=(b.organization_id,b.id)
          LEFT JOIN attendance.departments d ON (e.organization_id,e.department_id)=(d.organization_id,d.id)
          LEFT JOIN LATERAL (SELECT NULLIF(al.metadata->'hr_profile'->>'hr_staff_id','') AS hr_staff_id
            FROM attendance.audit_logs al WHERE al.organization_id=e.organization_id
            AND al.entity_id=e.id::text AND al.action='employee.roster_imported'
            ORDER BY al.id DESC LIMIT 1) h ON true
          WHERE a.organization_id=%s AND a.work_date BETWEEN %s AND %s
          AND (%s::uuid IS NULL OR e.branch_id=%s) AND (%s::uuid IS NULL OR e.department_id=%s)
          AND (%s::uuid IS NULL OR e.id=%s) ORDER BY a.work_date,e.full_name LIMIT 5001""",
          (org,start,end,branch,branch,department,department,employee,employee))
        roster=cur.fetchall()
        if len(roster)>5000: raise HTTPException(413,"Narrow roster period")
    return roster

@router.get("/roster")
def roster(start:date,end:date,branch:UUID|None=None,department:UUID|None=None,employee:UUID|None=None,actor=Depends(gaz_subject)):
    return safe(roster_data,actor,start,end,branch,department,employee)

def analytics_data(actor,start,end,branch=None,department=None,employee=None):
    rows=report_data(actor,start,end,branch,department,employee)
    # Raw observations are not a measure of scheduled attendance or verified presence.
    days=defaultdict(int); stations=defaultdict(int); methods=defaultdict(int); hours=defaultdict(int); staff=set(); events=defaultdict(int); devices=defaultdict(int); identities=defaultdict(int); weekdays=defaultdict(int); daily_staff=defaultdict(set)
    for row in rows:
        stamp=row["occurred_at"].astimezone(TZ)
        days[stamp.date().isoformat()]+=1
        hours[f"{stamp.hour:02d}:00"]+=1
        stations[row["branch"]]+=1
        methods[str(row["verify_code"])]+=1
        events[row["interpretation"]]+=1
        devices[row["device"]]+=1
        weekdays[stamp.strftime("%A")]+=1
        identities["Linked" if row["employee_id"] else "Unlinked"]+=1
        if row["employee_id"]:
            staff.add(str(row["employee_id"]))
            daily_staff[stamp.date().isoformat()].add(str(row["employee_id"]))
    roster=roster_data(actor,start,end,branch,department,employee)
    return {"punches":len(rows),"identified_employees":len(staff),"unresolved":sum(r["interpretation"]=="unresolved" for r in rows),
            "scheduled_assignments":len(roster),"by_day":dict(sorted(days.items())),"by_station":dict(stations),"by_hour":dict(sorted(hours.items())),
            "by_verification":dict(methods),"by_event":dict(events),"by_device":dict(devices),"by_identity":dict(identities),"by_weekday":{d:weekdays[d] for d in ("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday")},"by_day_staff":{d:len(daily_staff[d]) for d in sorted(days)},"attendance_rate":None,"notice":"Attendance rates, absences and approved hours require confirmed shift policies, identity reconciliation and verified data coverage."}

@router.get("/analytics")
def analytics(start:date,end:date,branch:UUID|None=None,department:UUID|None=None,employee:UUID|None=None,actor=Depends(gaz_subject)):
    return safe(analytics_data,actor,start,end,branch,department,employee)

@router.get("/audit")
def audit(actor=Depends(gaz_subject)):
    return safe(query,actor,"SELECT occurred_at,action,entity_type,entity_id FROM attendance.audit_logs WHERE organization_id=%s ORDER BY occurred_at DESC LIMIT 200")

class VerifiedPinMapping(PinMapping):
    hr_staff_id: str=Field(min_length=1,max_length=64)
    evidence_reference: str=Field(min_length=8,max_length=500)
    confirmed: bool

@router.post("/identity-review/link")
def verified_mapping(body:VerifiedPinMapping,actor=Depends(gaz_subject)):
    if not body.confirmed:
        raise HTTPException(400,"Confirm current scanner ownership with HR before linking")
    return safe(map_pin,GAZ_ORG,actor,body.employee_id,body.device_id,body.pin,normalize_hr_staff_id(body.hr_staff_id),body.evidence_reference)

@router.get("/identity-review")
def identity_review(actor=Depends(gaz_subject)):
    """Read-only PIN inventory. Current mappings are not historical proof."""
    def load():
        with device_session(GAZ_ORG,actor) as (cur,org,member):
            if member["branch_id"] is not None:
                raise PermissionError("Organization-wide review required")
            cur.execute("""WITH events AS (
                SELECT r.device_id,r.device_pin,count(*) AS punches,
                    min(r.occurred_at) AS first_seen,max(r.occurred_at) AS last_seen,
                    count(*) FILTER (WHERE p.employee_id IS NULL) AS unassociated,
                    count(*) FILTER (WHERE p.employee_id IS NOT NULL AND
                        p.employee_id IS DISTINCT FROM m.employee_id) AS conflicting
                FROM attendance.raw_events r
                JOIN attendance.devices d ON (r.organization_id,r.device_id)=(d.organization_id,d.id)
                LEFT JOIN attendance.processed_events p ON (r.organization_id,r.id)=(p.organization_id,p.raw_event_id)
                LEFT JOIN attendance.device_employee_mappings m ON (r.organization_id,r.device_id,r.device_pin)=(m.organization_id,m.device_id,m.device_pin)
                WHERE r.organization_id=%s AND r.source='device' AND NOT d.test_only
                GROUP BY r.device_id,r.device_pin
            ), pins AS (
                SELECT device_id,device_pin FROM events
                UNION SELECT device_id,device_pin FROM attendance.device_employee_mappings WHERE organization_id=%s
            )
            SELECT d.id AS device_id,d.serial_number,d.label AS device,b.name AS station,
                k.device_pin,m.employee_id,e.employee_number,e.full_name,e.active,e.department_id,
                coalesce(v.punches,0) AS punches,v.first_seen,v.last_seen,
                coalesce(v.unassociated,0) AS unassociated,coalesce(v.conflicting,0) AS conflicting
            FROM pins k JOIN attendance.devices d ON d.id=k.device_id AND d.organization_id=%s
            JOIN attendance.branches b ON (d.organization_id,d.branch_id)=(b.organization_id,b.id)
            LEFT JOIN events v ON (k.device_id,k.device_pin)=(v.device_id,v.device_pin)
            LEFT JOIN attendance.device_employee_mappings m ON (d.organization_id,d.id,k.device_pin)=(m.organization_id,m.device_id,m.device_pin)
            LEFT JOIN attendance.employees e ON (m.organization_id,m.employee_id)=(e.organization_id,e.id)
            WHERE NOT d.test_only ORDER BY d.label,k.device_pin""",(org,org,org))
            return cur.fetchall()
    return safe(load)

@router.get("/exceptions")
def exceptions(actor=Depends(gaz_subject)):
    return safe(query,actor,"""SELECT d.label AS device,r.device_pin,count(*) AS punches,max(r.occurred_at) AS latest
       FROM attendance.raw_events r JOIN attendance.devices d ON (r.organization_id,r.device_id)=(d.organization_id,d.id)
       LEFT JOIN attendance.processed_events p ON (p.organization_id,p.raw_event_id)=(r.organization_id,r.id)
       WHERE r.organization_id=%s AND r.source='device' AND p.employee_id IS NULL
       GROUP BY d.label,r.device_pin ORDER BY latest DESC LIMIT 500""")

@router.get("/reports/{fmt}")
def export(fmt:str,start:date,end:date,branch:UUID|None=None,department:UUID|None=None,employee:UUID|None=None,kind:str="punches",member_scope:bool=False,actor=Depends(gaz_subject)):
    if fmt not in ("csv","pdf") or kind not in ("punches","roster"):
        raise HTTPException(400,"Unsupported report")
    if member_scope:
        if employee is not None or kind!="punches": raise HTTPException(400,"Member scope supports attendance transactions only")
        rows=safe(member_scope_data,actor,start,end,branch,department)
    else:
        rows=safe(report_data if kind=="punches" else roster_data,actor,start,end,branch,department,employee)
    if kind=="punches":
        cols=[("occurred_at","Time (EAT)"),("aa_staff_id","Staff ID"),("full_name","Employee"),("branch","Station"),("device","Device"),("device_pin","Scanner PIN"),("interpretation","Punch"),("processing_status","Status")]
    else:
        cols=[("work_date","Date"),("aa_staff_id","Staff ID"),("full_name","Employee"),("branch","Station"),("department","Department"),("shift","Shift"),("starts_at","Start"),("ends_at","End")]
    def cell(row,key):
        value=row.get(key)
        if isinstance(value,datetime): return value.astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S")
        if key=="interpretation":return {"check_in":"Clock in","check_out":"Clock out","additional_scan":"Additional scan","duplicate_scan":"Duplicate scan","unresolved":"Needs review"}.get(value,value)
        if key=="processing_status" and value=="policy_derived":return "Checkout missing" if row.get("checkout_missing") else "Policy derived"
        if key in ("employee_number","branch"):
            from .monthly_report import display_staff,display_station
            return (display_staff if key=="employee_number" else display_station)(value) or ""
        return "" if value is None else str(value)
    filename=f"GAZ-{kind}-{start}-{end}.{fmt}"
    headers={"Content-Disposition":f'attachment; filename="{filename}"',"Cache-Control":"no-store"}
    if fmt=="csv":
        out=io.StringIO(); w=csv.writer(out)
        w.writerow(["Company","Period start","Period end"]+[label for _,label in cols])
        for row in rows: w.writerow(["GAZ",start,end]+[csv_cell(cell(row,key)) for key,_ in cols])
        return StreamingResponse(iter([out.getvalue()]),media_type="text/csv",headers=headers)
    if len(rows)>1500: raise HTTPException(413,"PDF is limited to 1,500 rows; use CSV or narrow filters")
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
    from reportlab.lib.styles import getSampleStyleSheet
    from xml.sax.saxutils import escape
    out=io.BytesIO(); styles=getSampleStyleSheet()
    doc=SimpleDocTemplate(out,pagesize=landscape(A4),rightMargin=32,leftMargin=32,topMargin=32,bottomMargin=32)
    logo=Path(__file__).parent/"workspace"/"gaz-logo.webp"
    story=[Image(str(logo),width=56,height=56),Paragraph("GAZ | "+("Attendance transactions" if kind=="punches" else "Shift roster"),styles["Title"]),
           Paragraph(f"Period: {start} to {end} (EAT) | Records: {len(rows)} | Generated: {datetime.now(TZ):%Y-%m-%d %H:%M} EAT",styles["Normal"]),
           Paragraph("Station / department / employee: "+escape("Filtered" if any((branch,department,employee)) else "All authorized records"),styles["Normal"]),Spacer(1,12)]
    style=styles["BodyText"];style.fontSize=8;style.leading=10
    vals=[[label for _,label in cols]]+[[Paragraph(escape(cell(row,key)),style) for key,_ in cols] for row in rows]
    table=Table(vals,repeatRows=1,colWidths=[(doc.width)/len(cols)]*len(cols))
    table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#292b83")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("FONTSIZE",(0,0),(-1,-1),8),("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#f2f4fa")]),("LINEBELOW",(0,0),(-1,0),2,colors.HexColor("#f18a22"))]))
    story.append(table)
    def footer(canvas,doc):
        canvas.setFont("Helvetica",8);canvas.setFillColor(colors.HexColor("#292b83"))
        canvas.drawString(32,18,"Confidential | Powered by AutoMinds Africa")
        canvas.drawRightString(doc.pagesize[0]-32,18,f"Page {doc.page}")
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return StreamingResponse(iter([out.getvalue()]),media_type="application/pdf",headers=headers)

def timesheet_data(actor,start,end,branch=None,department=None,employee=None,*,session_factory=None):
    # Query surrounding days so overnight shifts and adjoining assignments are visible.
    period(start,end)
    all_roster=roster_data(actor,start-timedelta(days=1),end+timedelta(days=1),branch,department,employee,session_factory=session_factory) if (end-start).days<=90 else roster_data(actor,start,end,branch,department,employee,session_factory=session_factory)
    windows=defaultdict(list)
    for sh in all_roster:
        a,b=shift_window(sh["work_date"],sh["starts_at"],sh["ends_at"],"Africa/Kampala")
        windows[sh["employee_id"]].append((sh,a,b))
    punches=raw_report_data(actor,start,end+timedelta(days=1),None,department,employee,session_factory=session_factory)
    groups=scan_groups(punches,all_roster,"Africa/Kampala")
    now=datetime.now(timezone.utc)
    out=[]
    for employee_id,shifts in windows.items():
        for sh,a,b in shifts:
            if not start<=sh["work_date"]<=end:continue
            scans=groups.get((employee_id,sh["work_date"],sh["id"]),[])
            first,last=first_last(r["occurred_at"] for r in scans if r["occurred_at"]<=now)
            events=([Event(first,"check_in")] if first else [])+([Event(last,"check_out")] if last else [])
            result=summarize(events,a,b,now,sh["grace_minutes"],coverage_verified=False)
            result["elapsed_seconds"]=int((last-first).total_seconds()) if last else None
            # Gross span does not establish net work or break deductions.
            result["worked_seconds"]=None
            result["checkout_missing"]=bool(first and not last)
            out.append({**sh,**result})
    return sorted(out,key=lambda r:(r["work_date"],r["full_name"]))

@router.get("/timesheets")
def timesheets(start:date,end:date,branch:UUID|None=None,department:UUID|None=None,employee:UUID|None=None,actor=Depends(gaz_subject)):
    if (end-start).days>90: raise HTTPException(400,"Timesheets support up to 91 days")
    def load():
        rows=timesheet_data(actor,start,end,branch,department,employee)
        punches=report_data(actor,start,end,branch,department,employee)
        groups=defaultdict(list)
        for r in punches:
            if r.get("employee_id") and r.get("policy_interpretation") not in (None,"unresolved") and r.get("assignment_id") is None:
                groups[(r["employee_id"],r["work_date"])].append(r)
        for (eid,day),rs in groups.items():
            first,last=rs[0]["policy_first_in"],rs[0]["policy_last_out"]
            if not first:continue
            rows.append({"employee_id":eid,"work_date":day,"full_name":rs[0]["full_name"],"employee_number":rs[0]["employee_number"],"hr_staff_id":rs[0].get("hr_staff_id"),"aa_staff_id":rs[0].get("aa_staff_id"),"shift":"Not rostered","first_in":first,"last_out":last,"elapsed_seconds":int((last-first).total_seconds()) if last else None,"worked_seconds":None,"late_seconds":None,"status":"observed" if last else "missing_checkout"})
        return sorted(rows,key=lambda r:(r["work_date"],r["full_name"]))
    return safe(load)
