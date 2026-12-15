const UPSTREAM = "https://zkteco-attendance-management-production.up.railway.app";
const STATIC = new Set(["/workspace/","/workspace/index.html","/workspace/styles.css","/workspace/app.js","/workspace/auth.bundle.js","/workspace/gaz-logo.webp","/workspace/compliance.js","/workspace/onboarding.js","/workspace/monthly-report.js","/workspace/hod.html","/workspace/hod","/workspace/hod.js"]);
const API = /^\/api\/gaz\/(?:config|session|catalog|analytics|attendance|roster|timesheets|audit|exceptions|branches|departments|employees(?:\/[0-9a-fA-F-]{36})?|shifts|assignments|mappings|reports\/(?:csv|pdf))$/;
const COMPLIANCE_GET = /^\/api\/gaz\/compliance(?:\/hod)?(?:\/notifications)?$/;
const MONTHLY_GET = /^\/api\/gaz\/monthly-report\/(?:settings|preview\/(?:pdf|csv))$/;
const MONTHLY_SETTINGS = "/api/gaz/monthly-report/settings";
const ONBOARDING_POST = /^\/api\/gaz\/onboarding\/(?:preview|commit)$/;
const COMPLIANCE_POST = /^\/api\/gaz\/compliance\/(?:refresh|contact|hod-grant|hod-revoke|approve|(?:hod\/)?review\/[0-9a-fA-F-]{36}\/(?:late|absence)|(?:cancel|send)\/[0-9a-fA-F-]{36})$/;
function secure(headers){const h=new Headers(headers);h.set("Cache-Control","private, no-store, max-age=0");h.set("CDN-Cache-Control","no-store");h.set("X-Content-Type-Options","nosniff");h.set("Referrer-Policy","strict-origin-when-cross-origin");h.set("X-Frame-Options","DENY");h.set("X-Robots-Tag","noindex, nofollow");return h}
function error(status,detail){return new Response(JSON.stringify({detail}),{status,headers:secure({"Content-Type":"application/json"})})}
export default {async fetch(request,env){
 const url=new URL(request.url),p=url.pathname,method=request.method;
 if((p==="/"||p==="/workspace")&&(method==="GET"||method==="HEAD")) return new Response(null,{status:302,headers:secure({Location:"/workspace/"})});
 if(p==="/workspace/hod.html"&&["GET","HEAD"].includes(method))return new Response(null,{status:308,headers:secure({Location:"/workspace/hod"})});
 if(STATIC.has(p)&&["GET","HEAD"].includes(method)){const res=await env.ASSETS.fetch(request);const h=secure(res.headers);if(res.ok){if(p.endsWith(".js"))h.set("Content-Type","application/javascript; charset=utf-8");else if(p.endsWith(".css"))h.set("Content-Type","text/css; charset=utf-8");else if(p.endsWith(".html")||p.endsWith("/")||p==="/workspace/hod")h.set("Content-Type","text/html; charset=utf-8")}return new Response(res.body,{status:res.status,headers:h})}
 const identityGet=p==="/api/gaz/identity-review";
 if(identityGet&&method!=="GET")return error(405,"Method not allowed");
 const complianceGet=COMPLIANCE_GET.test(p)||p==="/api/gaz/compliance/diagnostics"||p==="/api/gaz/hr-integration/status",compliancePost=COMPLIANCE_POST.test(p)||ONBOARDING_POST.test(p)||p==="/api/gaz/assignments/bulk"||p==="/api/gaz/identity-review/link";
 const monthlyGet=MONTHLY_GET.test(p);
 if(monthlyGet&&method!=="GET"&&!(p===MONTHLY_SETTINGS&&method==="POST"))return error(405,"Method not allowed");
 if(!API.test(p)&&!complianceGet&&!compliancePost&&!monthlyGet&&!identityGet)return error(404,"Not found");
 if((complianceGet&&method!=="GET")||(compliancePost&&method!=="POST"))return error(405,"Method not allowed");
 if(!["GET","POST","PATCH"].includes(method)||p==="/api/gaz/config"&&method!=="GET")return error(405,"Method not allowed");
 if(request.headers.has("Origin")&&request.headers.get("Origin")!==url.origin)return error(403,"Cross-origin request denied");
 const headers=new Headers({Accept:request.headers.get("Accept")||"application/json"});
 const auth=request.headers.get("Authorization");
 if(p!=="/api/gaz/config"&&(!auth||!/^Bearer [^\s]+$/.test(auth)||auth.length>8192))return error(401,"Sign in required");
 if(auth&&p!=="/api/gaz/config")headers.set("Authorization",auth);
 if(method!=="GET"){if(!request.headers.get("Content-Type")?.toLowerCase().startsWith("application/json"))return error(415,"JSON required");headers.set("Content-Type","application/json");}
 try{
 const target=new URL(p+url.search,UPSTREAM);
 const res=await fetch(target.toString(),{method,headers,body:method==="GET"?undefined:request.body,redirect:"manual",cache:"no-store"});
 if(res.status>=300&&res.status<400)return error(502,"Unexpected upstream redirect");
 const out=new Headers();
 for(const name of ["Content-Type","Content-Disposition"])if(res.headers.has(name))out.set(name,res.headers.get(name));
 return new Response(res.body,{status:res.status,headers:secure(out)});
 }catch(e){console.error("GAZ upstream request failed",e.name, String(e.message).slice(0,160));return error(502,"Attendance service temporarily unavailable");}
}};