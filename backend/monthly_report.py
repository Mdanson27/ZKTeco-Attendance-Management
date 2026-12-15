"""GAZ monthly management report: one shared dataset for PDF and CSV."""
import csv, io
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from contextlib import nullcontext
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from .gaz import TZ, timesheet_data, report_data
from .dashboard import csv_cell
from .attendance_processing import first_last

NAVY="#28266c"; ORANGE="#e88e21"; INK="#20243b"; MUTED="#596479"; PALE="#f0f2f7"; LINE="#dce1ea"
STATUS={"P":"Present on time","L":"Present late","A":"Confirmed absent","V":"Authorized exception","U":"Pending verification","O":"Not rostered","C":"Present; roster pending"}
COLORS={"P":"#146c52","L":"#99520a","A":"#a52a32","V":"#37549d","U":"#704c92","O":"#64748b","C":"#326b88"}

def cycle(issue):
    # Delivery day is 21; retain approved sample's 20th through 19th cycle.
    end=issue.replace(day=19)
    start=(end.replace(day=1)-timedelta(days=1)).replace(day=20)
    return start,end

def days(start,end):
    return [start+timedelta(days=i) for i in range((end-start).days+1)]

def clock(value):
    return value.astimezone(TZ).strftime("%H:%M") if value else ""

def classify(shifts,reviews):
    if not shifts:return "O","No roster assignment; rest or employment status not established"
    codes=[]; notes=[]
    for s in shifts:
        rev=reviews.get(str(s["id"]),{})
        absence=rev.get("absence")
        # A confirmed absence or excuse is only used if no arrival contradicts it.
        if s.get("first_in"):
            if absence in ("unexcused","excused"):codes.append("U");notes.append("Arrival conflicts with absence review")
            elif s["status"]=="complete":
                codes.append("L" if (s.get("late_seconds") or 0)>0 else "P")
                if (s.get("late_seconds") or 0)>0:notes.append("Late arrival observed; review status: "+rev.get("late","pending"))
            else:codes.append("U");notes.append("Incomplete or ambiguous punch sequence")
        elif absence=="unexcused" and s["status"]=="coverage_unverified":codes.append("A");notes.append("HR/HOD confirmed unexcused absence")
        elif absence=="excused" and s["status"]=="coverage_unverified":codes.append("V");notes.append("Approved attendance exception; not necessarily leave")
        else:codes.append("U");notes.append("Attendance coverage or punch status requires review")
    if "U" in codes or len(set(codes)&{"A","V"})>1 or (set(codes)&{"A","V"} and set(codes)&{"P","L"}):
        return "U","; ".join(dict.fromkeys(notes+["Mixed or unresolved shift outcomes"]))
    return ("L" if "L" in codes else codes[0]),"; ".join(dict.fromkeys(notes))

class ReportRows(list):
    def __init__(self):
        super().__init__()
        self.unlinked=Counter()

def collect(cur,org,start,end,branch=None,department=None,employee=None):
    cur.execute("""SELECT e.id,e.employee_number,e.full_name,e.active,b.name AS branch,d.name AS department,
       h.hr_staff_id
       FROM attendance.employees e JOIN attendance.branches b ON (e.organization_id,e.branch_id)=(b.organization_id,b.id)
       LEFT JOIN attendance.departments d ON (e.organization_id,e.department_id)=(d.organization_id,d.id)
       LEFT JOIN LATERAL (SELECT NULLIF(al.metadata->'hr_profile'->>'hr_staff_id','') AS hr_staff_id FROM attendance.audit_logs al WHERE al.organization_id=e.organization_id AND al.entity_id=e.id::text AND al.action='employee.roster_imported' ORDER BY al.id DESC LIMIT 1) h ON true
       WHERE e.organization_id=%s AND (%s::uuid IS NULL OR e.branch_id=%s) AND (%s::uuid IS NULL OR e.department_id=%s) AND (%s::uuid IS NULL OR e.id=%s) ORDER BY e.employee_number,e.id""",(org,branch,branch,department,department,employee,employee))
    staff=cur.fetchall()
    if len(staff)>2000:raise ValueError("Monthly report exceeds 2000 employees")
    cur.execute("""SELECT assignment_id,kind,status FROM attendance.compliance_incidents
       WHERE organization_id=%s AND work_date BETWEEN %s AND %s AND status IN ('excused','unexcused','pending')""",(org,start,end))
    reviews=defaultdict(dict)
    for r in cur.fetchall():reviews[str(r["assignment_id"])][r["kind"]]=r["status"]
    by=defaultdict(list)
    for day in days(start,end):
        for s in timesheet_data(None,day,day,session_factory=lambda:nullcontext((cur,org,{}))):
            by[(str(s["employee_id"]),day)].append(s)
    observed=Counter(); unlinked=Counter(); scans=defaultdict(list)
    for day in days(start,end+timedelta(days=1)):
        for r in report_data(None,day,day,branch,department,employee,session_factory=lambda:nullcontext((cur,org,{}))):
            if r.get("employee_id") and r.get("policy_interpretation") not in (None,"unresolved"):
                work_day=r.get("work_date",day)
                if not start<=work_day<=end:continue
                key=(str(r["employee_id"]),work_day)
                observed[key]+=1
                scans[key].append(r["occurred_at"])
            elif day<=end and not r.get("employee_id"):unlinked[display_station(r["branch"])]+=1
    rows=ReportRows();rows.unlinked=unlinked
    for e in staff:
        # Include active staff and inactive staff with a roster in this period.
        if employee is None and not e["active"] and not any((str(e["id"]),d) in by or (str(e["id"]),d) in observed for d in days(start,end)):continue
        for day in days(start,end):
            ss=by[(str(e["id"]),day)]
            code,note=classify(ss,reviews)
            first,last=first_last(scans[(str(e["id"]),day)])
            if not ss and first:
                code,note="C","Attendance observed; no roster for lateness or absence assessment"
                if last is None:note+="; checkout missing"

            def joined(key,fn=str):return " / ".join(fn(s[key]) for s in ss if s.get(key) is not None)
            worked=sum(s["worked_seconds"] for s in ss if s.get("worked_seconds") is not None)
            known=bool(ss) and all(s.get("worked_seconds") is not None for s in ss)
            late=sum(s.get("late_seconds") or 0 for s in ss)
            rows.append(dict(employee_id=str(e["id"]),staff_number=("AA-"+e["hr_staff_id"]) if e.get("hr_staff_id") else "HR ID pending",employee_name=display_name(e["full_name"]),
              station=display_station(e["branch"]),department=e["department"] or "Unassigned",date=day,scheduled=bool(ss),
              shift_start=joined("starts_at",lambda t:t.strftime("%H:%M")),shift_end=joined("ends_at",lambda t:t.strftime("%H:%M")),
              time_in=joined("first_in",clock) if ss else clock(first),time_out=joined("last_out",clock) if ss else clock(last),worked_minutes=worked//60 if known else None,
              late_minutes=late//60 if any(s.get("late_seconds") is not None for s in ss) else None,status_code=code,review_note=note,
              elapsed_minutes=(sum(s.get("elapsed_seconds") or 0 for s in ss)//60 if all(s.get("elapsed_seconds") is not None for s in ss) else None) if ss else int((last-first).total_seconds())//60 if last else None,
              scan_count=observed[(str(e["id"]),day)],first_scan=clock(min(scans[(str(e["id"]),day)])) if scans[(str(e["id"]),day)] else "",
              last_scan=clock(max(scans[(str(e["id"]),day)])) if scans[(str(e["id"]),day)] else ""))
    return rows

def display_staff(value):
    parts=(value or "").split("-")
    if len(parts)==3 and parts[0]=="PILOT" and parts[1] in ("HO","SS","SR","AS") and parts[2].isdigit():
        return ("SR" if parts[1]=="SS" else parts[1])+"-"+parts[2].zfill(2)
    return value

def display_name(value):
    return "Name not registered" if not value or value.strip().isdigit() else value

def display_station(value):
    return {"Silver Springs":"Staff Room","GAZ Bugolobi-Service Bay":"Auto Shop"}.get(value,value)

def totals(rows):
    c=Counter(r["status_code"] for r in rows); p=c["P"]+c["L"]; a=c["A"]; n=p+a
    return dict(employees=len({r["employee_id"] for r in rows}),scheduled=p+a+c["V"]+c["U"],present=p,on_time=c["P"],late=c["L"],absent=a,leave=c["V"],pending=c["U"],rest=c["O"]+c["C"],observed_unrostered=c["C"],
      days_with_scans=sum(bool(r.get("time_in")) for r in rows),elapsed_minutes=sum(r.get("elapsed_minutes") or 0 for r in rows),missing_checkout=sum(bool(r.get("time_in") and not r.get("time_out")) for r in rows),rate=f"{100*p/n:.1f}%" if n else "N/A",worked_minutes=sum(r["worked_minutes"] or 0 for r in rows),late_minutes=sum(r["late_minutes"] or 0 for r in rows))

def grouped(rows,key):
    g=defaultdict(list)
    for r in rows:g[r[key]].append(r)
    return g

def hours(n):return f"{n//60:,}h {n%60:02d}m"
def csv_bytes(rows,start,end):
    fields=["record_type","staff_number","employee_name","station","department","period_start","period_end","date","scheduled","shift_start","shift_end","time_in","time_out","worked_minutes","elapsed_minutes","late_minutes","status","status_code","review_note","scan_count","first_scan","last_scan","monthly_scheduled","monthly_present","monthly_on_time","monthly_late","monthly_absent","monthly_authorized_exception","monthly_pending","monthly_not_rostered","monthly_verified_rate","monthly_worked_minutes","monthly_late_minutes","monthly_elapsed_minutes","monthly_days_with_scans","monthly_missing_checkout"]
    out=io.StringIO(newline="");writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader()
    for _,rs in grouped(rows,"employee_id").items():
        t=totals(rs);first=rs[0];base={k:first[k] for k in ("staff_number","employee_name","station","department")};base.update(period_start=start,period_end=end)
        def put(row):writer.writerow({k:csv_cell(str(v)) if isinstance(v,str) else v for k,v in row.items()})
        put(dict(base,record_type="EMPLOYEE_SUMMARY",monthly_scheduled=t["scheduled"],monthly_present=t["present"],monthly_on_time=t["on_time"],monthly_late=t["late"],monthly_absent=t["absent"],monthly_authorized_exception=t["leave"],monthly_pending=t["pending"],monthly_not_rostered=t["rest"],monthly_verified_rate=t["rate"],monthly_worked_minutes=t["worked_minutes"],monthly_late_minutes=t["late_minutes"],monthly_elapsed_minutes=t["elapsed_minutes"],monthly_days_with_scans=t["days_with_scans"],monthly_missing_checkout=t["missing_checkout"]))
        for r in rs:
            put(dict(base,record_type="DAILY_DETAIL",date=r["date"],scheduled="Yes" if r["scheduled"] else "No",shift_start=r["shift_start"],shift_end=r["shift_end"],time_in=r["time_in"],time_out=r["time_out"],worked_minutes=r["worked_minutes"],elapsed_minutes=r.get("elapsed_minutes"),late_minutes=r["late_minutes"],status=STATUS[r["status_code"]],status_code=r["status_code"],review_note=r["review_note"],scan_count=r.get("scan_count"),first_scan=r.get("first_scan"),last_scan=r.get("last_scan")))
    return out.getvalue().encode("utf-8-sig")

def pdf_bytes(rows,start,end,issue,*,compact=True,scope="All stations and departments"):
    buf=io.BytesIO(); W,H=landscape(A4); m=32; usable=W-2*m
    c=canvas.Canvas(buf,pagesize=(W,H)); c.setTitle("GAZ Monthly Attendance Management Report")
    groups=grouped(rows,"employee_id"); dates=days(start,end); t=totals(rows)
    # Four management sections by default; optional individual register for separate exports.
    chunks=lambda seq,n:[seq[i:i+n] for i in range(0,len(seq),n)] or [[]]
    employees=list(groups.values()); summary_pages=chunks(employees,17); matrix_pages=chunks(employees,16)
    station=list(grouped(rows,"station").items()); dept=list(grouped(rows,"department").items())
    org_pages=chunks([("Station",k,v) for k,v in station]+[("Department",k,v) for k,v in dept],17)
    detail_pages=[] if compact else chunks(employees,2)
    total_pages=1+len(summary_pages)+len(org_pages)+len(matrix_pages)+len(detail_pages); page=0
    def color(x):return HexColor(x)
    def text(x,y,s,size=9,bold=False,fill=INK,maxw=None):
        s=str(s);font="Helvetica-Bold" if bold else "Helvetica";c.setFont(font,size);c.setFillColor(color(fill))
        if maxw:
            while len(s)>1 and c.stringWidth(s,font,size)>maxw:s=s[:-1] if len(s)<4 else s[:-4]+"..."
        c.drawString(x,y,s)
    def rect(x,y,w,h,fill,stroke=None):
        c.setFillColor(color(fill));c.setStrokeColor(color(stroke or fill));c.rect(x,y,w,h,fill=1,stroke=bool(stroke))
    def rule(y):c.setStrokeColor(color(LINE));c.line(m,y,W-m,y)
    def begin(section,title,sub):
        nonlocal page
        page+=1;rect(0,H-7,W,7,ORANGE)
        logo=Path(__file__).parent/"workspace"/"gaz-logo.webp"
        if logo.exists():c.drawImage(ImageReader(str(logo)),m,H-63,53,49,preserveAspectRatio=True,mask="auto")
        text(m+60,H-34,"GAZ  |  WORKFORCE OS",17,True,NAVY)
        text(m+60,H-49,"WORKFORCE INTELLIGENCE / MONTHLY REPORTING",8,True,MUTED)
        text(W-224,H-34,"CONFIDENTIAL MANAGEMENT REPORT",8,True,NAVY)
        text(W-224,H-49,f"GAZ-MAR-{end:%Y-%m} | Report {issue:%d %b %Y}",8,False,MUTED)
        rule(H-75);text(m,H-98,section,9,True,ORANGE);text(m,H-124,title,23,True,NAVY)
        text(m,H-141,sub,8.4,False,MUTED,maxw=usable)
        rule(38);text(m,23,"CONFIDENTIAL | Powered by AutoMinds Africa Limited | EAT",8,False,MUTED)
        text(W-80,23,f"{page:02d} / {total_pages:02d}",8,True,NAVY)
    def finish():c.showPage()
    def table(x,y,width,headers,records,weights,rowh=18,fs=8):
        widths=[width*w/sum(weights) for w in weights];rect(x,y-rowh,width,rowh,NAVY)
        xx=x
        for label,w in zip(headers,widths):text(xx+4,y-rowh+6,label,fs,True,"#ffffff",w-8);xx+=w
        y-=rowh
        for i,row in enumerate(records):
            rect(x,y-rowh,width,rowh,"#f4f6fa" if i%2 else "#ffffff")
            xx=x
            for val,w in zip(row,widths):text(xx+4,y-rowh+5,val if val is not None else "-",fs,False,INK,w-8);xx+=w
            y-=rowh
        return y
    begin("01 / EXECUTIVE OVERVIEW","Monthly attendance report",f"{start:%d %b %Y} - {end:%d %b %Y} | {scope} | EAT")
    metrics=[("Employees",t["employees"]),("Scheduled employee-days",t["scheduled"]),("Days with clock-in",t["days_with_scans"]),("Days absent (confirmed)",t["absent"]),("Late arrivals (subset of present)",t["late"]),("Authorized exception days",t["leave"]),("Pending verification days",t["pending"]),("Verified attendance rate",t["rate"])]
    gap=10; bw=(usable-3*gap)/4
    for i,(label,value) in enumerate(metrics):
        x=m+(i%4)*(bw+gap);y=H-218-(i//4)*69;rect(x,y,bw,60,PALE,LINE);text(x+10,y+40,label,9,False,MUTED,bw-20);text(x+10,y+13,value,23,True,NAVY)
    y=H-328;text(m,y,"Scheduled-day breakdown",13,True,NAVY);y-=30;x=m
    for k,v in [("P",t["on_time"]),("L",t["late"]),("A",t["absent"]),("V",t["leave"]),("U",t["pending"])]:
        w=usable*v/max(1,t["scheduled"]);rect(x,y,w,16,COLORS[k]);x+=w
    for i,(k,v) in enumerate([("P",t["on_time"]),("L",t["late"]),("A",t["absent"]),("V",t["leave"]),("U",t["pending"])]):
        x=m+i*usable/5;rect(x,y-22,8,8,COLORS[k]);text(x+12,y-21,f"{STATUS[k]}: {v}",8,False,MUTED,usable/5-14)
    y-=52;rule(y);text(m,y-18,"Management attention",12,True,NAVY);text(m,y-36,f"{t['absent']} confirmed absence days; {t['pending']} pending. Recorded lateness: {hours(t['late_minutes'])}.",10)
    text(m,y-52,f"Elapsed: {hours(t['elapsed_minutes'])}; missing checkout: {t['missing_checkout']}; present without roster: {t['observed_unrostered']}.",10)
    text(m,y-69,"Verified rate = present / (present + confirmed absence); authorized exceptions and pending excluded.",8,False,MUTED)
    text(m,y-82,"No roster does not establish rest or absence. Hours are recorded, not payroll approval. Current station/department labels.",8,False,MUTED)
    unlinked=getattr(rows,"unlinked",{})
    text(m,y-99,"Unlinked scanner transactions excluded from employee totals: "+(str(sum(unlinked.values())) if not unlinked else "; ".join(f"{k}: {v}" for k,v in sorted(unlinked.items()))),8,True,MUTED,usable)
    finish()
    for batch in summary_pages:
        begin("02 / EMPLOYEE SUMMARY","Employee attendance performance","Late is a subset of present; authorized exceptions are not necessarily leave; not rostered is not confirmed rest.")
        records=[]
        for rs in batch:
            f=rs[0];a=totals(rs);records.append([f["staff_number"],f["employee_name"],f["station"],f["department"],a["scheduled"],a["days_with_scans"],a["on_time"],a["late"],a["absent"],a["leave"],a["pending"],a["rest"],a["rate"],hours(a["elapsed_minutes"]) if any(r.get("elapsed_minutes") is not None for r in rs) else "N/A"])
        records.append(["TOTAL (all)",str(t["employees"])+" employees","All","All",t["scheduled"],t["days_with_scans"],t["on_time"],t["late"],t["absent"],t["leave"],t["pending"],t["rest"],t["rate"],hours(t["elapsed_minutes"]) if any(r.get("elapsed_minutes") is not None for r in rows) else "N/A"])
        table(m,H-157,usable,["Staff","Employee","Station","Dept.","Sched.","Clock-in days","On time","Late","Absent","Auth.","Pending","No roster","Rate","Elapsed h"],records,[7,17,10,12,6,6,6,5,6,5,6,7,7,10],18,7.4);finish()
    for batch in org_pages:
        begin("03 / ORGANIZATIONAL SUMMARY","Station & department analysis","Current organizational labels; each employee appears once in each grouping.")
        records=[]
        for typ,k,rs in batch:
            a=totals(rs);records.append([typ,k,a["employees"],a["scheduled"],a["days_with_scans"],a["late"],a["absent"],a["leave"],a["pending"],a["rest"],a["rate"],hours(a["elapsed_minutes"]) if any(r.get("elapsed_minutes") is not None for r in rs) else "N/A"])
        table(m,H-157,usable,["Group","Scope","Staff","Sched.","Clock-in days","Late","Absent","Auth.","Pending","No roster","Rate","Elapsed h"],records,[10,20,6,7,7,6,7,6,7,8,7,10],19,8);finish()
    for batch in matrix_pages:
        begin("04 / CALENDAR REGISTER","Date-by-date attendance matrix","P On time | L Late | A Confirmed absent | V Authorized exception | U Pending | O Not rostered | C Present; roster pending")
        x=m; y=H-176; labelw=150; cellw=(usable-labelw)/len(dates);rect(x,y-18,usable,18,NAVY);text(x+4,y-12,"EMPLOYEE",8,True,"#ffffff")
        for i,d in enumerate(dates):
            text(x+labelw+i*cellw+2,y-12,d.strftime("%d"),7,True,"#ffffff")
            if i==0 or d.day==1:text(x+labelw+i*cellw,y+5,d.strftime("%b %Y"),7,True,MUTED)
        y-=18
        for rs in batch:
            f=rs[0];text(x+4,y-12,f["staff_number"]+" | "+f["employee_name"],8,False,INK,labelw-8)
            for i,r in enumerate(rs):
                code=r["status_code"];rect(x+labelw+i*cellw,y-17,cellw-1,16,COLORS[code]);text(x+labelw+i*cellw+cellw/2-2,y-12,code,8,True,"#ffffff")
            y-=18
        text(m,53,f"Calendar covers {start:%d %b} through {end:%d %b %Y}; C = present; roster pending; O = not rostered, not confirmed rest.",8,False,MUTED);finish()
    for batch in detail_pages:
        begin("05 / INDIVIDUAL REGISTERS","Daily attendance registers","Shift times and recorded punches are EAT; blank time/work values mean unavailable, not zero.")
        for j,rs in enumerate(batch):
            f=rs[0];a=totals(rs);x=m+j*(usable/2+6);width=usable/2-6;y=H-160
            text(x,y,f["staff_number"]+" | "+f["employee_name"],10,True,NAVY,width)
            text(x,y-12,f'{f["station"]} | {f["department"]} | Present {a["present"]} | Absent {a["absent"]} | Late {a["late"]}',7.3,False,MUTED,width)
            records=[[r["date"].strftime("%d %b"),r["shift_start"],r["shift_end"],r["time_in"],r["time_out"],r["worked_minutes"],r["late_minutes"],r["status_code"]] for r in rs]
            table(x,y-20,width,["Date","Start","End","In","Out","Work m","Late m","Status"],records,[11,13,13,13,13,12,11,10],10.7,6.8)
        finish()
    c.save();return buf.getvalue()


def employee_pdf_bytes(rows,start,end,issue):
    """Individual register based on approved first/last distinct scan policy."""
    buf=io.BytesIO()
    W,H=landscape(A4)
    c=canvas.Canvas(buf,pagesize=(W,H))
    c.setTitle("GAZ Employee Daily Attendance Register")
    m=30
    def text(x,y,value,size=8,bold=False,color=INK):
        c.setFont("Helvetica-Bold" if bold else "Helvetica",size)
        c.setFillColor(HexColor(color))
        c.drawString(x,y,str(value))
    def rect(x,y,w,h,color):
        c.setFillColor(HexColor(color));c.rect(x,y,w,h,fill=1,stroke=0)
    groups=list(grouped(rows,"employee_id").values()) or [[]]
    page=0
    total=sum(max(1,(len(rs)+30)//31) for rs in groups)
    for rs in groups:
        batches=[rs[i:i+31] for i in range(0,len(rs),31)] or [[]]
        for batch in batches:
            page+=1
            rect(0,H-7,W,7,ORANGE)
            logo=Path(__file__).parent/"workspace"/"gaz-logo.webp"
            if logo.exists():c.drawImage(ImageReader(str(logo)),m,H-59,46,42,preserveAspectRatio=True,mask="auto")
            text(m+55,H-30,"GAZ  |  WORKFORCE OS",17,True,NAVY)
            text(m+55,H-44,"WORKFORCE INTELLIGENCE / EMPLOYEE ATTENDANCE",8,True,MUTED)
            text(W-206,H-30,"CONFIDENTIAL EMPLOYEE REPORT",8,True,NAVY)
            text(m,H-82,"Employee daily attendance register",20,True,NAVY)
            text(m,H-98,f"{start:%d %b %Y} - {end:%d %b %Y} | EAT | Generated {issue:%d %b %Y}",8,False,MUTED)
            if rs:
                f=rs[0];a=totals(rs)
                text(m,H-117,f'{f["staff_number"]} | {f["employee_name"]}',12,True,NAVY)
                text(m,H-130,f'{f["station"]} / {f["department"]} | Clock-in days {a["days_with_scans"]} | Late {a["late"]} | Confirmed absent {a["absent"]} | Pending {a["pending"]} | Missing checkout {a["missing_checkout"]}',8,False,MUTED)
            else:text(m,H-117,"No employee records match the selection.",11,True,NAVY)
            headers=["Date","Day","Clock in","Clock out","Elapsed min","Late min","First scan","Last scan","Scans","Status"]
            widths=[68,45,65,65,57,57,67,67,47,(W-2*m)-538]
            y=H-143;rh=11.5
            rect(m,y-rh,W-2*m,rh,NAVY);x=m
            for h,w in zip(headers,widths):text(x+4,y-rh+3,h,7.2,True,"#ffffff");x+=w
            y-=rh
            for i,r in enumerate(batch):
                rect(m,y-rh,W-2*m,rh,PALE if i%2 else "#ffffff")
                vals=[r["date"].strftime("%d %b %Y"),r["date"].strftime("%a"),r["time_in"] or "-",r["time_out"] or "-",r.get("elapsed_minutes"),r["late_minutes"],r.get("first_scan") or "-",r.get("last_scan") or "-",r.get("scan_count"),("Missing checkout" if r.get("time_in") and not r.get("time_out") else STATUS[r["status_code"]])]
                x=m
                for j,(v,w) in enumerate(zip(vals,widths)):
                    if j==9:rect(x,y-rh,w,rh,COLORS[r["status_code"]])
                    text(x+4,y-rh+3,"-" if v is None else v,7.2,j==9,"#ffffff" if j==9 else INK)
                    x+=w
                y-=rh
            text(m,75,f"Total elapsed attendance: {hours(totals(rs)['elapsed_minutes'])}" if rs else "No elapsed attendance available.",9,True,NAVY)
            text(m,61,"First distinct scan = clock in; last distinct scan = clock out. Single scan has no checkout.",8,False,MUTED)
            text(m,48,"Elapsed time includes breaks; net work requires break rules. No scans alone do not prove absence.",8,False,MUTED)
            text(m,23,"CONFIDENTIAL | Powered by AutoMinds Africa Limited",8,False,MUTED)
            text(W-78,23,f"{page:02d} / {total:02d}",8,True,NAVY)
            c.showPage()
    c.save()
    return buf.getvalue()
