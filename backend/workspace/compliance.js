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
  f.append(metricCards([["Pending reviews",v.incidents.filter(r=>r.status==="pending").length,"Verify attendance before counting"],["Warnings ready",v.queue.length,"Awaiting HR approval"],["Approved",v.warnings.filter(r=>r.status==="approved").length,"Awaiting dispatch"],["SMTP accepted",v.warnings.filter(r=>r.status==="sent").length,"Not proof of inbox delivery"]]));
  const policy=panel("Compliance policy","Separate monthly counters: "+v.thresholds.late+" late arrivals / "+v.thresholds.absence+" absences. Only reviewed unexcused incidents count.");
  policy.append(N("p","Refresh detects candidates for the selected date range across all stations and departments. Missing punches are not proof of absence."),button("Refresh attendance exceptions",async()=>{await api("compliance/refresh","POST",{start:$("start").value,end:$("end").value});await load()},"primary"),N("p",v.smtp_enabled?"Dispatch enabled; confirm each approved warning.":"Email dispatch disabled. Approvals are saved but no email will be sent."));f.append(policy);
  const review=panel("Departmental review","Review candidate dates and record explanations; original device records are preserved.");
  review.append(table(v.incidents,[["full_name","Employee"],["department","Department"],["work_date","Date"],["kind","Type"],["evidence","Evidence"],["status","Status"],["reason","Explanation"],["assignment_id","Review",r=>reviewActions(r,"compliance/review/",()=>load())]]));f.append(review);
  const q=panel("Warning approval centre","Review dates and recipients before authorizing. Approval does not send email.");
  q.append(table(v.queue,[["full_name","Employee"],["department","Department"],["kind","Type"],["dates","Dates",r=>r.dates.join(", ")],["recipient","Recipient"],["employee_id","Action",r=>button("Preview & approve",async()=>{
    if(!r.recipient)throw Error("Register the employee's verified email first.");
    const text="To: "+r.recipient+"\nSubject: GAZ attendance notice\n\nDear "+r.full_name+",\n\nFollowing attendance review, the following "+(r.kind==="late"?"late arrivals":"absences")+" were recorded as unexcused:\n"+r.dates.map(d=>"- "+d).join("\n")+"\n\nPlease contact your Head of Department or HR if you believe any record is incorrect.\n\nHuman Resources | GAZ";
    if(!confirm(text+"\n\nApprove this notice? No email is sent yet."))return;
    await api("compliance/approve","POST",{employee_id:r.employee_id,kind:r.kind,assignment_ids:r.assignment_ids});await load();
  },"primary")]]));f.append(q);
  const sent=panel("Communications & dispatch","Approved notices are immutable. Uncertain or interrupted sends require provider reconciliation; never retry blindly.");
  sent.append(table(v.warnings,[["full_name","Employee"],["recipient","Recipient"],["kind","Type"],["status","Status"],["approved_at","Approved",r=>fmtDate(r.approved_at)],["id","Actions",r=>{
    const a=N("div",undefined,"actions");a.append(button("View email",()=>alert(r.subject+"\n\n"+r.body)));
    if(r.status==="approved")a.append(button("Cancel",async()=>{if(!confirm("Cancel this unsent notice? Its incident history remains locked."))return;await api("compliance/cancel/"+r.id,"POST",{});await load()}));
    if(r.status==="approved"&&v.smtp_enabled)a.append(button("Send approved email",async()=>{if(!confirm("Send this approved warning to "+r.recipient+"?"))return;await api("compliance/send/"+r.id,"POST",{});await load()},"primary"));return a;
  }]]));f.append(sent);
  const contacts=panel("Employee email directory","Enter only a verified work email. No address is inferred from a name.");
  if(c.employees.length)contacts.append(form([["employee_id","Employee","select",selections(c.employees,x=>x.employee_number+" / "+x.full_name)],["email","Verified email","email"]],x=>api("compliance/contact","POST",x),"Save email"));f.append(contacts);
  const hod=panel("Head of Department access","Grant a verified Google email access only to the selected department's exception review portal.");
  const link=N("a","Open HOD review portal");link.href="/workspace/hod.html";hod.append(link);
  if(c.departments.length)hod.append(form([["department_id","Department","select",selections(c.departments,x=>x.name)],["email","HOD Google email","email"]],x=>api("compliance/hod-grant","POST",x),"Grant access"));
  hod.append(table(v.hods,[["department_id","Department",r=>c.departments.find(x=>x.id===r.department_id)?.name||"Unavailable"],["email","HOD email"],["email","Action",r=>button("Revoke",async()=>{if(!confirm("Revoke this department access?"))return;await api("compliance/hod-revoke","POST",r);await load()})]]));f.append(hod);
  return f;
}
