 "use strict";
async function monthlyReportView(){
 const p=panel("Monthly management report","Automatic delivery on the 21st at 08:00 EAT. Reporting cycle: previous 20th through current 19th. One branded PDF and one consolidated CSV.");
 let v;try{v=await data("monthly-report/settings")}catch(e){p.append(N("p","Monthly reporting settings unavailable."));return p}
 p.append(metricCards([["Monthly delivery",v.settings.enabled?"Enabled":"Paused"],["Email service",v.email_enabled&&v.smtp_configured?"Configured":"Disabled / incomplete"],["Delivery day","21st"],["Recipients",v.settings.recipients.length]]));
 const f=N("form",undefined,"form"),lab=N("label","Authorized management emails (comma separated)"),emails=N("input");emails.type="text";emails.value=v.settings.recipients.join(", ");emails.maxLength=2600;lab.append(emails);
 const enabled=N("input");enabled.type="checkbox";enabled.checked=v.settings.enabled;const e=N("label");e.append(enabled,N("span"," Enable automatic monthly delivery"));
 const verify=N("input");verify.type="checkbox";const a=N("label");a.append(verify,N("span"," I confirm these recipients are authorized to receive confidential employee information."));
 const save=N("button","Save monthly settings","primary");save.type="submit";f.append(lab,e,a,save);
 f.onsubmit=async ev=>{ev.preventDefault();save.disabled=true;try{await api("monthly-report/settings","POST",{recipients:emails.value.split(",").map(x=>x.trim()).filter(Boolean),enabled:enabled.checked,verified:verify.checked});await load()}catch(err){$("error").textContent=err.message}finally{save.disabled=false}};
 p.append(f);
 const actions=N("div",undefined,"actions");
 for(const fmt of ["pdf","csv"])actions.append(button("Preview latest "+fmt.toUpperCase(),async()=>{const r=await api("monthly-report/preview/"+fmt),b=await r.blob(),u=URL.createObjectURL(b),link=N("a");link.href=u;link.download="GAZ-monthly-attendance."+fmt;link.click();setTimeout(()=>URL.revokeObjectURL(u),2000)}));
 p.append(actions,N("p","Reports use actual authorized records. Missing punches and unrostered days remain unverified; no employee warnings are sent by this feature."));
 const h=panel("Monthly report delivery history","Accepted means the SMTP service accepted the email, not confirmed inbox delivery. Sending or uncertain requires manual reconciliation.");
 h.append(table(v.history,[["issue","Scheduled date"],["recipient","Recipient"],["period_start","Period from"],["period_end","Period to"],["status","Status"],["date","Updated",r=>fmtDate(r.date)]]));p.append(h);
 return p;
}
