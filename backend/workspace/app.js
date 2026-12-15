"use strict";
const $=id=>document.getElementById(id);
const N=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined&&text!==null)n.textContent=String(text);if(cls)n.className=cls;return n};
const appState={page:"overview",catalog:null,employee:null,auth:null,busy:false,epoch:0,ready:false,attendanceQuery:"",attendanceMode:"current",scope:null};
const pages=[["overview","Overview","▦","Company-wide workforce and attendance observations"],["attendance","Live attendance","◉","Recorded device transactions across stations"],["employees","Employees","♙","Find staff and explore their attendance history"],["shifts","Shifts & rosters","◷","Configure shift patterns and staff assignments"],["timesheets","Timesheets","▤","Provisional shift calculations and attendance exceptions"],["departments","Departments","▥","Manage departments and compare workforce activity"],["stations","Stations","⌂","Manage locations and station-level activity"],["analytics","Analytics","↗","Explore recorded activity by period, station and hour"],["reports","Reports centre","▧","Download branded, filterable attendance and roster reports"],["exceptions","Identity review","!","Reconcile scanner identities and review historical associations"],["devices","Biometric devices","◎","Inspect registered attendance devices and connectivity"],["audit","Audit & settings","⚙","Review authorized administrative operations"]];
pages.splice(5,0,["compliance","Attendance compliance","!","Review attendance exceptions and authorize notices"]);
const fmtDate=v=>v?new Intl.DateTimeFormat("en-GB",{timeZone:"Africa/Kampala",dateStyle:"medium",timeStyle:"medium"}).format(new Date(v)):"—";
const today=new Intl.DateTimeFormat("en-CA",{timeZone:"Africa/Kampala",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date());const iso=t=>t.find(p=>p.type==="year").value+"-"+t.find(p=>p.type==="month").value+"-"+t.find(p=>p.type==="day").value;
$("start").value=iso(today).slice(0,8)+"01";$("end").value=iso(today);
for(let i=0;i<28;i++){const s=N("span",Array.from({length:70},(_,j)=>(i*13+j*7+i*j)%3===0?"1":"0").join("\n"));s.style.animationDelay=(-i*1.63)+"s";document.querySelector(".binary").append(s)}
for(const [key,title,icon] of pages){const b=N("button",undefined);b.dataset.page=key;b.append(N("span",icon,"nav-symbol"),N("span",title));if(key==="compliance"){const badge=N("span","","compliance-badge");badge.id="compliance-alert";badge.hidden=true;b.append(badge)}b.onclick=()=>select(key);$("nav").append(b)}
function option(s,id,label){const o=N("option",label);o.value=id;s.append(o)}
function setOptions(s,items,all,display=x=>x.name){const prior=s.value;s.replaceChildren();if(all!==null)option(s,"",all);for(const item of items)option(s,item.id,display(item));if([...s.options].some(o=>o.value===prior))s.value=prior}
function params(extra={}){const p=new URLSearchParams({start:$("start").value,end:$("end").value});if($("branch").value)p.set("branch",$("branch").value);if($("department").value)p.set("department",$("department").value);for(const [k,v] of Object.entries(extra))if(v)p.set(k,v);return p}
async function token(){const a=appState.auth;let session;try{session=await a.getSession()}catch(e){throw Error("Could not retrieve the verified session: "+e.message)}if(session?.error)throw Error("Session check failed: "+(session.error.message||session.error.status||"unknown error"));const t=session?.data?.session?.token;if(typeof t!=="string"||t.length<10)throw Error("No verified sign-in session. Please sign in again.");return t}
async function api(path,method="GET",body){const r=await fetch("/api/gaz/"+path,{method,headers:{Authorization:"Bearer "+await token(),...(body?{"Content-Type":"application/json"}:{})},body:body?JSON.stringify(body):undefined,cache:"no-store"});if(!r.ok){const j=await r.json().catch(()=>({}));const err=Error(typeof j.detail==="string"?j.detail:"Request failed ("+r.status+")");err.status=r.status;throw err}return r}
const data=async(path)=>await(await api(path)).json();
async function catalog(){appState.catalog=await data("catalog");setOptions($("branch"),appState.catalog.branches,"All stations",x=>stationName(x.name));setOptions($("department"),appState.catalog.departments,"All departments");return appState.catalog}
function panel(title,desc){const p=N("article",undefined,"panel"),head=N("div",undefined,"panel-header"),t=N("div");t.append(N("h2",title));if(desc)t.append(N("p",desc));head.append(t);p.append(head);return p}
function empty(msg="No records in this view. Add organization data or import authorized attendance records."){return N("div",msg,"empty")}
function metricCards(items){const g=N("div",undefined,"metrics");for(const [label,value,sub,action] of items){const p=N(action?"button":"div",undefined,"metric");p.append(N("div",label,"label"),N("strong",value??"—"),N("small",sub||""));if(action){p.style.textAlign="left";p.onclick=action}g.append(p)}return g}
function table(rows,cols){if(!rows.length)return empty();const w=N("div",undefined,"table-wrap"),t=N("table"),thead=N("thead"),hr=N("tr"),tb=N("tbody");for(const [,label] of cols)hr.append(N("th",label));thead.append(hr);for(const row of rows.slice(0,500)){const tr=N("tr");for(const [key,,render] of cols){const td=N("td");const v=render?render(row):formatCell(key,row[key]);if(v instanceof Node)td.append(v);else td.textContent=v===null||v===undefined||v===""?"—":String(v);tr.append(td)}tb.append(tr)}t.append(thead,tb);w.append(t);if(rows.length>500)w.append(N("p","Showing first 500 records. Narrow the filters or export the full result."));return w}
function button(label,action,cls="secondary"){const b=N("button",label,cls);b.type="button";b.onclick=async()=>{b.disabled=true;try{await action()}catch(e){$("error").textContent=e.message}finally{b.disabled=false}};return b}
function bars(obj,orange=false){const d=N("div",undefined,orange?"orange":"");const values=Object.entries(obj||{});if(!values.length)return empty("No recorded activity in this period.");const max=Math.max(1,...values.map(x=>x[1]));for(const [name,count] of values){const r=N("div",undefined,"bar-row"),track=N("div",undefined,"bar-track"),fill=N("div",undefined,"bar-fill");fill.style.width=(100*count/max)+"%";track.append(fill);r.append(N("span",name),track,N("strong",count));d.append(r)}return d}
function trendChart(obj,columns=false){
 const values=Object.entries(obj||{});if(!values.length)return empty("No recorded activity in this period.");
 const box=N("div",undefined,"trend-chart"),ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg");
 const W=640,H=232,left=52,right=22,top=20,bottom=42,plotW=W-left-right,plotH=H-top-bottom,max=Math.max(1,...values.map(x=>Number(x[1])||0)),scale=Math.ceil(max/4)*4;
 const el=(tag,attrs,txt)=>{const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(txt!==undefined)n.textContent=txt;return n};
 svg.setAttribute("viewBox","0 0 "+W+" "+H);svg.setAttribute("role","img");svg.setAttribute("aria-label","Recorded transactions by "+(columns?"hour":"date"));svg.append(el("title",{},values.map(([k,v])=>k+": "+v).join("; ")));
 for(let i=0;i<=4;i++){const y=top+plotH*i/4;svg.append(el("line",{x1:left,y1:y,x2:W-right,y2:y,stroke:"#e5e8f1"}),el("text",{x:left-8,y:y+4,"text-anchor":"end",fill:"#67748a","font-size":11},Math.round(scale*(1-i/4)).toLocaleString()));}
 const step=plotW/values.length,pts=values.map(([k,v],i)=>[left+step*(i+.5),top+plotH*(1-Number(v)/scale)]);
 if(!columns){const line=pts.map(p=>p.join(",")).join(" ");svg.append(el("polygon",{points:left+step/2+","+(top+plotH)+" "+line+" "+pts.at(-1)[0]+","+(top+plotH),fill:"#eaeafb"}),el("polyline",{points:line,fill:"none",stroke:"#292b83","stroke-width":3,"stroke-linejoin":"round"}));}
 pts.forEach(([x,y],i)=>{const [k,v]=values[i];const item=columns?el("rect",{x:x-step*.32,y,width:step*.64,height:Math.max(0,top+plotH-y),rx:3,fill:"#ee8b24"}):el("circle",{cx:x,cy:y,r:4,fill:"#292b83",stroke:"white","stroke-width":1.5});item.append(el("title",{},k+": "+v));svg.append(item);if(i===0||i===values.length-1||i%Math.ceil(values.length/7)===0)svg.append(el("text",{x,y:H-17,"text-anchor":"middle","font-size":10,fill:"#67748a"},k.length===10?k.slice(5):k));});
 box.append(svg);const details=N("details",undefined,"chart-data");details.append(N("summary","View chart data"),table(values.map(([period,count])=>({period,count})),[["period","Period"],["count","Transactions"]]));box.append(details);return box;
}
function form(fields,submit,label="Save"){const f=N("form",undefined,"form");for(const field of fields){const [name,title,type,opts,initial]=field;const l=N("label",title);const i=N(type==="select"?"select":"input");i.name=name;if(type==="select"){for(const [value,label] of opts||[])option(i,value,label)}else{i.type=type||"text";if(type==="number"){i.min=0;i.max=180}if(type==="text")i.maxLength=200;if(initial!==undefined)i.value=initial}i.required=!(opts&&type==="select"&&opts.some(o=>o[0]===""));l.append(i);f.append(l)}const b=N("button",label,"primary");b.type="submit";f.append(b);f.onsubmit=async e=>{e.preventDefault();b.disabled=true;$("error").textContent="";try{const v=Object.fromEntries(new FormData(f));await submit(v);$("notice").textContent="Saved successfully.";await load(true)}catch(e){$("error").textContent=e.message}finally{b.disabled=false}};return f}
function selections(items,label,emptyOption=false){return [...(emptyOption?[["","Not assigned"]]:[]),...items.map(x=>[x.id,label(x)])]}

function staffId(value){
 const id=String(value||"");
 const m=/^PILOT-(HO|SS|SR|AS)-(\d+)$/i.exec(id);
 return m?(m[1].toUpperCase()==="SS"?"SR":m[1].toUpperCase())+"-"+m[2].padStart(2,"0"):id;
}
function stationName(value){
 return {"GAZ Bugolobi-Service Bay":"Auto Shop","Silver Springs":"Staff Room"}[value]||value;
}
function scannerName(value){
 return {"Silver Springs \u2014 Facial attendance":"Head Office \u2014 Face scanner","Silver Springs \u2014 Fingerprint":"Staff Room \u2014 Fingerprint","Auto Shop \u2014 Fingerprint attendance":"Auto Shop \u2014 Fingerprint"}[value]||value;
}
function eventName(value){
 return {check_in:"Clock in",check_out:"Clock out",additional_scan:"Additional scan",duplicate_scan:"Duplicate scan",break_in:"Break return",break_out:"Break start",unresolved:"Attendance captured"}[value]||"Attendance captured";
}
function observedProfile(row){
 const snapshots=appState.catalog?.observed_rosters||[];
 const device=(appState.catalog?.devices||[]).find(d=>d.label===row.device);
 const snapshot=snapshots.find(x=>x.serial_number===(row.serial_number||device?.serial_number));
 return snapshot?.metadata?.profiles?.find(x=>String(x.pin)===String(row.device_pin));
}
// A scanner PIN is a device-local registration, not an official HR staff ID.
function scannerRegistration(row,catalog){
 if(row.employee_id||!row.serial_number||row.device_pin===undefined||row.device_pin===null)return null;
 const d=(catalog?.devices||[]).find(x=>x.serial_number===row.serial_number);
 const prefix={"3259150400923":"AS","CQQC233762449":"SR","CMSY220360001":"HO"}[row.serial_number];
 if(!d||!prefix)return null;
 const pin=String(row.device_pin);
 if(!/^\d+$/.test(pin))return null;
 const snapshot=(catalog?.observed_rosters||[]).find(x=>x.serial_number===row.serial_number);
 const p=snapshot?.metadata?.profiles?.find(x=>String(x.pin)===pin);
 const name=String(p?.name??"").trim();
 if(!name||/^\d+$/.test(name))return null;
 return {id:prefix+"-"+pin.padStart(2,"0"),name};
}
function scannerAttendanceRows(rows,catalog){
 const groups=new Map(),day=new Intl.DateTimeFormat("en-CA",{timeZone:"Africa/Kampala",year:"numeric",month:"2-digit",day:"2-digit"});
 const output=rows.map(row=>{
  const registration=scannerRegistration(row,catalog);
  const r=registration?{...row,scanner_registration:registration}:row;
  if(!r.serial_number||r.device_pin===undefined||r.device_pin===null)return r;
  const stamp=new Date(r.occurred_at);
  if(!Number.isFinite(stamp.getTime()))return r;
  const key=JSON.stringify([r.serial_number,String(r.device_pin),day.format(stamp)]);
  if(!groups.has(key))groups.set(key,[]);
  groups.get(key).push(r);
  return r;
 });
 for(const group of groups.values()){
  group.sort((a,b)=>new Date(a.occurred_at)-new Date(b.occurred_at)||String(a.id||"").localeCompare(String(b.id||"")));
  const unique=[],seen=new Set();
  for(const r of group){
   const stamp=new Date(r.occurred_at).getTime();
   if(seen.has(stamp)){if(r.scanner_registration)r.scanner_event="duplicate_scan";continue}
   seen.add(stamp);unique.push(r);
  }
  unique.forEach((r,i)=>{if(r.scanner_registration)r.scanner_event=i===0?"check_in":i===unique.length-1?"check_out":"additional_scan"});
 }
 return output;
}
function attendanceSearchId(row){return row.employee_number?staffId(row.employee_number):row.scanner_registration?.id||"PIN "+row.device_pin;}
function linkedEmployee(row,catalog){return row.employee_id?(catalog?.employees||[]).find(e=>String(e.id)===String(row.employee_id))||null:null;}
function linkedHrId(row,catalog){const e=linkedEmployee(row,catalog);return e?hrIdText(e,catalog):"—";}
function linkedRosterId(row,catalog){const e=linkedEmployee(row,catalog);return e?officialIdText(e,catalog):"—";}
function attendanceIdentityTerms(row,catalog){const e=linkedEmployee(row,catalog),m=e?officialMeta(e,catalog):null;return [attendanceSearchId(row),row.employee_id?row.employee_number:null,e?.employee_number,m?.hr_staff_id,e?aaIdText(e,catalog):null,m?.hr_name,row.full_name,row.scanner_registration?.name,scannerRef(row.serial_number,row.device_pin),row.device_pin];}
function employeeChoiceLabel(e,catalog){return aaIdText(e,catalog)+" · "+e.full_name;}
function officialMeta(employee,catalog){
 return (catalog?.official_roster||[]).find(x=>String(x.employee_id)===String(employee.id))||null;
}
function hrIdText(e,catalog){return officialMeta(e,catalog)?.hr_staff_id||"Not supplied";}
function aaIdText(e,catalog){const m=officialMeta(e,catalog);return m?.aa_staff_id||(m?.hr_staff_id?"AA-"+m.hr_staff_id:"HR ID pending");}
function linkedAaId(row,catalog){const e=linkedEmployee(row,catalog);return e?aaIdText(e,catalog):"—";}
function hrProfileFields(e,catalog){const m=officialMeta(e,catalog)||{};return [["HR system name",m.hr_name],["AutoMinds Staff ID",aaIdText(e,catalog)],["GAZ HR Staff ID",m.hr_staff_id],["HR department",m.hr_department],["HR station",m.hr_station],["HR designation",m.job_title],["HR shift classification",m.declared_shift],["Email",m.hr_email],["HR username",m.hr_username],["Phone",m.hr_phone],["Gender",m.hr_gender]].map(([label,value])=>[label,value||"Not supplied"]);}
function rosterDirectoryRows(catalog,mode="current",query=""){
 const q=query.trim().toLowerCase();
 return (catalog?.employees||[]).filter(e=>(mode==="all"|| (mode==="archived"?!e.active:!!e.active))&&[e.full_name,e.employee_number,staffId(e.employee_number),e.branch_name,stationName(e.branch_name),e.department_name,officialMeta(e,catalog)?.job_title,aaIdText(e,catalog),officialMeta(e,catalog)?.hr_staff_id,officialMeta(e,catalog)?.hr_name,officialMeta(e,catalog)?.hr_department,officialMeta(e,catalog)?.hr_station,...(catalog.scanner_links||[]).filter(m=>m.employee_id===e.id).map(m=>scannerRef(m.serial_number,m.device_pin))].some(v=>String(v||"").toLowerCase().includes(q)));
}
function scannerRef(serial,pin){
 const prefix={"3259150400923":"AS","CQQC233762449":"SR","CMSY220360001":"HO"}[serial];
 return prefix&&pin!==undefined&&pin!==null&&String(pin)!==""?prefix+"-"+String(pin).padStart(2,"0"):pin!==undefined&&pin!==null?"PIN "+pin:"—";
}
function officialIdText(e,catalog){
 const m=officialMeta(e,catalog);
 return m?m.official_hr_id||"Not supplied":/^PILOT-|^ROSTER-/.test(e.employee_number||"")?"Not supplied":e.employee_number||"Not supplied";
}
function attendanceRosterStatus(r,catalog){
 if(!r.employee_id)return "review";
 const e=(catalog?.employees||[]).find(x=>x.id===r.employee_id);
 return e?.active?"current":e?"archived":"review";
}
function readableName(value){return value&&!/^\d+$/.test(String(value).trim())?value:"Name not registered"}
function scanLocations(id){
 return (appState.catalog?.scanner_links||[]).filter(x=>x.employee_id===id).map(x=>scannerRef(x.serial_number,x.device_pin)+" / "+stationName(x.station)).join("; ")||"Not linked";
}
function eventStatus(row){
 return row.scanner_registration?"Scanner registered":!row.employee_id||!row.full_name?"Identity pending":row.processing_status==="policy_derived"?(row.checkout_missing?"Checkout missing":row.interpretation==="check_out"?"Latest scan":"Recorded"):row.interpretation==="unresolved"||row.processing_status==="review"?"Verification pending":"Recorded";
}
function formatCell(key,value){
 if(key==="employee_number")return staffId(value);
 if(["branch","branch_name"].includes(key))return stationName(value);
 if(["device","label"].includes(key))return scannerName(value);
 if(key==="interpretation")return eventName(value);
 return value;
}

// Build review candidates from verified database associations and observed roster snapshots.
function identityRows(rows,c){
 const key=(serial,pin)=>JSON.stringify([String(serial),String(pin)]);
 const byKey=new Map(rows.map(r=>[key(r.serial_number,r.device_pin),{...r}]));
 for(const snapshot of c.observed_rosters||[]){
  const d=c.devices.find(x=>x.serial_number===snapshot.serial_number);
  if(!d)continue;
  for(const o of snapshot.metadata?.profiles||[]){
   if(o.pin===null||o.pin===undefined||String(o.pin).trim()==="")continue;
   const k=key(d.serial_number,o.pin);
   const r=byKey.get(k)||{device_id:d.id,device:d.label,serial_number:d.serial_number,station:c.branches.find(b=>b.id===d.branch_id)?.name,device_pin:String(o.pin),punches:0,unassociated:0,conflicting:0};
   r.observed_name=o.name;r.observed_date=snapshot.metadata?.snapshot_date;byKey.set(k,r);
  }
 }
 return [...byKey.values()].map(r=>{
  const flags=[];
  if(!r.employee_id)flags.push("Unlinked PIN");
  else{
   if(!r.full_name||/^\d+$/.test(String(r.full_name).trim())||!String(r.full_name).trim())flags.push("Missing employee name");
   if(!r.active)flags.push("Employment status unconfirmed");
   if(!r.department_id)flags.push("Department missing");
   if(r.observed_name&&r.full_name&&!/^\d+$/.test(String(r.observed_name).trim())&&String(r.observed_name).trim().toLowerCase()!==String(r.full_name).trim().toLowerCase())flags.push("Name differs");
  }
  if(Number(r.unassociated)>0)flags.push("Historical association pending");
  if(Number(r.conflicting)>0)flags.push("Historical mapping differs");
  return {...r,flags};
 });
}
function identityCsv(rows){
 const cols=[["station","Station"],["serial_number","Scanner serial"],["device_pin","Scanner PIN"],["observed_name","Observed scanner name (unverified)"],["aa_staff_id","AutoMinds Staff ID"],["full_name","Existing employee name"],["punches","Stored transactions"],["unassociated","Unassociated transactions"],["conflicting","Historical mapping differences"],["first_seen","First scan"],["last_seen","Last scan"],["flags","Review reasons"]];
 const cell=v=>{let s=Array.isArray(v)?v.join("; "):String(v??"");if(/^[\s]*[=+@-]|^[\t\r\n]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"'};
 return [cols.map(x=>cell(x[1])).concat(["Verified HR staff ID","Verified full name","Department","Employment status","PIN ownership dates","HR reviewer"].map(cell)).join(","),...rows.map(r=>cols.map(([k])=>cell(r[k])).concat(Array(6).fill('""')).join(","))].join("\r\n")+"\r\n";
}
function verifiedMappingPanel(c){
 const p=panel("Verify and link scanner identity","Create a current mapping only. Confirm the employee and exact device PIN using an authorized GAZ scanner roster or administrator confirmation. Historical scans are not reassigned.");
 p.id="verified-mapping";
 const employees=c.employees.filter(e=>e.active&&officialMeta(e,c)?.hr_staff_id);
 const devices=c.devices.filter(d=>d.enabled);
 if(!employees.length||!devices.length){p.append(empty("An active HR-identified employee and enabled attendance scanner are required."));return p;}
 const f=form([["employee_id","Employee","select",[["","Select employee"],...selections(employees,e=>employeeChoiceLabel(e,c))]],["hr_staff_id","Confirm exact HR Staff ID or AA ID","text"],["device_id","Scanner","select",[["","Select scanner"],...selections(devices,d=>scannerName(d.label))]],["pin","Exact scanner PIN (preserve leading zeros)","text"],["evidence_reference","GAZ verification reference (no biometric data)","text"]],async v=>{
  if(!v.employee_id||!v.device_id)throw Error("Select an employee and scanner.");
  const e=employees.find(x=>String(x.id)===v.employee_id);
  const official=String(officialMeta(e,c)?.hr_staff_id||"");
  const typed=v.hr_staff_id.trim().replace(/^AA-/i,"");
  if(typed!==official)throw Error("HR Staff ID does not match the selected employee.");
  if(v.evidence_reference.trim().length<8)throw Error("Provide a meaningful GAZ verification reference.");
  const device=devices.find(x=>String(x.id)===v.device_id);
  if(!confirm("Confirm current scanner PIN "+v.pin+" on "+scannerName(device.label)+" belongs to "+employeeChoiceLabel(e,c)+"? This will not rewrite historical attendance."))throw Error("Mapping not saved.");
  await api("identity-review/link","POST",{...v,confirmed:true});
 },"Save verified mapping");
 p.append(f);return p;
}
function jumpToVerifiedMapping(employeeId){
 const panel=document.getElementById("verified-mapping");
 if(!panel)return;
 const select=panel.querySelector('select[name="employee_id"]');
 if(select)select.value=String(employeeId);
 panel.scrollIntoView({behavior:"smooth",block:"start"});
}
function identityReviewView(raw,c){
 const rows=identityRows(raw,c).map(r=>({...r,aa_staff_id:linkedAaId(r,c)})),pending=rows.filter(r=>r.flags.length);
 const p=panel("Employee identity reconciliation","Review current scanner names against HR records. PINs are specific to each scanner; current names do not establish historical ownership.");
 p.append(metricCards([["Scanner PIN profiles",rows.length,"All available registered or observed PINs"],["Unlinked PINs",rows.filter(r=>!r.employee_id).length,"Registration or mapping needed"],["Unassociated records",rows.reduce((n,r)=>n+Number(r.unassociated||0),0).toLocaleString(),"Historical processing pending"],["Profiles requiring review",pending.length,"Identity or HR information incomplete"]]));
 const controls=N("div",undefined,"table-tools"),station=N("select"),mode=N("select"),search=N("input"),results=N("div");
 option(station,"","All scanners");for(const d of c.devices)option(station,d.serial_number,scannerName(d.label));
 option(mode,"pending","Needs review");option(mode,"all","All profiles");option(mode,"unlinked","Unlinked PIN");option(mode,"missing","Missing employee name");option(mode,"history","Historical association pending");
 search.type="search";search.className="search-input";search.placeholder="Search name, staff ID or PIN";
 const filtered=()=>rows.filter(r=>(!station.value||r.serial_number===station.value)&&(mode.value==="all"||(mode.value==="pending"?r.flags.length:mode.value==="unlinked"?!r.employee_id:mode.value==="missing"?r.flags.includes("Missing employee name"):Number(r.unassociated)>0||Number(r.conflicting)>0))&&[...attendanceIdentityTerms(r,c),r.observed_name,r.station].some(v=>String(v??"").toLowerCase().includes(search.value.trim().toLowerCase())));
 function refresh(){const view=filtered();results.replaceChildren(N("p",view.length+" scanner profiles","result-count"),table(view,[["device","Scanner"],["device_pin","PIN"],["observed_name","Scanner name (unverified)",r=>readableName(r.observed_name)],["aa_staff_id","Staff ID",r=>linkedAaId(r,c)],["full_name","HR profile",r=>r.employee_id?readableName(r.full_name):"Scanner mapping pending"],["punches","Records"],["unassociated","Unassociated"],["last_seen","Latest scan",r=>fmtDate(r.last_seen)],["flags","Review reasons",r=>r.flags.join("; ")||"No listed issues"]]))}
 controls.append(station,mode,search,button("Export HR review CSV",()=>{const u=URL.createObjectURL(new Blob([identityCsv(filtered())],{type:"text/csv;charset=utf-8"})),a=N("a");a.href=u;a.download="GAZ-identity-review.csv";a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}));
 station.onchange=mode.onchange=search.oninput=refresh;p.append(controls,results,N("p","Export contains confidential staff data. Share only with authorized HR reviewers. Confirm actual employee IDs, employment status and PIN ownership dates before linking records."),button("Open employee registration and CSV onboarding",()=>select("employees")));refresh();return p;
}

const empCols=[["aa_staff_id","Staff ID",r=>aaIdText(r,appState.catalog)],["full_name","Employee",r=>button(readableName(r.full_name),()=>profile(r.id),"subtle")],["branch_name","Assigned station",r=>stationName(r.branch_name)],["hr_station","HR station",r=>officialMeta(r,appState.catalog)?.hr_station||"Not supplied"],["department_name","HR department",r=>officialMeta(r,appState.catalog)?.hr_department||r.department_name||"Not supplied"],["job_title","Position",r=>officialMeta(r,appState.catalog)?.job_title||"—"],["declared_shift","HR shift",r=>officialMeta(r,appState.catalog)?.declared_shift||"Not supplied"],["id","Scanner registrations",r=>scanLocations(r.id)],["active","HR status",r=>N("span",r.active?"Active":"Archived / review","status"+(r.active?" active":""))]];
const CONTACT_WINDOW_MS=20*60*1000;
function contactStatus(d,now=Date.now()){
 if(!d.enabled)return "Disabled";
 if(!d.last_seen_at)return "No contact recorded";
 const t=Date.parse(d.last_seen_at);
 if(!Number.isFinite(t)||t>now+60000)return "Timestamp needs review";
 return now-t<=CONTACT_WINDOW_MS?"Recent contact":"Contact stale";
}
const contactCols=[["label","Scanner"],["serial_number","Serial"],["last_seen_at","Last backend contact (EAT)",r=>fmtDate(r.last_seen_at)],["contact","Contact status",r=>contactStatus(r)]];
function contactPanel(devices){
 const p=panel("Scanner synchronization health","Backend contact within 20 minutes is considered recent. Contact alone does not verify a complete snapshot or attendance coverage.");
 p.append(metricCards([["Recent contact",devices.filter(d=>contactStatus(d)==="Recent contact").length,"Not a physical online check"],["Contact stale",devices.filter(d=>contactStatus(d)==="Contact stale").length,"May be offline or delayed"],["No contact recorded",devices.filter(d=>contactStatus(d)==="No contact recorded").length,"No backend contact recorded"]]),table(devices,contactCols));return p;
}
const reviewCols=[["occurred_at","Time (EAT)",r=>fmtDate(r.occurred_at)],["aa_staff_id","Staff ID",r=>linkedAaId(r,appState.catalog)],["full_name","Employee",r=>r.full_name||"Unmapped employee"],["device_pin","Scanner PIN"],["branch","Station"],["device","Scanner"],["punch_code","Raw punch code"],["verify_code","Raw verification code"],["interpretation","Source interpretation",r=>r.source_interpretation||r.interpretation],["processing_status","Source status",r=>r.source_processing_status||r.processing_status]];
const punchCols=[["occurred_at","Time (EAT)",r=>fmtDate(r.occurred_at)],["aa_staff_id","Staff ID",r=>linkedAaId(r,appState.catalog)],["device_pin","Scanner ID",r=>scannerRef(r.serial_number,r.device_pin)],["full_name","Employee",r=>{if(r.full_name){const n=N("div",readableName(r.full_name));if(attendanceRosterStatus(r,appState.catalog)==="archived")n.append(N("small","Archived / not on active roster","cell-note"));return n}const o=r.scanner_registration||observedProfile(r);const n=N("div",o?readableName(o.name):"Identity pending");if(o)n.append(N("small","Current scanner name","cell-note"));return n}],["branch","Station"],["device","Scanner"],["interpretation","Event",r=>{const v=r.scanner_event||r.interpretation,n=N("div");n.append(N("span",eventName(v),"event-pill "+(v==="check_in"?"in":v==="check_out"?"out":"neutral")));if(r.scanner_event)n.append(N("small","By scanner PIN","cell-note"));return n}],["processing_status","Status",r=>{const n=N("div"),status=eventStatus(r);n.append(N("span",status,"event-pill "+(status==="Recorded"||status==="Scanner registered"?"in":"neutral")));if(r.scanner_registration)n.append(N("small","HR link pending","cell-note"));return n}]];
const rosterCols=[["work_date","Work date"],["aa_staff_id","Staff ID",r=>linkedAaId(r,appState.catalog)],["full_name","Employee"],["branch","Station"],["department","Department"],["shift","Shift"],["starts_at","Start"],["ends_at","End"]];
const sheetCols=[["work_date","Shift date"],["aa_staff_id","Staff ID",r=>linkedAaId(r,appState.catalog)],["full_name","Employee"],["shift","Shift"],["first_in","Time in",r=>fmtDate(r.first_in)],["last_out","Time out",r=>fmtDate(r.last_out)],["elapsed_seconds","Elapsed hours",r=>r.elapsed_seconds==null?"?":(r.elapsed_seconds/3600).toFixed(2)],["late_seconds","Late (min)",r=>r.late_seconds===null?"—":Math.round(r.late_seconds/60)],["status","Review status"]];
async function download(fmt,kind="punches",extra={}){const r=await api("reports/"+fmt+"?"+params({...extra,kind}));const blob=await r.blob(),url=URL.createObjectURL(blob),a=N("a");a.href=url;a.download="GAZ-"+kind+"-"+$("start").value+"-"+$("end").value+"."+fmt;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)}
async function downloadManagement(fmt,extra={}){
 const query=params(extra);if(extra.employee){query.delete("branch");query.delete("department")}const r=await api("monthly-report/preview/"+fmt+"?"+query),blob=await r.blob(),url=URL.createObjectURL(blob),a=N("a");a.href=url;a.download="GAZ-attendance-"+$("start").value+"-"+$("end").value+"."+fmt;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)
}
function reportButtons(kind,extra={}){const a=N("div",undefined,"actions");a.append(button("Download CSV",()=>download("csv",kind,extra)),button("Download PDF",()=>download("pdf",kind,extra),"primary"));return a}
function bulkShiftMembers(c,group,branch){return c.employees.filter(e=>e.active&&(!group||officialMeta(e,c)?.declared_shift===group)&&(!branch||String(e.branch_id)===String(branch)));}
function bulkShiftPanel(c){
 const p=panel("Bulk shift scheduling","Select verified working days and a timed shift. Preview before saving. Existing schedules are never silently replaced.");
 if(!c.shifts.length){p.append(empty("Create an HR-confirmed timed shift template first."));return p;}
 const group=N("select"),branch=N("select"),shift=N("select"),start=N("input"),end=N("input"),members=N("div"),week=N("div",undefined,"actions"),result=N("div"),controls=N("div",undefined,"form");
 option(group,"","All HR shift classifications");for(const v of [...new Set(c.employees.filter(e=>e.active).map(e=>officialMeta(e,c)?.declared_shift).filter(Boolean))].sort())option(group,v,v);
 option(branch,"","All stations");for(const v of c.branches)option(branch,v.id,stationName(v.name));
 option(shift,"","Select verified shift");for(const v of c.shifts)option(shift,v.id,v.name+" · "+v.starts_at+"–"+v.ends_at+" EAT");
 start.type=end.type="date";start.value=end.value=iso(today);
 for(const [name,input] of [["HR shift classification",group],["Station",branch],["Timed shift",shift],["First work date",start],["Last work date",end]]){const l=N("label",name);l.append(input);controls.append(l);}
 const days=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"].map((name,i)=>{const l=N("label",name),input=N("input");input.type="checkbox";input.value=String(i);l.prepend(input);week.append(l);return input;});
 let checks=[],revision=0;
 function invalidate(){revision++;result.replaceChildren();}
 function refreshMembers(){invalidate();checks=[];const list=N("div",undefined,"bulk-shift-members");for(const e of bulkShiftMembers(c,group.value,branch.value)){const l=N("label"),input=N("input");input.type="checkbox";input.value=e.id;input.onchange=invalidate;l.append(input,N("span",employeeChoiceLabel(e,c)+" · "+stationName(e.branch_name)));list.append(l);checks.push(input);}
 members.replaceChildren(N("p",checks.length+" eligible active employees. Select the actual employees scheduled to work."),button("Select all displayed",()=>{checks.forEach(x=>x.checked=true);invalidate();}),button("Clear selection",()=>{checks.forEach(x=>x.checked=false);invalidate();}),list);}
 group.onchange=branch.onchange=refreshMembers;shift.onchange=start.onchange=end.onchange=invalidate;for(const d of days)d.onchange=invalidate;
 const preview=button("Preview schedule",async()=>{
  invalidate();const ticket=revision;
  const payload={employee_ids:checks.filter(x=>x.checked).map(x=>x.value),shift_id:shift.value,start:start.value,end:end.value,weekdays:days.filter(x=>x.checked).map(x=>Number(x.value))};
  if(!payload.employee_ids.length||!payload.shift_id||!payload.start||!payload.end||!payload.weekdays.length)throw Error("Select employees, a verified shift, dates and working days.");
  const v=await (await api("assignments/bulk","POST",payload)).json();if(ticket!==revision)return;
  const review=panel("Schedule preview",v.shift+" · "+v.starts_at+"–"+v.ends_at+" EAT · "+v.grace_minutes+" minute grace");
  review.append(metricCards([["Employees",v.employees],["Work dates",v.work_dates],["New assignments",v.new],["Already scheduled",v.existing],["Conflicts",v.conflict]]),N("p","Dates: "+v.dates.join(", ")));
  if(v.conflict)review.append(table(v.conflicts,[["employee_id","Employee",r=>{const e=c.employees.find(x=>String(x.id)===String(r.employee_id));return e?employeeChoiceLabel(e,c):"Unavailable";}],["work_date","Conflict date"]]),N("p","Resolve conflicting assignments before saving. Nothing has been changed."));
  else if(v.new)review.append(button("Confirm and save "+v.new+" assignments",async()=>{
   if(ticket!==revision)return;
   if(!confirm("Confirm these are GAZ-approved working dates and hours for all "+v.employees+" selected employees?"))return;
   const saved=await (await api("assignments/bulk","POST",{...payload,preview_token:v.preview_token})).json();await load(true);$("notice").textContent=saved.created+" shift assignments saved.";
  },"primary"));else review.append(N("p","All selected assignments already exist. No changes required."));
  result.replaceChildren(review);
 },"primary");
 p.append(controls,N("p","Working weekdays (none selected by default)"),week,members,preview,result);refreshMembers();return p;
}
function select(page){appState.page=page;appState.employee=null;appState.scope=null;appState.epoch++;window.scrollTo(0,0);for(const b of $("nav").children){b.classList.toggle("active",b.dataset.page===page);b.setAttribute("aria-current",b.dataset.page===page?"page":"false")}document.body.classList.remove("nav-open");$("content").replaceChildren();const p=pages.find(x=>x[0]===page);$("title").textContent=p[1];$("subtitle").textContent=p[3];$("crumb").textContent="GAZ / "+p[1].toUpperCase();$("filters").hidden=!["overview","attendance","analytics","reports","shifts","timesheets","stations","departments","compliance"].includes(page);load()}
function profile(id){appState.page="employees";appState.employee=id;appState.epoch++;window.scrollTo(0,0);$("title").textContent="Employee profile";$("subtitle").textContent="Attendance history and assigned shifts";$("filters").hidden=false;load()}
function scopeMembers(c,scope){return c.employees.filter(e=>e.active&&String(e[scope.kind==="station"?"branch_id":"department_id"])===String(scope.id));}
function scopeParams(scope){return new URLSearchParams({start:$("start").value,end:$("end").value,member_scope:"true",[scope.kind==="station"?"branch":"department"]:scope.id});}
function openScope(kind,row){appState.scope={kind,id:row.id,name:row.name};appState.employee=null;appState.epoch++;$("title").textContent=row.name+" · Attendance reports";$("subtitle").textContent="Reports for current "+kind+" members only";$("branch").value="";$("department").value="";load();}
function scopeReportLink(fmt,scope){return api("reports/"+fmt+"?"+scopeParams(scope));}
async function saveResponse(response,name){const blob=await response.blob(),url=URL.createObjectURL(blob),a=N("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);}
function printCurrent(){window.print();}
function countBy(rows,key){const counts={};for(const r of rows){const k=String(key(r)||"Unknown");counts[k]=(counts[k]||0)+1;}return counts;}
function pieChart(counts){
 const entries=Object.entries(counts||{}).filter(([,n])=>Number(n)>0),total=entries.reduce((s,[,n])=>s+Number(n),0);
 if(!total)return empty("No data available for this selection.");
 const colors=["#292b83","#ee8b24","#167d76","#4879b7","#8058b2","#bd5467","#73839a","#b1a138"],wrap=N("div",undefined,"pie-layout"),chart=N("div",undefined,"pie-ring"),legend=N("div",undefined,"pie-legend");
 let angle=0;const stops=[];entries.forEach(([label,n],i)=>{const end=angle+100*Number(n)/total,color=colors[i%colors.length];stops.push(color+" "+angle+"% "+end+"%");angle=end;const row=N("div",undefined,"pie-key"),dot=N("span",undefined,"pie-dot");dot.style.background=color;row.append(dot,N("span",label),N("strong",n+" ("+(100*n/total).toFixed(1)+"%)"));legend.append(row);});
 chart.style.background="conic-gradient("+stops.join(",")+")";chart.setAttribute("role","img");chart.setAttribute("aria-label",entries.map(([k,v])=>k+": "+v).join("; "));chart.append(N("strong",total.toLocaleString()));wrap.append(chart,legend);return wrap;
}
async function scopedReport(c,scope){
 const f=document.createDocumentFragment(),members=scopeMembers(c,scope),rows=await data("attendance?"+scopeParams(scope)),byId=new Map();
 for(const row of rows){const key=String(row.employee_id);if(!byId.has(key))byId.set(key,[]);byId.get(key).push(row);}
 const p=panel(scope.name+" · member attendance report","Current assigned employees only. Actual scanner location remains visible even when they scan elsewhere.");
 p.append(button("Back to "+(scope.kind==="station"?"stations":"departments"),()=>select(scope.kind==="station"?"stations":"departments")),metricCards([["Active members",members.length],["Members with linked scans",members.filter(e=>byId.has(String(e.id))).length],["Recorded transactions",rows.length],["Members without linked scans",members.filter(e=>!byId.has(String(e.id))).length,"Not proof of absence"]]));
 const tools=N("div",undefined,"actions");for(const fmt of ["pdf","csv"])tools.append(button("Download transactions "+fmt.toUpperCase(),async()=>saveResponse(await scopeReportLink(fmt,scope),"GAZ-"+scope.name.replace(/[^a-z0-9]+/gi,"-")+"."+fmt)));tools.append(button("Print member report",printCurrent,"primary"));p.append(tools);
 const summary=members.map(e=>({...e,scans:(byId.get(String(e.id))||[]).length}));
 p.append(table(summary,[["id","Staff ID",e=>aaIdText(e,c)],["full_name","Employee"],["department_name","Assigned department"],["branch_name","Assigned station"],["scans","Linked scans"],["id","Individual report",e=>button("PDF",async()=>downloadManagement("pdf",{employee:e.id}))]]));f.append(p);
 const transactions=panel("Member attendance transactions","The records below belong only to current members of this selection.");transactions.append(table(rows,punchCols));f.append(transactions);return f;
}
function employeeSearch(q){return rosterDirectoryRows(appState.catalog,"current",q)}
async function render(page,c){
 const fragment=document.createDocumentFragment();
 const add=(...ns)=>fragment.append(...ns);
 if((page==="stations"||page==="departments")&&appState.scope){return await scopedReport(c,appState.scope);}else if(page==="overview"){
   const active=c.employees.filter(e=>e.active),linked=new Set((c.scanner_links||[]).map(x=>String(x.employee_id))),hrCount=active.filter(e=>officialMeta(e,c)?.hr_staff_id).length;
   const results=await Promise.allSettled([data("analytics?"+new URLSearchParams({start:$("start").value,end:$("end").value})),data("compliance/notifications")]);const a=results[0].status==="fulfilled"?results[0].value:null,comp=results[1].status==="fulfilled"?results[1].value:null;
   const hero=N("section",undefined,"executive-hero"),copy=N("div");copy.append(N("div","GAZ / WORKFORCE INTELLIGENCE","hero-kicker"),N("h2","Operations command centre"),N("p","Company-wide status across employees, attendance, compliance, stations, devices and reports."));const stat=N("div",undefined,"hero-stat");stat.append(N("small","Active workforce"),N("strong",active.length),N("span","Current register"));hero.append(copy,stat);add(hero);
   add(metricCards([["Active staff",active.length,hrCount+" with verified HR IDs",()=>select("employees")],["Scanner-linked staff",active.filter(e=>linked.has(String(e.id))).length,"Current device identity mappings",()=>select("exceptions")],["Stations",c.branches.length,"Configured",()=>select("stations")],["Departments",c.departments.length,"Configured",()=>select("departments")],["Recorded transactions",a?.punches??"Unavailable","Selected period",()=>select("attendance")],["Scheduled shifts",a?.scheduled_assignments??"Unavailable","Actual dated assignments",()=>select("shifts")],["Compliance reviews",comp?.reviews?.pending??"Unavailable","Pending verification",()=>select("compliance")],["Warnings to approve",comp?.warnings_ready??"Unavailable","No automatic sending",()=>select("compliance")]]));
   const readiness=panel("Operational readiness","Resolve these items before using attendance to make payroll or disciplinary decisions.");
   readiness.append(table([{area:"HR identities",status:hrCount+" / "+active.length},{area:"Scanner links",status:active.filter(e=>linked.has(String(e.id))).length+" / "+active.length},{area:"Shift templates",status:c.shifts.length?String(c.shifts.length):"Not configured"},{area:"Scheduled assignments",status:a?.scheduled_assignments??"Unavailable"},{area:"Compliance reminders",status:comp?.scheduler?.enabled?"Enabled":comp?"Paused":"Unavailable"}],[["area","Area"],["status","Status"]]));add(readiness);
   const shortcuts=panel("Operations and reports","Open the relevant workflow directly.");for(const [page,label] of [["attendance","Live attendance"],["employees","Employees"],["stations","Station reports"],["departments","Department reports"],["analytics","Analytics"],["reports","Reports centre"],["compliance","Compliance"],["timesheets","Timesheets"],["shifts","Shifts and rosters"],["exceptions","Identity review"],["devices","Devices"],["audit","Audit and settings"]])shortcuts.append(button(label,()=>select(page)));add(shortcuts);add(contactPanel(c.devices));
   const station=panel("Workforce by assigned station","Current active headcount");station.append(bars(countBy(active,e=>stationName(e.branch_name))));add(station);
 }else if(page==="analytics"){
   const a=await data("analytics?"+params()),active=c.employees.filter(e=>e.active&&(!$("branch").value||e.branch_id===$("branch").value)&&(!$("department").value||e.department_id===$("department").value));
   add(metricCards([["Recorded transactions",a.punches,"Selected period"],["Linked employees observed",a.identified_employees,"Not a verified presence rate"],["Unresolved transactions",a.unresolved,"Review required"],["Scheduled assignments",a.scheduled_assignments,"Verified schedules only"]]));
   const charts=[["Daily transaction trend","Recorded scans by date",trendChart(a.by_day)],["Daily unique linked employees","Observed employees, not an attendance rate",trendChart(a.by_day_staff)],["Hourly activity","Recorded transactions, EAT",trendChart(a.by_hour,true)],["Weekday activity","Total scans by weekday",trendChart(a.by_weekday,true)],["Station activity","Actual scanner station",bars(Object.fromEntries(Object.entries(a.by_station||{}).map(([k,v])=>[stationName(k),v])),true)],["Device activity","Transactions by device",bars(a.by_device)],["Event classification","Clock-in/out and unresolved events",pieChart(Object.fromEntries(Object.entries(a.by_event||{}).map(([k,v])=>[k==="unresolved"?"Unresolved":eventName(k),v])))],["Identity association","Transactions linked to employee identities",pieChart(a.by_identity)],["Active workforce by department","Current operational assignment",pieChart(countBy(active,e=>e.department_name))],["Active workforce by station","Current operational assignment",pieChart(countBy(active,e=>stationName(e.branch_name)))],["HR shift classification","Declared shift labels, not timed schedules",bars(countBy(active,e=>officialMeta(e,c)?.declared_shift))],["Verification methods","Source device verification codes",bars(a.by_verification)]];
   for(let i=0;i<charts.length;i+=2){const col=N("div",undefined,"columns");for(const [title,desc,chart] of charts.slice(i,i+2)){const p=panel(title,desc);p.append(chart);col.append(p)}add(col);}
   const info=panel("Metric validity",a.notice);info.append(button("Print analytics",printCurrent),button("Open reports centre",()=>select("reports")));add(info);
 }else if(page==="attendance"){
   const rows=scannerAttendanceRows(await data("attendance?"+params()),c);const known=rows.filter(r=>attendanceRosterStatus(r,c)==="current"),pending=rows.length-known.length;
   add(metricCards([["Recorded activity",rows.length.toLocaleString(),"Selected date range"],["Current workforce scans",known.length.toLocaleString(),"Linked to active employee profiles"],["Employees observed",new Set(known.map(r=>r.employee_id)).size,"Not verified presence"],["Archived / review scans",pending.toLocaleString(),"Outside current linked workforce",()=>select("exceptions")]]));
   const p=panel("Attendance activity","First and latest distinct scans determine daily clock-in and clock-out. Scanner-only events are provisional, grouped by device PIN; HR links and historical ownership are reviewed separately. Today’s latest scan may change.");const tools=N("div",undefined,"table-tools"),search=N("input");search.type="search";search.placeholder="Search AA ID, HR ID, name or scanner";search.className="search-input";search.value=appState.attendanceQuery;const mode=N("select");option(mode,"current","Official active workforce");option(mode,"all","All captured activity");option(mode,"archived","Archived employee activity");option(mode,"scanner","Unlinked named scanner registrations");option(mode,"pending","Unlinked / review");mode.value=appState.attendanceMode;const results=N("div");const update=()=>{appState.attendanceQuery=search.value;appState.attendanceMode=mode.value;const q=search.value.trim().toLowerCase();const filtered=rows.filter(r=>(mode.value==="all"||(mode.value==="scanner"?!!r.scanner_registration:attendanceRosterStatus(r,c)===(mode.value==="pending"?"review":mode.value)))&&[...attendanceIdentityTerms(r,c),observedProfile(r)?.name,stationName(r.branch),scannerName(r.device)].some(x=>String(x||"").toLowerCase().includes(q)));results.replaceChildren(N("p",filtered.length.toLocaleString()+" matching transactions","result-count"),table(filtered,punchCols))};search.oninput=mode.onchange=update;tools.append(search,mode,reportButtons("punches"));p.append(tools,results);update();const stationCounts=N("div",undefined,"station-strip");for(const station of [...new Set(rows.map(r=>stationName(r.branch)))]){const n=rows.filter(r=>stationName(r.branch)===station).length;stationCounts.append(N("span",station+" / "+n.toLocaleString()+" scans"))}p.prepend(stationCounts);add(p)
 }else if(page==="employees"){
   if(appState.employee){
      const e=c.employees.find(e=>e.id===appState.employee);if(!e){add(empty("Employee no longer available."));return fragment}
      const [rows,roster]=await Promise.all([data("attendance?"+params({employee:e.id})),data("roster?"+params({employee:e.id}))]);
      const p=panel(readableName(e.full_name),"Staff ID: "+aaIdText(e,c)+" · "+stationName(e.branch_name)+" · "+(e.department_name||"Department not supplied"));p.append(button("Back to employees",()=>select("employees")),metricCards([["Recorded punches",rows.length,"Selected period"],["Scheduled shifts",roster.length,"Selected period"],["Status",e.active?"Active":"Archived / review"],["Department",e.department_name||"—"]]));p.append(N("p","Position: "+(officialMeta(e,c)?.job_title||"Not supplied")),N("p","Declared shift: "+(officialMeta(e,c)?.declared_shift||"Not supplied")),N("p","Scanner registrations: "+scanLocations(e.id)),button("Download employee attendance PDF",()=>downloadManagement("pdf",{employee:e.id}),"primary"));p.append(button(e.active?"Deactivate employee":"Activate employee",async()=>{if(!confirm("Confirm employee status change?"))return;await api("employees/"+e.id,"PATCH",{active:!e.active});await load(true)}));add(p);
      const hp=panel("HR system profile","Imported HR reference data. Operational station, internal ID and scanner registrations remain independent. Contact details are available to authorized HR administrators.");hp.append(table(hrProfileFields(e,c).map(([field,value])=>({field,value})),[["field","Field"],["value","Information"]]));add(hp);
      const h=panel("Attendance history","Identity association must be processed before punches appear here.");h.append(reportButtons("punches",{employee:e.id}),table(rows,punchCols));add(h);const sh=panel("Shift history");sh.append(table(roster,rosterCols));add(sh)
   }else{
      const p=panel("Official employee register",c.employees.filter(e=>e.active).length+" active employees · "+c.employees.filter(e=>!e.active).length+" archived or unconfirmed profiles retained separately");const search=N("input");search.type="search";search.className="search-input";search.placeholder="Search AA ID, HR ID, name, department or station";search.value=$("global-search").value;const mode=N("select");option(mode,"current","Official active employees");option(mode,"archived","Archived / unconfirmed profiles");option(mode,"all","All records");const results=N("div");const update=()=>results.replaceChildren(table(rosterDirectoryRows(c,mode.value,search.value),empCols));search.oninput=()=>{$("global-search").value=search.value;update()};mode.onchange=update;update();p.append(search,mode,results);add(p);const observed=panel("Scanner registration reference","Device records are not the official workforce list. Duplicate names and numeric placeholders require review before historical association.");const obs=(c.observed_rosters||[]).flatMap(x=>(x.metadata?.profiles||[]).map(o=>({...o,serial:x.serial_number,station:stationName(c.branches.find(b=>b.id===c.devices.find(d=>d.serial_number===x.serial_number)?.branch_id)?.name),observed:x.metadata.snapshot_date})));observed.append(table(obs,[["pin","Scanner PIN",r=>"PIN "+r.pin],["name","Registered name",r=>readableName(r.name)],["station","Scanner station"],["group","Observed group"],["observed","Snapshot date"]]));add(observed);
      add(singleEmployeeOnboarding(c));add(onboardingView(c))
   }
 }else if(page==="stations"||page==="departments"){
   const is=page==="stations",items=is?c.branches:c.departments,p=panel(is?"Station directory":"Department directory");
   const rows=items.map(x=>({...x,name:is?stationName(x.name):x.name,headcount:c.employees.filter(e=>e.active&&e[is?"branch_id":"department_id"]===x.id).length}));
   p.append(table(rows,[[ "name",is?"Station":"Department"],...(is?[["code","Code"]]:[]),["headcount","Active employees"],["id","Activity",r=>button("View report",()=>openScope(is?"station":"department",r))]]));add(p);
   if(!is){const missing=c.employees.filter(e=>e.active&&!e.department_id);p.append(N("p",missing.length+" active employees have no department supplied by HR. Their job titles are shown in the official employee register."));}const f=panel(is?"Add station":"Add department");f.append(form(is?[["name","Station name","text"],["code","Station code","text"]]:[["name","Department name","text"]],v=>api(is?"branches":"departments","POST",v),is?"Create station":"Create department"));add(f)
 }else if(page==="shifts"){
   const declarations=(c.employees||[]).filter(e=>e.active&&officialMeta(e,c)?.declared_shift).map(e=>({...e,declared_shift:officialMeta(e,c).declared_shift}));
   const declared=panel("HR-declared shift roster","Shift labels supplied by HR; start/end times and working dates are not supplied. These are not timed attendance schedules.");declared.append(metricCards([["Active employees",c.employees.filter(e=>e.active).length],["Shift label supplied",declarations.length],["Without shift label",c.employees.filter(e=>e.active).length-declarations.length]]),table(declarations,[["aa_staff_id","Staff ID",r=>aaIdText(r,c)],["full_name","Employee"],["branch_name","Station"],["declared_shift","Declared shift"]]));add(declared);
   const p=panel("Shift templates","Configure start/end times, grace periods and work dates only after GAZ confirms them.");p.append(table(c.shifts,[["name","Shift"],["starts_at","Start (EAT)"],["ends_at","End (EAT)"],["grace_minutes","Grace (minutes)"]]));p.append(form([["name","Shift name","text"],["starts_at","Start","time"],["ends_at","End","time"],["grace_minutes","Grace minutes","number"]],v=>api("shifts","POST",{...v,grace_minutes:Number(v.grace_minutes)}),"Create shift"));add(p);
   const a=panel("Assign employee shift","One assignment per work date; overlapping overnight shifts are rejected.");if(c.employees.some(x=>x.active)&&c.shifts.length)a.append(form([["employee_id","Employee","select",selections(c.employees.filter(x=>x.active),x=>employeeChoiceLabel(x,c))],["shift_id","Shift","select",selections(c.shifts,x=>x.name)],["work_date","Work date","date",null,iso(today)]],v=>api("assignments","POST",v),"Assign shift"));else a.append(empty("Create employees and shift templates first."));add(a);
   add(bulkShiftPanel(c));const roster=await data("roster?"+params());const r=panel("Shift roster");r.append(reportButtons("roster"),table(roster,rosterCols));add(r)
 }else if(page==="timesheets"){
   const rows=await data("timesheets?"+params());const p=panel("Daily attendance summaries","First scan is clock in; latest distinct scan is clock out. Historical records may include archived employees. Elapsed time includes breaks; missing scans are not proof of absence.");p.append(table(rows,sheetCols));add(p)
 }else if(page==="compliance"){
   add(await complianceView(c));
 }else if(page==="reports"){
     const management=panel("Attendance management report","Executive overview, employee performance, station & department analysis, and calendar matrix. Uses selected dates (up to 31 days). Historical reports retain archived employees and original scanner locations.");management.append(button("Download management PDF",()=>downloadManagement("pdf"),"primary"),button("Download management CSV",()=>downloadManagement("csv")));add(management);add(await monthlyReportView());
   const rows=await data("attendance?"+params());const p=panel("Attendance transaction report","GAZ-branded PDF or structured CSV. Uses selected filters.");p.append(reportButtons("punches"),table(rows,punchCols));add(p);const r=panel("Shift roster report","Assigned employees, department, station and shift times");r.append(reportButtons("roster"));add(r)
 }else if(page==="devices"){
   const p=panel("Registered attendance devices","Access-only devices are excluded from attendance integration.");p.append(table(c.devices,[["label","Device"],["model","Model"],["serial_number","Serial"],["enabled","Enabled"],["last_seen_at","Last observed",r=>fmtDate(r.last_seen_at)]]));add(p);add(contactPanel(c.devices));const r=panel("Synchronization and recovery","The collector retries unavailable gateways. Original device timestamps are retained.");r.append(N("p","A recent backend contact is not proof of complete attendance coverage. Unverified punch directions and missing employee identities require review before compliance decisions."));add(r)
 }else if(page==="exceptions"){
   const members=c.employees.filter(e=>e.active),mapped=new Set((c.scanner_links||[]).map(x=>String(x.employee_id)));
   const outstanding=members.filter(e=>!mapped.has(String(e.id)));
   const identity=panel("Active HR identities","HR IDs and physical scanner registrations are independent. A verified HR ID does not prove a device PIN belongs to that employee.");
   identity.append(metricCards([["Active HR IDs",members.filter(e=>officialMeta(e,c)?.hr_staff_id).length+"/"+members.length],["Scanner-linked employees",members.length-outstanding.length],["Scanner mapping pending",outstanding.length]]),table(outstanding,[["id","Staff ID",e=>aaIdText(e,c)],["full_name","Employee"],["branch_name","Assigned station"],["id","Registration",e=>button("Verify and link",()=>jumpToVerifiedMapping(e.id))]]));add(identity);
   add(identityReviewView(await data("identity-review"),c));
   const rows=await data("exceptions");const p=panel("Attendance review centre","Resolve identity and punch direction before using these records for compliance.");p.append(table(rows,[["device","Device"],["device_pin","PIN"],["punches","Records"],["latest","Latest",r=>fmtDate(r.latest)]]));add(p);
   const detail=panel("Transaction review detail","Original scanner PINs and source codes remain available for investigation.");detail.append(N("p","Open Live attendance to select a reporting period. Raw codes are retained in the source database."),button("Review selected attendance period",async()=>{const raw=await data("attendance?"+params());detail.append(table(raw.filter(r=>eventStatus(r)!=="Recorded"),reviewCols))}));add(detail);
   add(verifiedMappingPanel(c));
 }else if(page==="audit"){
   const integration=panel("GAZ HR integration","Proposed v1 interface. External connectivity requires GAZ's approved API contract and authorized service credentials.");
   try{const v=await data("hr-integration/status");integration.append(metricCards([["Configuration",v.configuration_ready?"Configured":"Disabled or incomplete"],["External connection",v.connection_verified?"Verified":"Not verified"],["Received changes (latest 100)",v.staged_changes.length]]),N("p",v.notice),table(v.staged_changes.map(x=>({...x.metadata,received_at:x.occurred_at})),[["hr_staff_id","GAZ HR ID"],["kind","Change type"],["status","Reported status"],["effective_date","Effective date"],["end_date","End date"],["received_at","Received",r=>fmtDate(r.received_at)]]));}catch(e){integration.append(N("p","Integration status unavailable: "+e.message));}add(integration);

   const p=panel("Access and security","Restricted to the verified AutoMinds Africa identity and GAZ membership.");p.append(N("p","Time zone: Africa/Kampala (EAT)"));add(p);const a=panel("Recent audit trail");a.append(table(await data("audit"),[["occurred_at","Date (EAT)",r=>fmtDate(r.occurred_at)],["action","Action"],["entity_type","Entity"],["entity_id","Reference"]]));add(a)
 }
 return fragment
}
async function load(reloadCatalog=false){if(!appState.ready)return;const ticket=++appState.epoch;appState.busy=true;$("error").textContent="";$("notice").textContent="Loading verified workspace data…";try{const c=reloadCatalog||!appState.catalog?await catalog():appState.catalog;const v=await render(appState.page,c);if(ticket!==appState.epoch)return;$("content").replaceChildren(v);$("notice").textContent="Data updated "+fmtDate(new Date())+" · Only actual authorized GAZ records are displayed. Unconfigured metrics remain unavailable."}catch(e){if(ticket===appState.epoch){$("content").replaceChildren(empty("Unable to load this view."));$("error").textContent=e.message;$("notice").textContent="Workspace data unavailable."}}finally{if(ticket===appState.epoch)appState.busy=false}}
let reminderTimer=null,reminderBusy=false;
function paintComplianceBadge(v){
 const badge=$("compliance-alert");if(!badge)return;
 const count=v.reviews.pending+v.warnings_ready+v.approved+v.uncertain;
 badge.textContent=count>99?"99+":String(count);badge.hidden=count===0;
 badge.title=count+" compliance actions outstanding";
}
async function refreshComplianceBadge(){
 if(!appState.ready||reminderBusy)return;
 reminderBusy=true;try{const v=await data("compliance/notifications");if(appState.ready)paintComplianceBadge(v)}catch(e){/* Keep existing status; next poll retries. */}finally{reminderBusy=false}
}
async function enter(){await api("session");appState.ready=true;clearInterval(reminderTimer);reminderTimer=setInterval(refreshComplianceBadge,60000);void refreshComplianceBadge();$("login").hidden=true;$("app").hidden=false;select("overview")}
$("google").onclick=async()=>{try{$("login-error").textContent="";await appState.auth.signIn.social({provider:"google",callbackURL:location.origin+"/workspace/"})}catch(e){$("login-error").textContent="Google sign-in could not start. Please try again."}};
$("logout").onclick=async()=>{appState.ready=false;clearInterval(reminderTimer);reminderTimer=null;if($("compliance-alert"))$("compliance-alert").hidden=true;appState.epoch++;appState.catalog=null;appState.employee=null;appState.attendanceQuery="";appState.attendanceMode="current";$("content").replaceChildren();$("app").hidden=true;$("login").hidden=false;$("global-search").value="";try{await appState.auth.signOut()}catch{$("login-error").textContent="Sign-out could not be confirmed. Close the browser and sign out from your identity provider."}};
$("refresh").onclick=()=>load(true);$("apply").onclick=()=>load();
$("menu").onclick=()=>{if(innerWidth<=760)document.body.classList.toggle("nav-open");else document.body.classList.toggle("side-hidden")};
$("global-search").addEventListener("keydown",e=>{if(e.key==="Enter")select("employees")});
setInterval(()=>{if(appState.ready&&appState.page==="attendance"&&!appState.busy&&!document.hidden&&!document.activeElement?.closest(".table-tools"))load()},15000);
setInterval(()=>{if(appState.ready&&["overview","analytics","devices"].includes(appState.page)&&!appState.busy&&!document.hidden)load(true)},60000);
(async()=>{
 const url=new URL(location.href),errorCode=url.searchParams.get("error");
 if(errorCode){url.searchParams.delete("error");history.replaceState(history.state,"",url.href);}
 try{
   const r=await fetch("/api/gaz/config",{cache:"no-store"});
   if(!r.ok)throw Error("Authentication service unavailable");
   const cfg=await r.json();
   if(!cfg.authUrl||typeof window.createGazAuth!=="function")throw Error("Authentication service unavailable");
   appState.auth=window.createGazAuth(cfg.authUrl);$("google").disabled=false;
   if(errorCode){$("login-error").textContent="Sign-in could not be completed. Please try again or contact your administrator.";return;}
   const session=await appState.auth.getSession();
   if(session?.error)throw Error("Session unavailable");
   if(session?.data?.user)await enter();
 }catch(e){
   if(e.status===401||e.status===403){
     try{await appState.auth?.signOut()}catch{}
     $("login-error").textContent="This account is not authorized to access this workspace.";
   }else{$("login-error").textContent="Sign-in is temporarily unavailable. Please try again.";}
 }
})();
