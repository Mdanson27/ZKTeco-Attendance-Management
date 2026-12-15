"""HR-only onboarding. Preview and atomic creation; never overwrite existing staff."""
import csv
import io
import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from .gaz import safe, normalize_hr_staff_id
from .gaz_auth import gaz_subject
from .compliance import hr, lock, email_address
from .employee_management import clean, _insert, audit

router=APIRouter(prefix="/api/gaz/onboarding")
HEADERS=("hr_staff_id","full_name","station_code","department","designation","hr_shift","work_email","scanner_serial","scanner_pin","scanner_evidence")
LIMIT=500

class Batch(BaseModel):
    csv_text:str=Field(min_length=1,max_length=400000)
    verified_emails:bool=False
    verified_scanners:bool=False

def parse_csv(text):
    try:
        reader=csv.DictReader(io.StringIO(text.lstrip("\ufeff"),newline=""),strict=True)
        if tuple(reader.fieldnames or ())!=HEADERS:
            raise HTTPException(400,"CSV headers must exactly match the downloaded template.")
        rows=[]
        for row in reader:
            if len(rows)>=LIMIT:raise HTTPException(400,"Maximum 500 employee rows per file.")
            if None in row or any(v is None for v in row.values()):
                raise HTTPException(400,"Malformed CSV row "+str(reader.line_num))
            rows.append((reader.line_num,{k:v.strip() for k,v in row.items()}))
        if not rows:raise HTTPException(400,"The CSV contains no employees.")
        return rows
    except csv.Error:
        raise HTTPException(400,"Invalid CSV format.")

def references(cur,org):
    queries={
      "stations":"SELECT id,code,name FROM attendance.branches WHERE organization_id=%s AND active",
      "departments":"SELECT id,name FROM attendance.departments WHERE organization_id=%s",
      "scanners":"SELECT id,serial_number,label,branch_id FROM attendance.devices WHERE organization_id=%s AND enabled AND NOT test_only",
      "employees":"SELECT employee_number FROM attendance.employees WHERE organization_id=%s",
      "hr_ids":"""SELECT DISTINCT ON (entity_id) metadata->'hr_profile'->>'hr_staff_id' AS hr_staff_id
        FROM attendance.audit_logs WHERE organization_id=%s AND action='employee.roster_imported' ORDER BY entity_id,id DESC""",
      "pins":"SELECT device_id,device_pin FROM attendance.device_employee_mappings WHERE organization_id=%s",
      "emails":"SELECT email FROM attendance.compliance_contacts WHERE organization_id=%s"}
    refs={}
    for k,sql in queries.items():
        cur.execute(sql,(org,));refs[k]=cur.fetchall()
    return refs

def validate(rows,refs,verified,verified_scanners=False):
    stations={x["code"]:x for x in refs["stations"]}
    departments={x["name"]:x for x in refs["departments"]}
    scanners={x["serial_number"]:x for x in refs["scanners"]}
    staff={x["employee_number"].casefold() for x in refs["employees"]}
    hr_ids={x["hr_staff_id"] for x in refs["hr_ids"] if x.get("hr_staff_id")}
    pins={(str(x["device_id"]),x["device_pin"]) for x in refs["pins"]}
    emails={x["email"].lower() for x in refs["emails"]}
    result=[]
    for line,row in rows:
        errors=[]
        for key,limit in (("full_name",200),("designation",120),("hr_shift",120)):
            try:clean(row[key],limit)
            except ValueError:errors.append("Invalid or missing "+key)
        hr_id=None
        try:hr_id=normalize_hr_staff_id(row["hr_staff_id"])
        except HTTPException:errors.append("Invalid official HR Staff ID")
        aa_id="AA-"+hr_id if hr_id else None
        if aa_id:
            if len(aa_id)>64:errors.append("AutoMinds Staff ID too long")
            if hr_id in hr_ids or aa_id.casefold() in staff:errors.append("Official HR Staff ID already exists or is duplicated in file")
            hr_ids.add(hr_id)
            staff.add(aa_id.casefold())
        station=stations.get(row["station_code"])
        if not station:errors.append("Unknown or inactive station code")
        dept=departments.get(row["department"]) if row["department"] else None
        if not dept:errors.append("Unknown or missing department")
        email=None
        if row["work_email"]:
            try:email=email_address(row["work_email"])
            except HTTPException:errors.append("Invalid email")
            if not verified:errors.append("HR must confirm work emails have been verified")
            if email:
                if email in emails:errors.append("Email already assigned or duplicated")
                emails.add(email)
        scanner=scanners.get(row["scanner_serial"]) if row["scanner_serial"] else None
        pin=row["scanner_pin"]
        if bool(row["scanner_serial"])!=bool(pin):errors.append("Scanner serial and PIN must both be supplied")
        if row["scanner_serial"] and not scanner:errors.append("Unknown, disabled or test scanner")
        if scanner and station and str(scanner["branch_id"])!=str(station["id"]):errors.append("Scanner is not assigned to employee station")
        if pin:
            if not verified_scanners:errors.append("HR must confirm scanner ownership")
            try:
                if len(clean(row["scanner_evidence"],500))<8:raise ValueError()
            except ValueError:errors.append("Scanner verification reference required")
            try:clean(pin,64)
            except ValueError:errors.append("Invalid scanner PIN")
            if scanner:
                pair=(str(scanner["id"]),pin)
                if pair in pins:errors.append("Scanner PIN already mapped or duplicated")
                pins.add(pair)
        result.append({"line":line,**row,"hr_staff_id":hr_id,"aa_staff_id":aa_id,"hr_station":station["name"] if station else None,"errors":errors,"branch_id":station["id"] if station else None,
                       "department_id":dept["id"] if dept else None,"device_id":scanner["id"] if scanner else None,"email":email})
    return result

def process(body,actor,commit=False):
    rows=parse_csv(body.csv_text)
    with hr(actor) as (cur,org):
        lock(cur,org)
        refs=references(cur,org)
        checked=validate(rows,refs,body.verified_emails,body.verified_scanners)
        invalid=sum(bool(row["errors"]) for row in checked)
        if not commit:return {"total":len(checked),"invalid":invalid,"rows":checked}
        if invalid:raise HTTPException(409,"Import rejected. Preview again and correct all invalid rows.")
        for row in checked:
            employee=_insert(cur,org,{"branch_id":None},actor,row["aa_staff_id"],row["full_name"],row["branch_id"],row["department_id"])
            employee_id=employee["id"]
            metadata={"source":"hr_onboarding","job_title":row["designation"],"declared_shift":row["hr_shift"],
                      "match_state":"hr_verified","hr_profile":{"hr_staff_id":row["hr_staff_id"],"hr_name":row["full_name"],
                      "hr_department":row["department"],"hr_station":row["hr_station"],"designation":row["designation"],
                      "hr_shift":row["hr_shift"],"email":row["email"]}}
            cur.execute("""INSERT INTO attendance.audit_logs(organization_id,actor_subject,action,entity_type,entity_id,metadata)
                VALUES (%s,%s,'employee.roster_imported','employee',%s,%s::jsonb)""",(org,actor,str(employee_id),json.dumps(metadata)))
            if row["email"]:
                cur.execute("INSERT INTO attendance.compliance_contacts (organization_id,employee_id,email) VALUES (%s,%s,%s)",(org,employee_id,row["email"]))
                audit(cur,org,actor,"compliance.contact","employee",employee_id)
            if row["device_id"]:
                cur.execute("INSERT INTO attendance.device_employee_mappings (organization_id,device_id,employee_id,device_pin) VALUES (%s,%s,%s,%s)",(org,row["device_id"],employee_id,row["scanner_pin"]))
                cur.execute("""INSERT INTO attendance.audit_logs(organization_id,actor_subject,action,entity_type,entity_id,metadata)
                    VALUES (%s,%s,'employee.map_pin_verified','employee',%s,%s::jsonb)""",(org,actor,str(employee_id),json.dumps({"hr_staff_id":row["hr_staff_id"],"device_id":str(row["device_id"]),"pin":row["scanner_pin"],"evidence_reference":row["scanner_evidence"]})))
        audit(cur,org,actor,"employee.bulk_onboarding","employee_batch",len(checked))
        return {"created":len(checked)}

@router.post("/preview")
def preview(body:Batch,actor=Depends(gaz_subject)):
    return safe(process,body,actor)

@router.post("/commit")
def commit(body:Batch,actor=Depends(gaz_subject)):
    return safe(process,body,actor,True)
