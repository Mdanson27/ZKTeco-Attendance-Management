"use strict";
const $=id=>document.getElementById(id),n=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e};
let auth,reminderTimer=null,reminderBusy=false,authorized=false;
async function refreshReminder(){
 if(!authorized||reminderBusy)return;
 reminderBusy=true;try{const a=await request("/notifications");if(!authorized)return;const box=$("reminder");box.hidden=false;box.textContent=a.pending===0?"No outstanding departmental reviews.":a.pending+" pending review(s), "+a.overdue+" overdue."+(a.oldest?" Oldest attendance date: "+a.oldest+".":"")+" Please record explanations before HR approves any warning.";}catch(e){if(e.status===401||e.status===403){authorized=false;clearInterval(reminderTimer);reminderTimer=null;$("records").replaceChildren();$("status").textContent="Department access is no longer available.";$("refresh").hidden=true;$("signin").hidden=false;$("reminder").hidden=true;return}if(authorized){$("reminder").hidden=false;$("reminder").textContent="Reminder status unavailable; refresh to try again.";}}finally{reminderBusy=false}
}
async function request(path,body){
 const session=await auth.getSession();
 const token=session?.data?.session?.token;
 if(session?.error)throw Error("Sign in required");
 if(typeof token!=="string")throw Error("Sign in required");
 const r=await fetch("/api/gaz/compliance/hod"+path,{method:body?"POST":"GET",headers:{Authorization:"Bearer "+token,...(body?{"Content-Type":"application/json"}:{})},body:body?JSON.stringify(body):undefined,cache:"no-store"});
 const j=await r.json();if(!r.ok){const e=Error(typeof j.detail==="string"?j.detail:"Request failed");e.status=r.status;throw e}return j;
}
async function load(){
 $("records").replaceChildren();
 try{
 const rows=await request("");authorized=true;if(!reminderTimer)reminderTimer=setInterval(refreshReminder,60000);void refreshReminder();$("status").textContent=rows.length+" attendance exceptions in your authorized departments.";
 $("signin").hidden=true;$("signout").hidden=false;$("refresh").hidden=false;
 if(!rows.length){$("records").append(n("p","No attendance exceptions to review."));return}
 const wrap=n("div");wrap.className="table-wrap";const t=n("table"),head=n("tr");
 for(const x of ["Employee","Date","Type","Evidence","Status","Explanation","Review"])head.append(n("th",x));t.append(head);
 for(const r of rows){const tr=n("tr");for(const x of [r.full_name,r.work_date,r.kind,r.evidence,r.status,r.reason||""])tr.append(n("td",x));
 const a=n("td");if(!r.locked&&r.status!=="withdrawn")for(const [s,l] of [["excused","Excuse"],["unexcused","Confirm unexcused"],["pending","Defer"]]){
 const b=n("button",l);b.className="secondary";b.onclick=async()=>{const reason=prompt(s==="unexcused"?"Confirm roster, coverage, leave and no valid excuse. Record verification:":"Record explanation:",r.reason||"");if(!reason?.trim())return;b.disabled=true;try{await request("/review/"+r.assignment_id+"/"+r.kind,{status:s,reason});await load()}catch(e){$("status").textContent=e.message}finally{b.disabled=false}};a.append(b);
 }else a.textContent="Locked / withdrawn";tr.append(a);t.append(tr)}
 wrap.append(t);$("records").append(wrap);
 }catch(e){authorized=false;clearInterval(reminderTimer);reminderTimer=null;$("reminder").hidden=true;$("status").textContent=e.message;$("signin").hidden=false;$("signout").hidden=false}
}
$("signin").onclick=async()=>{try{await auth.signIn.social({provider:"google",callbackURL:location.origin+"/workspace/hod"})}catch(e){$("status").textContent=e.message}};
$("signout").onclick=async()=>{authorized=false;clearInterval(reminderTimer);$("reminder").hidden=true;try{await auth.signOut()}finally{location.reload()}};
$("refresh").onclick=load;
(async()=>{try{const r=await fetch("/api/gaz/config",{cache:"no-store"}),c=await r.json();if(!c.authUrl)throw Error("Authentication not configured");auth=window.createGazAuth(c.authUrl);$("signin").disabled=false;if((await auth.getSession())?.data?.user)await load()}catch(e){$("status").textContent=e.message}})();
