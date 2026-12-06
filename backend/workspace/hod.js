"use strict";
const $=id=>document.getElementById(id),n=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e};
let auth;
async function request(path,body){
 const session=await auth.getSession();
 const token=session?.data?.session?.token;
 if(session?.error)throw Error("Sign in required");
 if(typeof token!=="string")throw Error("Sign in required");
 const r=await fetch("/api/gaz/compliance/hod"+path,{method:body?"POST":"GET",headers:{Authorization:"Bearer "+token,...(body?{"Content-Type":"application/json"}:{})},body:body?JSON.stringify(body):undefined,cache:"no-store"});
 const j=await r.json();if(!r.ok)throw Error(typeof j.detail==="string"?j.detail:"Request failed");return j;
}
async function load(){
 $("records").replaceChildren();
 try{
 const rows=await request("");$("status").textContent=rows.length+" attendance exceptions in your authorized departments.";
 $("signin").hidden=true;$("signout").hidden=false;$("refresh").hidden=false;
 if(!rows.length){$("records").append(n("p","No attendance exceptions to review."));return}
 const wrap=n("div");wrap.className="table-wrap";const t=n("table"),head=n("tr");
 for(const x of ["Employee","Date","Type","Evidence","Status","Explanation","Review"])head.append(n("th",x));t.append(head);
 for(const r of rows){const tr=n("tr");for(const x of [r.full_name,r.work_date,r.kind,r.evidence,r.status,r.reason||""])tr.append(n("td",x));
 const a=n("td");if(!r.locked&&r.status!=="withdrawn")for(const [s,l] of [["excused","Excuse"],["unexcused","Confirm unexcused"],["pending","Defer"]]){
 const b=n("button",l);b.className="secondary";b.onclick=async()=>{const reason=prompt(s==="unexcused"?"Confirm roster, coverage, leave and no valid excuse. Record verification:":"Record explanation:",r.reason||"");if(!reason?.trim())return;b.disabled=true;try{await request("/review/"+r.assignment_id+"/"+r.kind,{status:s,reason});await load()}catch(e){$("status").textContent=e.message}finally{b.disabled=false}};a.append(b);
 }else a.textContent="Locked / withdrawn";tr.append(a);t.append(tr)}
 wrap.append(t);$("records").append(wrap);
 }catch(e){$("status").textContent=e.message;$("signin").hidden=false;$("signout").hidden=false}
}
$("signin").onclick=async()=>{try{await auth.signIn.social({provider:"google",callbackURL:location.origin+"/workspace/hod.html"})}catch(e){$("status").textContent=e.message}};
$("signout").onclick=async()=>{try{await auth.signOut()}finally{location.reload()}};
$("refresh").onclick=load;
(async()=>{try{const r=await fetch("/api/gaz/config",{cache:"no-store"}),c=await r.json();if(!c.authUrl)throw Error("Authentication not configured");auth=window.createGazAuth(c.authUrl);$("signin").disabled=false;if((await auth.getSession())?.data?.user)await load()}catch(e){$("status").textContent=e.message}})();
