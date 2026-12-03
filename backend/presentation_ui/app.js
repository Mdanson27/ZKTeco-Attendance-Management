"use strict";
const $=id=>document.getElementById(id);
let key="",events=[],generation=0,busy=false;
for(const slot of document.querySelectorAll(".logo-slot"))slot.append($("brand").content.cloneNode(true));
for(let i=0;i<40;i++){const n=document.createElement("span");n.className="rainline";n.style.left=(i*2.6)+"%";n.style.animationDuration=(12+i%11)+"s";n.style.animationDelay=(-i*1.9)+"s";n.textContent=Array.from({length:42},()=>Math.random()>.5?"1":"0").join("\n");$("rain").append(n)}
function timeLabel(v){if(!v)return "Not yet contacted";return new Intl.DateTimeFormat("en-GB",{timeZone:"Africa/Kampala",dateStyle:"medium",timeStyle:"medium"}).format(new Date(v))}
async function api(path,body){const r=await fetch("/api/presentation/"+path,{method:body?"POST":"GET",headers:{"X-Presentation-Key":key,...(body?{"Content-Type":"application/json"}:{})},body:body?JSON.stringify(body):undefined,cache:"no-store"});if(!r.ok)throw Error(r.status===403?"Access key rejected.":r.status===503?"Database unavailable.":"Request failed: "+r.status);return r.json()}
function el(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n}
function table(target,rows,cols){const wrap=el("div"),t=el("table"),h=el("tr");wrap.className="scroll";cols.forEach(c=>h.append(el("th",c[1])));t.append(h);for(const r of rows){const tr=el("tr");cols.forEach(c=>{const td=el("td");const v=r[c[0]];if(c[0]==="punch_code"){const pill=el("span",v==="0"?"Check in":v==="1"?"Check out":"Unresolved");pill.className="punch"+(v==="1"?" out":"");td.append(pill)}else td.textContent=c[0].endsWith("_at")?timeLabel(v):String(v??"—");tr.append(td)});t.append(tr)}wrap.append(t);$(target).replaceChildren(wrap)}
async function refresh(){const g=generation;const data=await api("state");if(g!==generation)return;events=data.events;const metrics=$("metrics");metrics.replaceChildren();for(const [label,v] of [["Reference scanners",data.devices.length],["Pilot locations",new Set(data.devices.map(d=>d.branch)).size],["Recent synthetic punches",events.length],["Cloud database","Connected"]]){const n=el("div",label);n.className="metric";n.append(el("strong",String(v)));metrics.append(n)}table("devices",data.devices,[["branch","Branch"],["label","Scanner"],["last_seen_at","Last test contact (EAT)"]]);table("events",events,[["occurred_at","Time (EAT)"],["full_name","Employee"],["branch","Branch"],["punch_code","Punch code"]]);$("status").textContent="Cloud database refreshed · "+new Date().toLocaleTimeString()}
async function run(action){if(busy)return;busy=true;$("error").textContent="";$("login-error").textContent="";for(const id of ["in","out","refresh","enter"])$(id).disabled=true;try{await action()}catch(e){($("login").hidden?$("error"):$("login-error")).textContent=e.message}finally{busy=false;for(const id of ["in","out","refresh","enter"])$(id).disabled=false}}
$("form").onsubmit=e=>{e.preventDefault();run(async()=>{key=$("key").value;$("key").value="";generation++;await refresh();$("login").hidden=true;$("dashboard").hidden=false;$("rain").hidden=true;navigate()})};
$("logout").onclick=()=>{generation++;key="";events=[];$("dashboard").hidden=true;$("login").hidden=false;$("rain").hidden=false;$("physical-status").textContent="Waiting for bridge report.";$("physical-received").textContent="—";$("physical-changed").textContent="—";for(const id of ["metrics","devices","events","physical-metrics"])$(id).replaceChildren()};
for(const direction of ["in","out"])$(direction).onclick=()=>run(async()=>{const g=generation;const r=await api("scan",{device:$("device").value,direction});if(g!==generation)return;await refresh();$("status").textContent="Server acknowledged: "+r.acknowledgement+" · synthetic transaction"});
$("refresh").onclick=()=>run(refresh);
$("export").onclick=()=>{const cols=["occurred_at","full_name","branch","punch_code"];const csv=[cols.join(","),...events.map(r=>cols.map(c=>'"'+String(r[c]??"").replaceAll('"','""')+'"').join(","))].join("\n");const url=URL.createObjectURL(new Blob([csv],{type:"text/csv"}));const a=el("a");a.href=url;a.download="synthetic-attendance.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
setInterval(()=>{if(!$("dashboard").hidden&&!document.hidden)run(refresh)},15000);

const views={physical:["Live physical scanner","Live physical scanner","Actual device counts via the authorized laptop bridge."],overview:["Overview","Silver Springs attendance pilot","Centralized attendance operations and device visibility."],terminal:["Attendance terminal","Attendance terminal","Submit and verify synthetic cloud attendance transactions."],hardware:["Biometric device","Biometric device","Reference hardware details and secure network readiness."],records:["Attendance records","Attendance records","Review stored synthetic punches in East African Time."],hr:["HR workspace","HR workspace","Separate authenticated workforce management environment."]};
function navigate(){
 const requested=location.hash.slice(1),view=Object.hasOwn(views,requested)?requested:"overview";
 for(const p of document.querySelectorAll("[data-page]"))p.hidden=p.dataset.page!==view;
 for(const a of document.querySelectorAll("[data-view]")){const active=a.dataset.view===view;a.classList.toggle("active",active);if(active)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current")}
 const [label,title,description]=views[view];$("breadcrumb").textContent="Silver Springs / "+label;$("page-title").textContent=title;$("page-description").textContent=description;window.scrollTo(0,0);if(view==="physical"&&!$("dashboard").hidden)refreshPhysical();
}
window.addEventListener("hashchange",navigate);
navigate();

let physicalBusy=false;
async function refreshPhysical(){
 if(physicalBusy||!key||$("dashboard").hidden||location.hash!=="#physical")return;
 physicalBusy=true;const g=generation;
 try{
 const {observation:o}=await api("physical");
 if(g!==generation)return;
 const target=$("physical-metrics");target.replaceChildren();
 if(!o){$("physical-status").textContent="Waiting for the first verified laptop bridge report.";$("physical-received").textContent="—";$("physical-changed").textContent="—";return}
 const delta=o.previous_punches==null?null:o.stored_punches-o.previous_punches;
 const age=Number(o.age_seconds);
 $("physical-status").textContent=age>25?"Bridge report stale — verify laptop and VPN.":delta>0?"New recorded punches observed: +"+delta+" · Bridge reporting.":delta<0?"Device count decreased — investigate before further processing.":"Bridge reporting · Actual scanner counts.";
 for(const [label,value] of [["Actual stored punches",o.stored_punches],["Registered device users",o.registered_users],["Most recent count change",delta===null?"Baseline":delta>0?"+"+delta:delta],["Bridge status",age>25?"Stale":"Reporting"]]){
 const n=el("div",label);n.className="metric";n.append(el("strong",String(value)));target.append(n)}
 $("physical-received").textContent=timeLabel(o.observed_at);$("physical-changed").textContent=o.last_change_at?timeLabel(o.last_change_at):"No change observed yet";
 }catch(e){if(g===generation)$("physical-status").textContent="Unable to refresh physical observations. Last displayed values may be stale."}
 finally{physicalBusy=false}
}
setInterval(()=>{if(!document.hidden)refreshPhysical()},3000);
