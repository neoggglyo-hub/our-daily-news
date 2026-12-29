/* Zero-AI weekend recommendations. Public place data only. */
(function(){
"use strict";
const $=id=>document.getElementById(id);
const E=(tag,cls,txt)=>{const x=document.createElement(tag);if(cls)x.className=cls;if(txt!==undefined)x.textContent=txt;return x};
const regions=["인천","서울","경기"];
const today=()=>new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Seoul",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
const validDay=s=>typeof s==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
function weekend(t){const d=new Date(t+"T00:00:00Z"),w=d.getUTCDay();d.setUTCDate(d.getUTCDate()+(w===0?-1:6-w));const sat=d.toISOString().slice(0,10);d.setUTCDate(d.getUTCDate()+1);return [sat,d.toISOString().slice(0,10)]}
const str=(v,n=160)=>typeof v==="string"?v.slice(0,n):"";
const validId=s=>typeof s==="string"&&/^[a-zA-Z0-9-]{1,64}$/.test(s);
const link=(label,url)=>{const a=E("a","date-btn",label);a.href=url;a.target="_blank";a.rel="noopener noreferrer";return a};
let data=null,loaded=false,loading=false,limit=24;
const homeKey="date-home-local-v1";
const validPoint=p=>p&&Number.isFinite(p.lat)&&Number.isFinite(p.lon)&&p.lat>=33&&p.lat<=39&&p.lon>=124&&p.lon<=132;
let home=null;
try{const h=JSON.parse(localStorage.getItem(homeKey));if(validPoint(h))home=h}catch{}
function distance(x){
 if(!home||!validPoint(x))return null;
 const rad=n=>n*Math.PI/180;
 const a=Math.sin(rad(x.lat-home.lat)/2)**2+Math.cos(rad(home.lat))*Math.cos(rad(x.lat))*Math.sin(rad(x.lon-home.lon)/2)**2;
 return 6371*2*Math.asin(Math.sqrt(Math.min(1,a)));
}
function homeStatus(note=""){
 $("dateHomeStatus").textContent=note||(home?"집 위치 등록 완료 · 자동차 길찾기 및 거리 추천 사용 중":"집 위치 미등록 · 위치가 있는 장소는 현재 위치에서 길찾기 가능");
 $("dateClearHome").hidden=!home;
}
$("dateSaveHome").onclick=()=>{
 if(!navigator.geolocation){homeStatus("이 브라우저는 현재 위치를 지원하지 않습니다.");return}
 $("dateSaveHome").disabled=true;homeStatus("현재 위치를 확인하고 있어요…");
 navigator.geolocation.getCurrentPosition(p=>{
  $("dateSaveHome").disabled=false;
  const h={lat:p.coords.latitude,lon:p.coords.longitude};
  if(!validPoint(h)){homeStatus("국내 위치를 확인하지 못했어요.");return}
  home=h;
  let saved=true;
  try{localStorage.setItem(homeKey,JSON.stringify(home))}catch{saved=false}
  homeStatus(saved?"집 위치 등록 완료 · 이 브라우저에만 저장":"집 위치 등록 완료 · 이번 접속에만 사용");
  render();
 },()=>{$("dateSaveHome").disabled=false;homeStatus("위치 확인 실패 · 브라우저 위치 권한을 허용하고 다시 시도하세요.")},{enableHighAccuracy:true,timeout:20000,maximumAge:0});
};
$("dateClearHome").onclick=()=>{home=null;try{localStorage.removeItem(homeKey)}catch{}homeStatus();render()};
function route(x){
 const q=new URLSearchParams({dlat:String(x.lat),dlng:String(x.lon),dname:x.title,appname:location.origin+location.pathname});
 if(home){q.set("slat",String(home.lat));q.set("slng",String(home.lon));q.set("sname","집")}
 const a=E("a","date-btn date-route",home?"집 → 자동차 길찾기":"현재 위치 → 자동차 길찾기");
 a.href="nmap://route/car?"+q.toString();
 a.title="네이버 지도 앱 필요";
 return a;
}
homeStatus();

function score(x,selectedDay,budget){
 const wx=data?.weather?.[x.region]?.[selectedDay];
 let weather=15, reason="날씨 미확인 또는 실내외 미확인";
 if(wx&&Number.isFinite(wx.rain)&&Number.isFinite(wx.high)){
  const poor=wx.rain>=50||wx.high<=3||wx.high>=32||Number(wx.code)>=51;
  if(x.setting==="indoor"){weather=poor?25:20;reason=poor?"비·추위·더위 피하기 좋은 실내":"실내 활동"}
  else if(x.setting==="outdoor"){weather=poor?4:25;reason=poor?"야외 날씨 주의":"야외 활동에 적합한 예보"}
  else if(x.setting==="mixed"){weather=poor?13:22;reason="실내외 혼합 코스"}
 }
 const km=distance(x);
 const near=km!==null?(km<=10?20:km<=25?18:km<=40?15:km<=60?11:km<=90?7:3):(home?8:x.region==="인천"?20:x.region==="서울"?14:12);
 const timed=x.start?20:14;
 const cost=budget?(x.budget==null?5:x.budget>budget?0:15):12;
 return {value:Math.round((weather+near+timed+cost)*100/80),reason,km,detail:"날씨 "+weather+"/25 · "+(km!==null?"거리":home?"거리 미확인":"지역")+" "+near+"/20 · 행사 "+timed+"/20 · 예산 "+cost+"/15"};
}
function weatherCards(days){
 const root=$("dateWeather");root.replaceChildren();
 for(const region of regions){const card=E("article"),h=E("h3","",region+(region==="경기"?" (수원 기준)":""));card.append(h);
 for(const [i,d] of days.entries()){const w=data?.weather?.[region]?.[d];card.append(E("p","",(i?"일요일":"토요일")+" "+d.slice(5)+" · "+(w&&Number.isFinite(w.rain)? "최저 "+w.low+"° / 최고 "+w.high+"° · 강수 "+w.rain+"%":"예보 미확인")))}
 root.append(card)}
}
function cleanItem(x){
 if(!x||!validId(x.id)||!regions.includes(x.region)||!str(x.title))return null;
 return {id:x.id,region:x.region,title:str(x.title),category:str(x.category,32),setting:["indoor","outdoor","mixed"].includes(x.setting)?x.setting:"unknown",area:str(x.area),plan:str(x.plan),budget:Number.isFinite(x.budget)&&x.budget>=0?x.budget:null,start:validDay(x.start)?x.start:"",end:validDay(x.end)?x.end:"",tour_id:/^\d{1,20}$/.test(x.tour_id)?x.tour_id:"",source:str(x.source,50),reason:str(x.reason,240),lat:validPoint(x)?x.lat:null,lon:validPoint(x)?x.lon:null};
}
function render(){
 const days=weekend(today()),selectedDay=days[$("dateDay").value==="sun"?1:0];
 $("dateWeekend").textContent=days[0]+" (토) ~ "+days[1]+" (일)";
 const current=data?.weekend?.join()===days.join();
 $("dateStatus").textContent=loading?"데이터 불러오는 중…":!data?"데이터 파일 미확인 · 다음 사이트 갱신 후 확인":(!current?"지난 주 데이터 · 상시 후보만 표시":("갱신 "+str(data.updated_at,16).replace("T"," ")+" · 행사 "+regions.map(r=>r+" "+(data.events_status?.[r]||"미확인")).join(" / ")+(data.catalog_version===2?" · 상시 장소 "+(data.items||[]).filter(x=>!x.start).length+"개":"")));
 weatherCards(days);
 const root=$("dateGrid"),budget=Number($("dateBudget").value),region=$("dateRegion").value,kind=$("dateKind").value,category=$("dateCategory").value;
 const rows=(data?.items||[]).map(cleanItem).filter(Boolean).filter(x=>{
  if(x.start&&(!x.end||x.start>selectedDay||x.end<selectedDay||!current))return false;
  if(region&&region!==x.region||kind&&kind!==x.setting||budget&&(x.budget===null||x.budget>budget)||category&&category!==x.category&&!(category==="문화"&&x.category==="전시"))return false;
  return true;
 }).map(x=>({x,s:score(x,selectedDay,budget)})).sort((a,b)=>b.s.value-a.s.value||(a.s.km??Infinity)-(b.s.km??Infinity)||a.x.title.localeCompare(b.x.title,"ko"));
 root.replaceChildren();$("dateCount").textContent=rows.length+"개";
 $("dateMore").hidden=rows.length<=limit;
 for(const {x,s} of rows.slice(0,limit)){
  const card=E("article","date-card");
  const top=E("div","date-topline");top.append(E("span","date-pill",x.region+" · "+x.category),E("strong","date-pill",s.value+"점"));card.append(top,E("h3","",x.title),E("p","date-muted",x.area+" · "+({indoor:"실내",outdoor:"야외",mixed:"혼합",unknown:"실내외 확인 필요"}[x.setting])),E("p","date-reason","추천 이유 · "+(x.reason||x.plan+"을 함께 즐기는 데이트 후보예요.")),E("p","",x.plan),E("p","",x.budget===null?"2인 비용 미확인":"2인 계획 예산 약 "+x.budget.toLocaleString("ko-KR")+"원"),E("p","date-muted",x.start?x.start+" ~ "+x.end:"상시 후보 · 운영일 확인 필요"),E("p","date-muted",s.reason+" · "+s.detail));
  if(s.km!==null)card.append(E("p","date-distance","집 기준 직선 약 "+(s.km<1?s.km.toFixed(1):Math.round(s.km))+"km"));
  const actions=E("div","date-actions");
  if(validPoint(x))actions.append(route(x));
  actions.append(link("네이버 지도 검색 ↗","https://map.naver.com/p/search/"+encodeURIComponent(x.title+" "+x.region)));
  if(x.tour_id)actions.append(link("관광공사 ↗","https://korean.visitkorea.or.kr/search/search_list.do?keyword="+encodeURIComponent(x.title)));
  card.append(actions);root.append(card)
 }
 if(!rows.length)root.append(E("p","empty",loading?"추천을 불러오는 중입니다.":"조건에 맞는 후보가 없어요. 예산·지역 필터를 바꿔 보세요."));

}
async function load(){
 if(loaded||loading)return;loading=true;render();
 try{const r=await fetch("./date_data.json",{cache:"no-store"});if(!r.ok)throw Error("HTTP");const x=await r.json();if(x.version!==1||!Array.isArray(x.items)||x.items.length>400)throw Error("format");data=x;loaded=true}catch{}finally{loading=false;render()}
}
for(const id of ["dateDay","dateRegion","dateBudget","dateKind","dateCategory"])$(id).onchange=()=>{limit=24;render()};
$("dateMore").onclick=()=>{limit+=24;render()};
const obs=new MutationObserver(()=>{if(!$("dateSection").hidden)load()});obs.observe($("dateSection"),{attributes:true,attributeFilter:["hidden"]});
if(!$("dateSection").hidden)load();
})();
