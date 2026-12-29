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
let data=null,loaded=false,loading=false;
function score(x,selectedDay,budget){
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
 return {value:Math.round((weather+near+timed+cost)*100/80),reason,detail:"날씨 "+weather+"/25 · 지역 "+near+"/20 · 행사 "+timed+"/20 · 예산 "+cost+"/15"};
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
 const root=$("dateGrid"),budget=Number($("dateBudget").value),region=$("dateRegion").value,kind=$("dateKind").value;
 const rows=(data?.items||[]).map(cleanItem).filter(Boolean).filter(x=>{
  if(x.start&&(!x.end||x.start>selectedDay||x.end<selectedDay||!current))return false;
  if(region&&region!==x.region||kind&&kind!==x.setting||budget&&(x.budget===null||x.budget>budget))return false;
  return true;
 }).map(x=>({x,s:score(x,selectedDay,budget)})).sort((a,b)=>b.s.value-a.s.value||a.x.title.localeCompare(b.x.title,"ko"));
 root.replaceChildren();$("dateCount").textContent=rows.length+"개";
 for(const {x,s} of rows){
  const card=E("article","date-card");
  const top=E("div","date-topline");top.append(E("span","date-pill",x.region+" · "+x.category),E("strong","date-pill",s.value+"점"));card.append(top,E("h3","",x.title),E("p","date-muted",x.area+" · "+({indoor:"실내",outdoor:"야외",mixed:"혼합",unknown:"실내외 확인 필요"}[x.setting])),E("p","",x.plan),E("p","",x.budget===null?"2인 비용 미확인":"2인 계획 예산 약 "+x.budget.toLocaleString("ko-KR")+"원"),E("p","date-muted",x.start?x.start+" ~ "+x.end:"상시 후보 · 운영일 확인 필요"),E("p","date-muted",s.reason+" · "+s.detail));
  const actions=E("div","date-actions");
  actions.append(link("지도 ↗","https://map.naver.com/p/search/"+encodeURIComponent(x.title+" "+x.region)));
  if(x.tour_id)actions.append(link("관광공사 ↗","https://korean.visitkorea.or.kr/search/search_list.do?keyword="+encodeURIComponent(x.title)));
  card.append(actions);root.append(card)
 }
 if(!rows.length)root.append(E("p","empty",loading?"추천을 불러오는 중입니다.":"조건에 맞는 후보가 없어요. 예산·지역 필터를 바꿔 보세요."));

}
async function load(){
 if(loaded||loading)return;loading=true;render();
 try{const r=await fetch("./date_data.json",{cache:"no-store"});if(!r.ok)throw Error("HTTP");const x=await r.json();if(x.version!==1||!Array.isArray(x.items)||x.items.length>200)throw Error("format");data=x;loaded=true}catch{}finally{loading=false;render()}
}
for(const id of ["dateDay","dateRegion","dateBudget","dateKind"])$(id).onchange=render;
const obs=new MutationObserver(()=>{if(!$("dateSection").hidden)load()});obs.observe($("dateSection"),{attributes:true,attributeFilter:["hidden"]});
if(!$("dateSection").hidden)load();
})();
