// ── Nexa AI  |  app.js  (full backend integration) ──────────────────────

const API = 'http://localhost:8000';

// ── TOAST ────────────────────────────────────────────────────────────────
(function(){ const el=document.createElement('div'); el.id='toast-container'; document.body.appendChild(el); })();
function toast(msg,type='info',duration=3000){
  const t=document.createElement('div'); t.className=`toast ${type}`; t.textContent=msg;
  document.getElementById('toast-container').appendChild(t);
  setTimeout(()=>{ t.style.opacity='0'; t.style.transform='translateY(-6px)'; t.style.transition='all .3s'; setTimeout(()=>t.remove(),300); },duration);
}

// ── TOKEN ─────────────────────────────────────────────────────────────────
function getToken(){ return sessionStorage.getItem('nexa_token')||''; }
function authHeader(){ return {'Authorization':'Bearer '+getToken(),'Content-Type':'application/json'}; }

// ── API HELPERS ───────────────────────────────────────────────────────────
async function apiGet(path){
  try{
    const r=await fetch(API+path,{headers:authHeader()});
    if(!r.ok) return null;
    return await r.json();
  }catch(e){ return null; }
}
async function apiPost(path,body){
  try{
    const r=await fetch(API+path,{method:'POST',headers:authHeader(),body:JSON.stringify(body)});
    const data=await r.json();
    if(!r.ok) throw new Error(data.detail||'Error');
    return {ok:true,data};
  }catch(e){ return {ok:false,error:e.message}; }
}
async function apiPut(path,body){
  try{
    const r=await fetch(API+path,{method:'PUT',headers:authHeader(),body:JSON.stringify(body)});
    const data=await r.json();
    if(!r.ok) throw new Error(data.detail||'Error');
    return {ok:true,data};
  }catch(e){ return {ok:false,error:e.message}; }
}
async function apiDelete(path){
  try{
    const r=await fetch(API+path,{method:'DELETE',headers:authHeader()});
    if(!r.ok) return {ok:false};
    return {ok:true};
  }catch(e){ return {ok:false}; }
}

// ── AUTH ──────────────────────────────────────────────────────────────────
async function authLogin(email,password){
  const res=await apiPost('/login',{email,password});
  if(!res.ok) return {ok:false,error:res.error};
  const {token,role,company_id,company}=res.data;
  sessionStorage.setItem('nexa_token',token);
  sessionStorage.setItem('nexa_role',role);
  sessionStorage.setItem('nexa_email',email);
  if(company_id) sessionStorage.setItem('nexa_company_id',company_id);
  if(company) sessionStorage.setItem('nexa_company',JSON.stringify(company));
  return {ok:true,role};
}
function authLogout(){
  const role = sessionStorage.getItem('nexa_role');
  apiPost('/logout',{});
  sessionStorage.clear();
  if (role === 'admin') {
    window.location.href='admin-login.html';
  } else {
    window.location.href='company-login.html';
  }
}
function requireAdmin(){
  if(sessionStorage.getItem('nexa_role')!=='admin') window.location.href='admin-login.html';
}
function requireCompany(){
  const r=sessionStorage.getItem('nexa_role');
  if(!r) window.location.href='company-login.html';
  if(r==='admin') window.location.href='admin.html';
}
function getCurrentCompany(){
  const raw=sessionStorage.getItem('nexa_company');
  return raw?JSON.parse(raw):null;
}

// ── LOCAL CACHE (fallback) ────────────────────────────────────────────────
function _lsGet(k,def){ try{ return JSON.parse(localStorage.getItem(k)||'null')||def; }catch(e){ return def; } }
function _lsSet(k,v){ localStorage.setItem(k,JSON.stringify(v)); }

// ── DATA LAYER (API-first, localStorage cache) ────────────────────────────
let _companies=null, _calls=null, _convs=null;

async function fetchCompanies(){
  const data=await apiGet('/companies');
  if(data){ _lsSet('nexa_companies',data); _companies=data; return data; }
  _companies=_lsGet('nexa_companies',[]);
  return _companies;
}
async function fetchCalls(){
  const data=await apiGet('/calls');
  if(data){ _lsSet('nexa_calls',data); _calls=data; return data; }
  _calls=_lsGet('nexa_calls',[]);
  return _calls;
}
async function fetchConversations(){
  const data=await apiGet('/conversations');
  if(data){ _lsSet('nexa_conversations',data); _convs=data; return data; }
  _convs=_lsGet('nexa_conversations',[]);
  return _convs;
}

// Sync reads (use after initApp)
function getCompanies(){ return _companies||_lsGet('nexa_companies',[]); }
function getCalls(){ return _calls||_lsGet('nexa_calls',[]); }
function getConversations(){ return _convs||_lsGet('nexa_conversations',[]); }

// ── MUTATIONS (call API then update cache) ────────────────────────────────
async function apiRegisterCompany(company){
  const res=await apiPost('/register',company);
  return res;
}

async function apiUpdateCompany(id,data){
  const res=await apiPut(`/companies/${id}`,data);
  if(res.ok){
    const cos=getCompanies();
    const i=cos.findIndex(c=>c.id===id);
    if(i>=0){ cos[i]={...cos[i],...data}; _companies=cos; _lsSet('nexa_companies',cos); }
  }
  return res;
}

async function apiDeleteCompany(id){
  const res=await apiDelete(`/companies/${id}`);
  if(res.ok){
    const cos=getCompanies().filter(c=>c.id!==id);
    _companies=cos; _lsSet('nexa_companies',cos);
  }
  return res;
}

async function apiToggleStatus(id,newStatus){
  return apiUpdateCompany(id,{status:newStatus});
}

// ── INIT APP (call once per page) ─────────────────────────────────────────
async function initApp(){
  const role=sessionStorage.getItem('nexa_role');
  const promises=[];
  if(role==='admin'){
    promises.push(fetchCompanies(),fetchCalls(),fetchConversations());
  } else if(role==='company'){
    promises.push(fetchCalls(),fetchConversations());
  }
  await Promise.allSettled(promises);
}

// ── SEED DEMO DATA (only if backend is offline AND localStorage empty) ────
async function maybeLoadDemoData(){
  // Try backend first
  const serverOk=await apiGet('/');
  if(serverOk) return; // backend is live, no need for demo data
  // If localStorage already has data, don't overwrite
  if(_lsGet('nexa_companies',[]).length>0) return;
  const demo_companies=[
    {id:'co1',name:'Nexor Systems',email:'nexor@example.com',password:'pass123',industry:'Technology',website:'https://nexorsystems.com',phone:'+91 98765 43210',logo:'',status:'active',registeredAt:'2025-05-10T08:00:00Z',social:{linkedin:'linkedin.com/company/nexor',instagram:'instagram.com/nexor',facebook:'',twitter:'twitter.com/nexor',youtube:''}},
    {id:'co2',name:'BrightMed Clinics',email:'bright@example.com',password:'pass123',industry:'Healthcare',website:'https://brightmed.in',phone:'+91 77654 32100',logo:'',status:'active',registeredAt:'2025-05-12T09:00:00Z',social:{linkedin:'',instagram:'',facebook:'facebook.com/brightmed',twitter:'',youtube:''}},
  ];
  const demo_calls=[
    {id:'call1',companyId:'co1',companyName:'Nexor Systems',caller:'+91 98765 43210',startTime:'2025-05-19T10:06:00Z',duration:134,status:'completed'},
    {id:'call2',companyId:'co2',companyName:'BrightMed Clinics',caller:'+91 99087 91234',startTime:'2025-05-17T10:46:00Z',duration:65,status:'completed'},
    {id:'call3',companyId:'co1',companyName:'Nexor Systems',caller:'+91 91234 56789',startTime:'2025-05-19T11:00:00Z',duration:0,status:'active'},
  ];
  const demo_convs=[
    {id:'conv1',callId:'call1',callSid:'call1',companyId:'co1',companyName:'Nexor Systems',caller:'+91 98765 43210',date:'2025-05-19T10:06:00Z',messages:[{role:'ai',text:'Hello, this is Nexa. How can I help you today?',time:'10:06:00'},{role:'customer',text:'What services does Nexor Systems provide?',time:'10:06:14'},{role:'ai',text:'Nexor Systems provides a wide range of IT services including software development, AI/ML solutions, and IT consulting.',time:'10:06:19'}],ragSources:['nexorsystems.com/services','nexorsystems.com/about']},
    {id:'conv2',callId:'call2',callSid:'call2',companyId:'co2',companyName:'BrightMed Clinics',caller:'+91 99087 91234',date:'2025-05-17T10:46:00Z',messages:[{role:'ai',text:'Hello, this is Nexa for BrightMed. How can I help?',time:'10:46:00'},{role:'customer',text:'What are your clinic timings?',time:'10:46:10'},{role:'ai',text:'BrightMed is open Monday to Saturday, 9 AM to 7 PM.',time:'10:46:15'}],ragSources:['brightmed.in/hours']},
  ];
  _companies=demo_companies; _lsSet('nexa_companies',demo_companies);
  _calls=demo_calls; _lsSet('nexa_calls',demo_calls);
  _convs=demo_convs; _lsSet('nexa_conversations',demo_convs);
}

// ── TIME HELPERS ──────────────────────────────────────────────────────────
function fmtDuration(s){
  if(!s&&s!==0) return '00:00';
  return String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0');
}
function fmtDate(iso){
  if(!iso) return '';
  return new Date(iso).toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'numeric'});
}
function fmtDateTime(iso){
  if(!iso) return '';
  const d=new Date(iso);
  return d.toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'numeric'})+' '+d.toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit'});
}

// ── STATUS PILL ───────────────────────────────────────────────────────────
function statusPill(status){
  const map={active:'purple',completed:'green',failed:'red','in-progress':'purple',suspended:'red'};
  return `<span class="pill pill-${map[status]||'blue'}">${status}</span>`;
}

// ── COUNTER ANIMATION ─────────────────────────────────────────────────────
function animateCount(el,target,duration=900){
  let start=null;
  function step(ts){
    if(!start) start=ts;
    const p=Math.min((ts-start)/duration,1);
    el.textContent=Math.floor(p*target);
    if(p<1) requestAnimationFrame(step); else el.textContent=target;
  }
  requestAnimationFrame(step);
}

// ── MISC ──────────────────────────────────────────────────────────────────
function uid(){ return 'id'+Math.random().toString(36).slice(2,9); }
