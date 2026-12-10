 "use strict";
function onboardingView(c){
 const p=panel("Bulk employee onboarding","Upload an Excel-compatible CSV. Preview all rows before registering employees, verified work emails and scanner PINs together.");
 const header="staff_number,full_name,station_code,department,work_email,scanner_serial,scanner_pin";
 const actions=N("div",undefined,"actions");
 function saveCsv(name,content){const u=URL.createObjectURL(new Blob([content],{type:"text/csv;charset=utf-8"})),a=N("a");a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}
 actions.append(button("Download CSV template",()=>saveCsv("GAZ-employee-onboarding.csv",header+"\r\n")));
 p.append(actions,N("p","Required: staff number, full name and active station code. Department, email and scanner mapping are optional. Preserve leading zeros by formatting staff numbers and PINs as text in Excel."));
 const codes=panel("Reference information","Use the exact station codes, department names and scanner serial numbers.");
 codes.append(table(c.branches.filter(x=>x.active),[["code","Station code"],["name","Station"]]),table(c.departments,[["name","Department"]]),table(c.devices.filter(x=>x.enabled),[["serial_number","Scanner serial"],["label","Scanner"],["branch_id","Station",x=>c.branches.find(b=>b.id===x.branch_id)?.code||"Unknown"]]));
 const details=N("details");details.append(N("summary","Show valid station, department and scanner values"),codes);p.append(details);
 const file=N("input");file.type="file";file.accept=".csv,text/csv";const label=N("label","Employee CSV file");label.append(file);
 const check=N("input");check.type="checkbox";const attest=N("label");attest.append(check,N("span"," I have verified all work email addresses included in this file."));
 const status=N("p","Select a CSV file."),result=N("div");let snapshot=null,revision=0;
 const preview=button("Validate and preview",async()=>{
   snapshot=null;commit.disabled=true;result.replaceChildren();const current=++revision;
   if(!file.files?.[0])throw Error("Choose a CSV file first.");
   if(file.files[0].size>400000)throw Error("CSV exceeds 400 KB.");
   const body={csv_text:await file.files[0].text(),verified_emails:check.checked};
   const v=await(await api("onboarding/preview","POST",body)).json();
   if(current!==revision)return;
   status.textContent=v.total+" rows; "+v.invalid+" invalid. No employees created.";
   result.append(table(v.rows,[["line","CSV line"],["staff_number","Staff no."],["full_name","Employee"],["station_code","Station"],["department","Department"],["work_email","Email"],["scanner_pin","PIN"],["errors","Validation",r=>r.errors.length?r.errors.join("; "):"Ready"]]));
   if(!v.invalid){snapshot=body;commit.disabled=false;}
 },"primary");
 const commit=button("Register validated employees",async()=>{
   if(!snapshot)throw Error("Preview a valid CSV first.");
   if(!confirm("Create all validated employees? Existing employees will not be overwritten."))return;
   const v=await(await api("onboarding/commit","POST",snapshot)).json();snapshot=null;status.textContent=v.created+" employees registered.";await load(true);
 },"primary");commit.disabled=true;
 const reset=()=>{revision++;snapshot=null;commit.disabled=true;result.replaceChildren();status.textContent="Validate the current file before registering.";};
 file.onchange=reset;check.onchange=reset;const controls=N("div",undefined,"onboarding-controls"),buttons=N("div",undefined,"actions");buttons.append(preview,commit);controls.append(label,attest,buttons,status);p.append(controls,result);return p;
}
