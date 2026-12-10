"""GAZ monthly report scheduling and approved management recipients.

Uses existing tenant-scoped append-only audit storage for configuration and
durable dispatch claims. No disciplinary email flags are changed.
"""
import os, smtplib, ssl, hashlib
from datetime import date, datetime, timedelta, timezone
from uuid import UUID
from contextlib import contextmanager
from email.message import EmailMessage
from html import escape
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from .gaz import TZ, safe
from .gaz_auth import GAZ_ORG, gaz_subject
from .compliance import hr, email_address
from .monthly_report import cycle, collect, totals, pdf_bytes, csv_bytes, employee_pdf_bytes

router=APIRouter(prefix="/api/gaz/monthly-report")
SYSTEM="system:monthly-report"
SEND_DAY=21
SEND_HOUR=8
SETTINGS="monthly_report.settings"
PREFIX="monthly_report.dispatch."

class Settings(BaseModel):
    recipients:list[str]=Field(max_length=10)
    enabled:bool=False
    verified:bool=False

def delivery_enabled():
    return os.getenv("GAZ_REPORT_EMAIL_ENABLED","false")=="true"

def ready_smtp():
    return all(os.getenv(k) for k in ("GAZ_SMTP_HOST","GAZ_SMTP_FROM","GAZ_SMTP_USER","GAZ_SMTP_PASSWORD"))

def due(now):
    local=now.astimezone(TZ)
    return local.day==SEND_DAY and local.hour>=SEND_HOUR

def latest_cycle(now):
    local=now.astimezone(TZ).date()
    issue=local.replace(day=SEND_DAY)
    if local.day<20:
        issue=(local.replace(day=1)-timedelta(days=1)).replace(day=SEND_DAY)
    return issue

def lock(cur,org):
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",("monthly-report:"+org,))

def audit(cur,org,actor,action,ref,metadata):
    cur.execute("""INSERT INTO attendance.audit_logs
      (organization_id,actor_subject,action,entity_type,entity_id,metadata)
      VALUES (%s,%s,%s,'monthly_report',%s,%s)""",(org,actor,action,ref,Jsonb(metadata)))

def settings(cur,org):
    cur.execute("SELECT metadata FROM attendance.audit_logs WHERE organization_id=%s AND action=%s ORDER BY id DESC LIMIT 1",(org,SETTINGS))
    row=cur.fetchone()
    return row["metadata"] if row else {"recipients":[],"enabled":False}

def validated_settings(body):
    recipients=list(dict.fromkeys(email_address(e) for e in body.recipients))
    if recipients and not body.verified:raise HTTPException(400,"Confirm recipients are authorized to receive confidential employee records.")
    if body.enabled and not recipients:raise HTTPException(400,"Add at least one authorized recipient.")
    return {"recipients":recipients,"enabled":body.enabled}

@router.get("/settings")
def get_settings(actor=Depends(gaz_subject)):
    def run():
        with hr(actor) as (cur,org):
            cfg=settings(cur,org)
            cur.execute("""SELECT DISTINCT ON (entity_id) entity_id,action,occurred_at,metadata
              FROM attendance.audit_logs WHERE organization_id=%s AND action LIKE %s
              ORDER BY entity_id, id DESC""",(org,PREFIX+"%"))
            history=sorted(cur.fetchall(),key=lambda x:x["occurred_at"],reverse=True)[:100]
            return {"settings":cfg,"email_enabled":delivery_enabled(),"smtp_configured":ready_smtp(),
                    "day":SEND_DAY,"hour_eat":SEND_HOUR,"history":[{"status":r["action"].split(".")[-1],"date":r["occurred_at"],**r["metadata"]} for r in history]}
    return safe(run)

@router.post("/settings")
def save_settings(body:Settings,actor=Depends(gaz_subject)):
    def run():
        cfg=validated_settings(body)
        with hr(actor) as (cur,org):
            lock(cur,org);audit(cur,org,actor,SETTINGS,"configuration",cfg)
        return {"saved":True}
    return safe(run)

def snapshot(cur,org,issue):
    start,end=cycle(issue)
    rows=collect(cur,org,start,end)
    return rows,start,end

@router.get("/preview/{fmt}")
def preview(fmt:str,start:date|None=None,end:date|None=None,branch:UUID|None=None,department:UUID|None=None,employee:UUID|None=None,actor=Depends(gaz_subject)):
    if fmt not in ("pdf","csv"):raise HTTPException(404,"Unknown report format")
    if (start is None)!=(end is None) or (start is not None and (end<start or (end-start).days>30)):
        raise HTTPException(400,"Choose a reporting period of 1 to 31 days")
    def run():
        issue=latest_cycle(datetime.now(timezone.utc))
        with hr(actor) as (cur,org):
            pass
        with session(snapshot_mode=True) as (cur,org):
            a,b=(start,end) if start is not None else cycle(issue)
            rows=collect(cur,org,a,b,branch,department,employee)
        scope="Selected employee / station / department filters" if any((branch,department,employee)) else "All stations and departments"
        content=(employee_pdf_bytes(rows,a,b,datetime.now(TZ).date()) if employee else pdf_bytes(rows,a,b,datetime.now(TZ).date(),scope=scope)) if fmt=="pdf" else csv_bytes(rows,a,b)
        return Response(content,media_type="application/pdf" if fmt=="pdf" else "text/csv; charset=utf-8",headers={"Content-Disposition":f'attachment; filename="GAZ-attendance-{a}-{b}.{fmt}"',"Cache-Control":"no-store"})
    return safe(run)

@contextmanager
def session(snapshot_mode=False):
    with psycopg.connect(os.environ["DATABASE_URL"],row_factory=dict_row,connect_timeout=10) as conn:
        with conn.cursor() as cur:
            if snapshot_mode:cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cur.execute("SELECT set_config('app.organization_id',%s,true)",(GAZ_ORG,))
            cur.execute("SET LOCAL statement_timeout = '45s'")
            yield cur,GAZ_ORG

def reference(issue,recipient):
    return issue.strftime("%Y-%m")+":"+hashlib.sha256(recipient.encode()).hexdigest()[:32]

def claimed(cur,org,ref):
    cur.execute("SELECT 1 FROM attendance.audit_logs WHERE organization_id=%s AND action LIKE %s AND entity_id=%s LIMIT 1",(org,PREFIX+"%",ref))
    return bool(cur.fetchone())

def message(recipient,issue,start,end,summary,pdf,csv, sender):
    subject=f"GAZ | Monthly attendance management report - {end:%B %Y}"
    period=f"{start:%d %b %Y} - {end:%d %b %Y}"
    metrics=[("Employees",summary["employees"]),("Scheduled employee-days",summary["scheduled"]),("Days present",summary["present"]),("Confirmed absence days",summary["absent"]),("Late arrivals (within present)",summary["late"]),("Authorized exceptions",summary["leave"]),("Pending verification",summary["pending"]),("Verified attendance rate",summary["rate"])]
    msg=EmailMessage();msg["From"]=f"GAZ Workforce OS <{sender}>";msg["To"]=recipient;msg["Subject"]=subject
    msg["Message-ID"]=f"<gaz-monthly-{reference(issue,recipient).replace(':','-')}@{sender.split('@')[1]}>"
    msg.set_content("Dear Management Team,\n\nAttached is the confidential monthly GAZ attendance report for "+period+".\n\n"+"\n".join(f"{k}: {v}" for k,v in metrics)+"\n\nAttachments: branded PDF and one consolidated CSV (EMPLOYEE_SUMMARY and DAILY_DETAIL records). Pending records are not confirmed absence; not rostered is not confirmed rest.\n\nGAZ Workforce Intelligence | Powered by AutoMinds Africa Limited")
    tiles="".join('<tr>'+''.join(f'<td width="50%" style="background:#f2f4f8;padding:14px;font-size:12px;color:#596479">{escape(k)}<br><strong style="font-size:25px;color:#28266c">{escape(str(v))}</strong></td>' for k,v in metrics[i:i+2])+'</tr>' for i in range(0,len(metrics),2))
    html=f"""<html><body style="margin:0;background:#f0f2f7;font-family:Arial,Helvetica,sans-serif;color:#20243b"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:24px 10px"><table role="presentation" width="620" style="width:100%;max-width:620px;background:white;border:1px solid #dce1ea" cellspacing="0" cellpadding="0"><tr><td style="border-top:5px solid #e88e21;padding:20px 28px"><table width="100%"><tr><td width="80"><img src="https://gaz-workforce-os.pages.dev/workspace/gaz-logo.webp" width="64" alt="GAZ"></td><td style="color:#28266c;font-size:20px;font-weight:bold">GAZ | WORKFORCE OS<div style="font-size:10px;letter-spacing:2px;color:#596479">MONTHLY MANAGEMENT REPORTING</div></td></tr></table></td></tr><tr><td style="background:#28266c;color:white;padding:30px 28px"><div style="color:#ffba67;font-size:11px;letter-spacing:2px">GAZ-MAR-{end:%Y-%m}</div><div style="font-size:29px;font-weight:bold;margin-top:10px">Monthly attendance report</div><p style="color:#e2e3f4;font-size:14px">{period}<br>Scheduled issue date: {issue:%d %b %Y} | EAT</p></td></tr><tr><td style="padding:28px"><p><b>Dear Management Team,</b></p><p style="line-height:1.7;font-size:14px">Please find attached the consolidated monthly workforce attendance report covering all stations and departments. It includes employee totals, recorded arrival and departure times, daily outcomes and compliance exceptions.</p><table width="100%" cellspacing="5">{tiles}</table><h3 style="color:#28266c">Management attention</h3><p style="background:#f5f6fa;border-left:4px solid #e88e21;padding:12px;font-size:14px;line-height:1.65">{summary["absent"]} confirmed absence days; {summary["pending"]} pending verification. Pending records are not confirmed absences.</p><h3 style="color:#28266c">Attached files</h3><p><b>PDF</b> - Management report with attendance matrix and individual registers.</p><p><b>CSV</b> - One consolidated file with employee summary and daily detail record types.</p><p style="font-size:12px;color:#596479">Late is included in present. Authorized exceptions and pending records are excluded from the verified attendance rate. No roster does not establish a rest day.</p><p><a href="https://gaz-workforce-os.pages.dev/workspace/" style="background:#28266c;color:white;text-decoration:none;padding:14px 20px;font-weight:bold;display:inline-block">Open GAZ Workforce OS</a></p><p>Regards,<br><b>GAZ Workforce Intelligence</b></p></td></tr><tr><td style="background:#f2f4f8;padding:20px 28px;color:#596479;font-size:11px">Confidential management report. Authorized recipients only.<br>Powered by <b>AutoMinds Africa Limited</b></td></tr></table></td></tr></table></body></html>"""
    msg.add_alternative(html,subtype="html")
    msg.add_attachment(pdf,maintype="application",subtype="pdf",filename=f"GAZ-monthly-attendance-{end:%Y-%m}.pdf")
    msg.add_attachment(csv,maintype="text",subtype="csv",filename=f"GAZ-monthly-attendance-{end:%Y-%m}.csv")
    return msg

def send_monthly(now=None):
    now=now or datetime.now(timezone.utc)
    if not delivery_enabled() or not ready_smtp() or not due(now):return "not_due"
    issue=now.astimezone(TZ).date()
    sender=email_address(os.environ["GAZ_SMTP_FROM"])
    # Generate once from one consistent transaction; no claim until artifacts exist.
    with session(snapshot_mode=True) as (cur,org):
        cfg=settings(cur,org)
        if not cfg["enabled"]:return "paused"
        recipients=[r for r in cfg["recipients"] if not claimed(cur,org,reference(issue,r))]
        if not recipients:return "nothing_due"
        rows,start,end=snapshot(cur,org,issue)
    if not rows:return "no_employee_records"
    summary=totals(rows)
    pdf=pdf_bytes(rows,start,end,issue);csv=csv_bytes(rows,start,end)
    if len(pdf)+len(csv)>15_000_000:raise ValueError("Report exceeds safe email attachment size")
    # Separate message per recipient. Claim before SMTP; a crash/uncertain response never retries.
    for recipient in recipients:
        ref=reference(issue,recipient);meta={"recipient":recipient,"period_start":str(start),"period_end":str(end),"issue":str(issue)}
        msg=message(recipient,issue,start,end,summary,pdf,csv,sender)
        with session() as (cur,org):
            lock(cur,org);cfg=settings(cur,org)
            if not delivery_enabled() or not cfg["enabled"] or recipient not in cfg["recipients"] or claimed(cur,org,ref):continue
            audit(cur,org,SYSTEM,PREFIX+"sending",ref,meta)
        result="uncertain"
        try:
            with smtplib.SMTP(os.environ["GAZ_SMTP_HOST"],int(os.getenv("GAZ_SMTP_PORT","587")),timeout=20) as smtp:
                smtp.starttls(context=ssl.create_default_context());smtp.login(os.environ["GAZ_SMTP_USER"],os.environ["GAZ_SMTP_PASSWORD"])
                if not smtp.send_message(msg):result="accepted"
        except (OSError,smtplib.SMTPException,ValueError):pass
        with session() as (cur,org):
            audit(cur,org,SYSTEM,PREFIX+result,ref,meta)
    return "processed"
