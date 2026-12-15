 "use strict";
function singleEmployeeOnboarding(c){
 const p=panel("Register employee","Enter the exact GAZ HR Staff ID. The AutoMinds AA identifier is generated automatically. No scanner PIN or roster number is used as an HR ID.");
 const stations=c.branches.filter(x=>x.active),devices=c.devices.filter(x=>x.enabled);
 if(!stations.length||!c.departments.length){p.append(empty("Configure an active station and department first."));return p;}
 const f=form([["hr_staff_id","Official HR Staff ID","text"],["full_name","HR registered full name","text"],["station_code","Station","select",[["","Select station"],...stations.map(x=>[x.code,stationName(x.name)])]],["department","Department","select",[["","Select department"],...c.departments.map(x=>[x.name,x.name])]],["designation","Designation","text"],["hr_shift","HR shift classification","text"],["work_email","Verified email (optional)","email"],["scanner_serial","Scanner (optional)","select",[["","No scanner yet"],...devices.map(x=>[x.serial_number,scannerName(x.label)])]],["scanner_pin","Scanner PIN (optional)","text"],["scanner_evidence","Scanner verification reference (optional)","text"]],async v=>{
  if(!v.station_code||!v.department)throw Error("Select an active station and department.");
  const raw=v.hr_staff_id.trim().replace(/^AA-/i,"");
  if(!/^[0-9]+$/.test(raw))throw Error("Enter the exact numerical HR Staff ID, preserving leading zeros.");
  if(!confirm("Register AA-"+raw+" as "+v.full_name+"? Confirm all supplied HR details, any email and scanner ownership."))throw Error("Registration cancelled.");
  await api("employees","POST",{...v,verified_emails:!!v.work_email,verified_scanners:!!v.scanner_serial});
 },"Register employee");
 for(const name of ["work_email","scanner_pin","scanner_evidence"])f.querySelector('[name="'+name+'"]').required=false;
 p.append(f);return p;
}
function onboardingView(c){
 const p=panel("Bulk employee onboarding","Upload an Excel-compatible CSV. Preview all rows before registering employees, verified work emails and scanner PINs together.");
 const header="hr_staff_id,full_name,station_code,department,designation,hr_shift,work_email,scanner_serial,scanner_pin,scanner_evidence";
 const actions=N("div",undefined,"actions");
 function saveCsv(name,content){const u=URL.createObjectURL(new Blob([content],{type:"text/csv;charset=utf-8"})),a=N("a");a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}
 actions.append(button("Download CSV template",()=>saveCsv("GAZ-employee-onboarding.csv",header+"\r\n")));
 p.append(actions,N("p","Required: official HR ID, full name, active station code, department, designation and HR shift classification. Email and scanner mapping are optional; scanner mappings require a verification reference. Preserve leading zeros by formatting HR IDs and PINs as text in Excel."));
 const codes=panel("Reference information","Use the exact station codes, department names and scanner serial numbers.");
 codes.append(table(c.branches.filter(x=>x.active),[["code","Station code"],["name","Station"]]),table(c.departments,[["name","Department"]]),table(c.devices.filter(x=>x.enabled),[["serial_number","Scanner serial"],["label","Scanner"],["branch_id","Station",x=>c.branches.find(b=>b.id===x.branch_id)?.code||"Unknown"]]));
 const details=N("details");details.append(N("summary","Show valid station, department and scanner values"),codes);p.append(details);
 const file=N("input");file.type="file";file.accept=".csv,text/csv";const label=N("label","Employee CSV file");label.append(file);
 const check=N("input");check.type="checkbox";const attest=N("label");attest.append(check,N("span"," I have verified all work email addresses included in this file."));
 const scannerCheck=N("input");scannerCheck.type="checkbox";const scannerAttest=N("label");scannerAttest.append(scannerCheck,N("span"," I have verified every supplied scanner serial, PIN and ownership reference."));
 const status=N("p","Select a CSV file."),result=N("div");let snapshot=null,revision=0;
 const preview=button("Validate and preview",async()=>{
   snapshot=null;commit.disabled=true;result.replaceChildren();const current=++revision;
   if(!file.files?.[0])throw Error("Choose a CSV file first.");
   if(file.files[0].size>400000)throw Error("CSV exceeds 400 KB.");
   const body={csv_text:await file.files[0].text(),verified_emails:check.checked,verified_scanners:scannerCheck.checked};
   const v=await(await api("onboarding/preview","POST",body)).json();
   if(current!==revision)return;
   status.textContent=v.total+" rows; "+v.invalid+" invalid. No employees created.";
   result.append(table(v.rows,[["line","CSV line"],["aa_staff_id","AutoMinds Staff ID"],["hr_staff_id","GAZ HR ID"],["full_name","Employee"],["station_code","Station"],["department","Department"],["designation","Designation"],["hr_shift","HR shift"],["work_email","Email"],["scanner_pin","PIN"],["errors","Validation",r=>r.errors.length?r.errors.join("; "):"Ready"]]));
   if(!v.invalid){snapshot=body;commit.disabled=false;}
 },"primary");
 const commit=button("Register validated employees",async()=>{
   if(!snapshot)throw Error("Preview a valid CSV first.");
   if(!confirm("Create all validated employees? Existing employees will not be overwritten."))return;
   const v=await(await api("onboarding/commit","POST",snapshot)).json();snapshot=null;status.textContent=v.created+" employees registered.";await load(true);
 },"primary");commit.disabled=true;
 const reset=()=>{revision++;snapshot=null;commit.disabled=true;result.replaceChildren();status.textContent="Validate the current file before registering.";};
 file.onchange=reset;check.onchange=reset;scannerCheck.onchange=reset;const controls=N("div",undefined,"onboarding-controls"),buttons=N("div",undefined,"actions");buttons.append(preview,commit);controls.append(label,attest,scannerAttest,buttons,status);p.append(controls,result);return p;
}
