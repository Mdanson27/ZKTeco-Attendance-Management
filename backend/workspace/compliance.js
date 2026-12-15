"use strict";
function reviewActions(r,path,refresh){
  if(r.locked||r.status==="withdrawn")return N("span",r.locked?"Warning locked":"Withdrawn");
  const a=N("div",undefined,"actions");
  for(const [status,label] of [["excused","Excuse"],["unexcused","Confirm unexcused"],["pending","Defer"]]){
    a.append(button(label,async()=>{
      const reason=prompt(status==="unexcused"?"Record verification (scanner coverage, roster, leave and no valid excuse):":"Record reason / explanation:",r.reason||"");
      if(!reason?.trim())return;
      await api(path+r.assignment_id+"/"+r.kind,"POST",{status,reason});await refresh();
    }));
  }
  return a;
}
async function complianceView(c){
  const v=await data("compliance"),f=document.createDocumentFragment();
  const active=c.employees.filter(e=>e.active),contactCount=active.filter(e=>officialMeta(e,c)?.hr_email).length;
  const readiness=panel("Compliance readiness","Required inputs for reliable late-arrival and absence decisions.");readiness.append(metricCards([["Active employees",active.length],["HR email contacts",contactCount+"/"+active.length],["Timed shift templates",c.shifts.length],["HOD access grants",v.hods.length]]),N("p",c.shifts.length?"Confirm dated shift assignments, leave records and scanner coverage before reviewing incidents.":"No confirmed shift start/end times are configured. Automatic lateness and absence decisions are blocked."),button("Configure verified shifts",()=>select("shifts")),button("Print compliance review",()=>window.print()));f.append(readiness);
  const notices=panel("Action centre","Live HR reminders. Employee notices are never sent by the scheduled scan.");
  try{
    const a=await data("compliance/notifications");paintComplianceBadge(a);
    const schedule=a.scheduler;
    notices.append(metricCards([
      ["Pending reviews",a.reviews.pending,"Awaiting an explanation or verification"],
      ["Overdue reviews",a.reviews.overdue,schedule.reminder_days+" calendar days or older"],
      ["Warnings to approve",a.warnings_ready,a.missing_email+" missing verified email"],
      ["Dispatch follow-up",a.approved+a.uncertain,a.uncertain+" uncertain or interrupted"]
    ]));
    notices.append(N("p",schedule.enabled?"Automatic detection enabled. Daily after "+String(schedule.hour_eat).padStart(2,"0")+":00 EAT; previous "+schedule.lookback_days+" dates.":"Automatic detection is paused."));
    if(schedule.scan_due)notices.append(N("p","Today\x27s automatic scan is due or awaiting retry."));
    notices.append(N("p",schedule.last_success?"Last successful automatic scan: "+fmtDate(schedule.last_success):"No successful automatic scan recorded yet. Manual refresh remains available."));
    const links=N("div",undefined,"actions");
    for(const [id,label] of [["compliance-review","Review attendance"],["compliance-queue","Approve warnings"],["compliance-dispatch","Review dispatch"]]){
      links.append(button(label,()=>{document.getElementById(id)?.scrollIntoView({behavior:"smooth",block:"start"})}));
    }
    notices.append(links);
    if(a.departments.length)notices.append(table(a.departments,[["department","Department"],["pending","Pending"],["overdue","Overdue"],["oldest","Oldest date"]]));
  }catch(e){notices.append(N("p","Automatic reminder status is unavailable. The review and approval workflows below remain available."));}
  f.append(notices);
  f.append(metricCards([["Pending reviews",v.incidents.filter(r=>r.status==="pending").length,"Verify attendance before counting"],["Warnings ready",v.queue.length,"Awaiting HR approval"],["Approved",v.warnings.filter(r=>r.status==="approved").length,"Awaiting dispatch"],["SMTP accepted",v.warnings.filter(r=>r.status==="sent").length,"Not proof of inbox delivery"]]));
  if(!c.employees.some(e=>e.active)||!c.shifts.length)f.append(N("div","Compliance is not ready: HR-confirmed active staff and assigned shifts are required. Zero warnings does not establish full attendance.","readiness-note"));const policy=panel("Compliance policy","Separate monthly counters: "+v.thresholds.late+" late arrivals / "+v.thresholds.absence+" absences. Only reviewed unexcused incidents count.");
  policy.append(N("p","Refresh detects candidates for the selected date range across all stations and departments. Missing punches are not proof of absence."),button("Refresh attendance exceptions",async()=>{await api("compliance/refresh","POST",{start:$("start").value,end:$("end").value});await load()},"primary"),N("p",v.smtp_enabled?"Dispatch enabled; confirm each approved warning.":"Email dispatch disabled. Approvals are saved but no email will be sent."));f.append(policy);
  const review=panel("Departmental review","Review candidate dates and record explanations; original device records are preserved.");
  review.id="compliance-review";
  review.append(table(v.incidents,[["employee_id","Staff ID",r=>linkedAaId(r,c)],["full_name","Employee"],["department","Department"],["work_date","Date"],["kind","Type"],["evidence","Evidence"],["status","Status"],["reason","Explanation"],["assignment_id","Review",r=>reviewActions(r,"compliance/review/",()=>load())]]));f.append(review);
  const q=panel("Warning approval centre","Review dates and recipients before authorizing. Approval does not send email.");
  q.id="compliance-queue";
  q.append(table(v.queue,[["employee_id","Staff ID",r=>linkedAaId(r,c)],["full_name","Employee"],["department","Department"],["kind","Type"],["dates","Dates",r=>r.dates.join(", ")],["recipient","Recipient"],["employee_id","Action",r=>button("Preview & approve",async()=>{
    if(!r.recipient)throw Error("Register the employee's verified email first.");
    const text="To: "+r.recipient+"\nSubject: GAZ attendance notice\n\nDear "+r.full_name+",\n\nFollowing attendance review, the following "+(r.kind==="late"?"late arrivals":"absences")+" were recorded as unexcused:\n"+r.dates.map(d=>"- "+d).join("\n")+"\n\nPlease contact your Head of Department or HR if you believe any record is incorrect.\n\nHuman Resources | GAZ";
    if(!confirm(text+"\n\nApprove this notice? No email is sent yet."))return;
    await api("compliance/approve","POST",{employee_id:r.employee_id,kind:r.kind,assignment_ids:r.assignment_ids});await load();
  },"primary")]]));f.append(q);
  const sent=panel("Communications & dispatch","Approved notices are immutable. Uncertain or interrupted sends require provider reconciliation; never retry blindly.");
  sent.id="compliance-dispatch";
  sent.append(table(v.warnings,[["employee_id","Staff ID",r=>linkedAaId(r,c)],["full_name","Employee"],["recipient","Recipient"],["kind","Type"],["status","Status"],["approved_at","Approved",r=>fmtDate(r.approved_at)],["id","Actions",r=>{
    const a=N("div",undefined,"actions");a.append(button("View email",()=>alert(r.subject+"\n\n"+r.body)));
    if(r.status==="approved")a.append(button("Cancel",async()=>{if(!confirm("Cancel this unsent notice? Its incident history remains locked."))return;await api("compliance/cancel/"+r.id,"POST",{});await load()}));
    if(r.status==="approved"&&v.smtp_enabled)a.append(button("Send approved email",async()=>{if(!confirm("Send this approved warning to "+r.recipient+"?"))return;await api("compliance/send/"+r.id,"POST",{});await load()},"primary"));return a;
  }]]));f.append(sent);
  const contacts=panel("Employee email directory","Enter only a verified work email. No address is inferred from a name.");
  if(c.employees.length)contacts.append(form([["employee_id","Employee","select",selections(active,x=>employeeChoiceLabel(x,c))],["email","Verified email","email"]],x=>api("compliance/contact","POST",x),"Save email"));f.append(contacts);
  const hod=panel("Head of Department access","Grant a verified Google email access only to the selected department's exception review portal.");
  const link=N("a","Open HOD review portal");link.href="/workspace/hod";hod.append(link);
  if(c.departments.length)hod.append(form([["department_id","Department","select",selections(c.departments,x=>x.name)],["email","HOD Google email","email"]],x=>api("compliance/hod-grant","POST",x),"Grant access"));
  hod.append(table(v.hods,[["department_id","Department",r=>c.departments.find(x=>x.id===r.department_id)?.name||"Unavailable"],["email","HOD email"],["email","Action",r=>button("Revoke",async()=>{if(!confirm("Revoke this department access?"))return;await api("compliance/hod-revoke","POST",r);await load()})]]));f.append(hod);
  return f;
}
