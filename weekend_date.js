/* Zero-AI weekend planner. Local-only personal records; explicit snapshot sharing. */
(function(){
"use strict";
const $=id=>document.getElementById(id);
const E=(tag,cls,txt)=>{const x=document.createElement(tag);if(cls)x.className=cls;if(txt!==undefined)x.textContent=txt;return x};
const regions=["인천","서울","경기"], roles=["me","wife"], storage="our-weekend-date-v1";
const today=()=>new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Seoul",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
const validDay=s=>typeof s==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
function weekend(t){const d=new Date(t+"T00:00:00Z"),w=d.getUTCDay();d.setUTCDate(d.getUTCDate()+(w===0?-1:6-w));const sat=d.toISOString().slice(0,10);d.setUTCDate(d.getUTCDate()+1);return [sat,d.toISOString().slice(0,10)]}
const str=(v,n=160)=>typeof v==="string"?v.slice(0,n):"";
const validId=s=>typeof s==="string"&&/^[a-zA-Z0-9-]{1,64}$/.test(s);
const btn=(txt,action,pressed)=>{const b=E("button","date-btn",txt);b.type="button";b.onclick=action;if(pressed!==undefined)b.setAttribute("aria-pressed",String(pressed));return b};
const link=(label,url)=>{const a=E("a","date-btn",label);a.href=url;a.target="_blank";a.rel="noopener noreferrer";return a};
function validateRecords(raw){
 const out={};
 if(!raw||typeof raw!=="object"||Array.isArray(raw))return out;
 for(const [id,x] of Object.entries(raw).slice(0,500)){
  if(!validId(id)||!x||typeof x!=="object")continue;
  const v={title:str(x.title),region:regions.includes(x.region)?x.region:"",votes:{},visit:null};
  for(const role of roles){const y=x.votes?.[role];if(y&&typeof y.on==="boolean"&&Number.isSafeInteger(y.at)&&y.at>=0&&y.at<=Date.now()+86400000)v.votes[role]={on:y.on,at:y.at}}
  const y=x.visit;if(y&&typeof y.on==="boolean"&&Number.isSafeInteger(y.at)&&y.at>=0&&y.at<=Date.now()+86400000&&validDay(y.day)&&y.day<=today())v.visit={on:y.on,at:y.at,day:y.day};
  out[id]=v;
 }
 return out;
}
let records={};try{records=validateRecords(JSON.parse(localStorage.getItem(storage)||"{}"))}catch{}
let data=null,loaded=false,loading=false;
let role="me";try{if(roles.includes(localStorage.getItem(storage+"-role")))role=localStorage.getItem(storage+"-role")}catch{}
function feedback(s){$("dateFeedback").textContent=s}
function save(){try{localStorage.setItem(storage,JSON.stringify(records));return true}catch{feedback("브라우저 저장에 실패했어요. 공유 코드로 백업하세요.");return false}}
function edit(x,kind){
 const v=records[x.id]||(records[x.id]={title:x.title,region:x.region,votes:{},visit:null});
 if(kind==="vote")v.votes[role]={on:!v.votes[role]?.on,at:Date.now()};
 else v.visit={on:!v.visit?.on,day:today(),at:Date.now()};
 save();render();
}
function merge(raw){
 const incoming=validateRecords(raw);
 for(const [id,v] of Object.entries(incoming)){
  const cur=records[id]||(records[id]={title:v.title,region:v.region,votes:{},visit:null});
  for(const r of roles)if(v.votes[r]&&(!cur.votes[r]||v.votes[r].at>cur.votes[r].at))cur.votes[r]=v.votes[r];
  if(v.visit&&(!cur.visit||v.visit.at>cur.visit.at))cur.visit=v.visit;
 }
}
function score(x,selectedDay,budget){
 const v=records[x.id]||{}, liked=roles.filter(r=>v.votes?.[r]?.on).length,visited=v.visit?.on;
 const wx=data?.weather?.[x.region]?.[selectedDay];
 let weather=15, reason="날씨 미확인 또는 실내외 미확인";
 if(wx&&Number.isFinite(wx.rain)&&Number.isFinite(wx.high)){
  const poor=wx.rain>=50||wx.high<=3||wx.high>=32||Number(wx.code)>=51;
  if(x.setting==="indoor"){weather=poor?25:20;reason=poor?"비·추위·더위 피하기 좋은 실내":"실내 활동"}
  else if(x.setting==="outdoor"){weather=poor?4:25;reason=poor?"야외 날씨 주의":"야외 활동에 적합한 예보"}
  else if(x.setting==="mixed"){weather=poor?13:22;reason="실내외 혼합 코스"}
 }
 const near=x.region==="인천"?20:x.region==="서울"?14:12;
 const timed=x.start?20:10;
 const cost=x.budget==null?5:budget&&x.budget>budget?0:15;
 const fresh=visited?0:10;
 return {value:weather+near+timed+cost+liked*5+fresh,reason,detail:"날씨 "+weather+"/25 · 지역 "+near+"/20 · 행사 "+timed+"/20 · 예산 "+cost+"/15 · 관심 "+liked*5+"/10 · 미방문 "+fresh+"/10"};
}
function weatherCards(days){
 const root=$("dateWeather");root.replaceChildren();
 for(const region of regions){const card=E("article"),h=E("h3","",region+(region==="경기"?" (수원 기준)":""));card.append(h);
 for(const [i,d] of days.entries()){const w=data?.weather?.[region]?.[d];card.append(E("p","",(i?"일요일":"토요일")+" "+d.slice(5)+" · "+(w&&Number.isFinite(w.rain)? "최저 "+w.low+"° / 최고 "+w.high+"° · 강수 "+w.rain+"%":"예보 미확인")))}
 root.append(card)}
}
function cleanItem(x){
 if(!x||!validId(x.id)||!regions.includes(x.region)||!str(x.title))return null;
 return {id:x.id,region:x.region,title:str(x.title),category:str(x.category,32),setting:["indoor","outdoor","mixed"].includes(x.setting)?x.setting:"unknown",area:str(x.area),plan:str(x.plan),budget:Number.isFinite(x.budget)&&x.budget>=0?x.budget:null,start:validDay(x.start)?x.start:"",end:validDay(x.end)?x.end:"",tour_id:/^\d{1,20}$/.test(x.tour_id)?x.tour_id:"",source:str(x.source,50)};
}
function render(){
 const days=weekend(today()),selectedDay=days[$("dateDay").value==="sun"?1:0];
 $("dateWeekend").textContent=days[0]+" (토) ~ "+days[1]+" (일)";
 const current=data?.weekend?.join()===days.join();
 $("dateStatus").textContent=loading?"데이터 불러오는 중…":!data?"데이터 파일 미확인 · 다음 사이트 갱신 후 확인":(!current?"지난 주 데이터 · 상시 후보만 표시":("갱신 "+str(data.updated_at,16).replace("T"," ")+" · 행사 "+regions.map(r=>r+" "+(data.events_status?.[r]||"미확인")).join(" / ")));
 weatherCards(days);
 const root=$("dateGrid"),budget=Number($("dateBudget").value),region=$("dateRegion").value,kind=$("dateKind").value,only=$("dateOnly").value;
 const rows=(data?.items||[]).map(cleanItem).filter(Boolean).filter(x=>{
  const v=records[x.id]||{},liked=roles.filter(r=>v.votes?.[r]?.on).length;
  if(x.start&&(!x.end||x.start>selectedDay||x.end<selectedDay||!current))return false;
  if(region&&region!==x.region||kind&&kind!==x.setting||budget&&(x.budget===null||x.budget>budget))return false;
  if(only==="liked"&&!liked||only==="both"&&liked!==2||only==="new"&&v.visit?.on)return false;
  return true;
 }).map(x=>({x,s:score(x,selectedDay,budget)})).sort((a,b)=>b.s.value-a.s.value||a.x.title.localeCompare(b.x.title,"ko"));
 root.replaceChildren();$("dateCount").textContent=rows.length+"개";
 for(const {x,s} of rows){
  const card=E("article","date-card"),v=records[x.id]||{},likes=roles.filter(r=>v.votes?.[r]?.on).length;
  const top=E("div","date-topline");top.append(E("span","date-pill",x.region+" · "+x.category),E("strong","date-pill",s.value+"점"));card.append(top,E("h3","",x.title),E("p","date-muted",x.area+" · "+({indoor:"실내",outdoor:"야외",mixed:"혼합",unknown:"실내외 확인 필요"}[x.setting])),E("p","",x.plan),E("p","",x.budget===null?"2인 비용 미확인":"2인 계획 예산 약 "+x.budget.toLocaleString("ko-KR")+"원"),E("p","date-muted",x.start?x.start+" ~ "+x.end:"상시 후보 · 운영일 확인 필요"),E("p","date-muted",s.reason+" · "+s.detail));
  if(likes===2)card.append(E("span","date-pill","♥ 두 사람 모두 관심"));
  const actions=E("div","date-actions");actions.append(btn("나 "+(v.votes?.me?.on?"♥":"♡"),()=>edit(x,"vote"),!!v.votes?.me?.on),btn("와이프 "+(v.votes?.wife?.on?"♥":"♡"),()=>edit(x,"vote"),!!v.votes?.wife?.on));
  // The active profile is the only vote edited, preventing accidental changes to partner data.
  actions.children[0].disabled=role!=="me";actions.children[1].disabled=role!=="wife";
  actions.append(btn(v.visit?.on?"방문 취소":"방문 완료",()=>edit(x,"visit"),!!v.visit?.on),link("지도 ↗","https://map.naver.com/p/search/"+encodeURIComponent(x.title+" "+x.region)));
  if(x.tour_id)actions.append(link("관광공사 ↗","https://korean.visitkorea.or.kr/search/search_list.do?keyword="+encodeURIComponent(x.title)));
  card.append(actions);root.append(card)
 }
 if(!rows.length)root.append(E("p","empty",loading?"추천을 불러오는 중입니다.":"조건에 맞는 후보가 없어요. 예산·지역 필터를 바꿔 보세요."));
 const hist=$("dateHistory");hist.replaceChildren();
 const visits=Object.entries(records).filter(([,v])=>v.visit?.on).sort((a,b)=>b[1].visit.day.localeCompare(a[1].visit.day));
 $("dateHistoryCount").textContent=visits.length+"개";
 for(const [id,v] of visits){const div=E("div");div.append(E("span","",v.visit.day+" · "+v.title),btn("방문 취소",()=>edit({id,title:v.title,region:v.region},"visit")));hist.append(div)}
 if(!visits.length)hist.append(E("p","date-muted","아직 방문 기록이 없어요."));
}
async function load(){
 if(loaded||loading)return;loading=true;render();
 try{const r=await fetch("./date_data.json",{cache:"no-store"});if(!r.ok)throw Error("HTTP");const x=await r.json();if(x.version!==1||!Array.isArray(x.items)||x.items.length>200)throw Error("format");data=x;loaded=true}catch{}finally{loading=false;render()}
}
$("dateRole").value=role;
$("dateRole").onchange=()=>{role=$("dateRole").value;try{localStorage.setItem(storage+"-role",role)}catch{}render()};
for(const id of ["dateDay","dateRegion","dateBudget","dateKind","dateOnly"])$(id).onchange=render;
$("dateExport").onclick=async()=>{const code=JSON.stringify({version:1,records});$("dateShareCode").value=code;try{await navigator.clipboard.writeText(code);feedback("공유 코드를 복사했어요. 카카오톡 등으로 전달하세요.")}catch{feedback("공유 코드가 준비됐어요. 직접 복사하세요.")}};
$("dateImport").onclick=()=>{try{const val=$("dateShareCode").value;if(val.length>200000)throw Error();const x=JSON.parse(val);if(x.version!==1||!x.records||typeof x.records!=="object"||Array.isArray(x.records))throw Error();merge(x.records);if(save())feedback("기록을 합쳤어요. 각자 최신 변경을 유지합니다.");render()}catch{feedback("올바른 공유 코드가 아니에요.")}};
window.addEventListener("storage",e=>{if(e.key===storage){try{records=validateRecords(JSON.parse(e.newValue||"{}"));render()}catch{}}});
const obs=new MutationObserver(()=>{if(!$("dateSection").hidden)load()});obs.observe($("dateSection"),{attributes:true,attributeFilter:["hidden"]});
if(!$("dateSection").hidden)load();
})();
