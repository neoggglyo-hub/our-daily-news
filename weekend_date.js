/* Zero-AI nationwide date recommendations. Public place data only. */
(function(){
"use strict";
const $=id=>document.getElementById(id);
const E=(tag,cls,txt)=>{const x=document.createElement(tag);if(cls)x.className=cls;if(txt!==undefined)x.textContent=txt;return x};
const metro=["인천","서울","경기"];
const weatherLabels={"인천":"인천 검단구","서울":"서울 중구 을지로","경기":"경기 안양시 동안구"};
const weatherBasis="geomdan-euljiro-dongan-v1";
const wxFor=(r,d)=>metro.includes(r)&&data?.weather_basis!==weatherBasis?null:data?.weather?.[r]?.[d];
const regions=[...metro,"강원","충북","충남","대전","세종","전북","전남","광주","경북","경남","대구","울산","부산","제주"];
const plainTitle=v=>typeof v==="string"&&v.trim()&&!/[()\[\]{}（）［］【】〈〉《》「」『』]/u.test(v);
const today=()=>new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Seoul",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
const validDay=s=>typeof s==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
const str=(v,n=160)=>typeof v==="string"?v.slice(0,n):"";
const validId=s=>typeof s==="string"&&/^[a-zA-Z0-9-]{1,64}$/.test(s);
const link=(label,url)=>{const a=E("a","date-btn",label);a.href=url;a.target="_blank";a.rel="noopener noreferrer";return a};
let data=null,loaded=false,loading=false,limit=24;
// User-approved public road address; not a unit number or GPS tracking.
const home={lat:37.6106603,lon:126.7027313,title:"인천 동화시로 157"};
const validPoint=p=>p&&Number.isFinite(p.lat)&&Number.isFinite(p.lon)&&p.lat>=32.5&&p.lat<=39&&p.lon>=124&&p.lon<=132;
function distance(x){
 if(!validPoint(x))return null;
 const rad=n=>n*Math.PI/180;
 const a=Math.sin(rad(x.lat-home.lat)/2)**2+Math.cos(rad(home.lat))*Math.cos(rad(x.lat))*Math.sin(rad(x.lon-home.lon)/2)**2;
 return 6371*2*Math.asin(Math.sqrt(Math.min(1,a)));
}
const mobile=typeof navigator!=="undefined"&&/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent||"");
function webRoute(x,stops=[]){
 const all=[x,...stops].filter(validPoint),last=all.at(-1);
 if(!last)return null;
 // Verified on Naver desktop navigation including two waypoints (colon separated).
 const point=p=>p.lon+","+p.lat+","+encodeURIComponent(p.title)+",,";
 const via=all.slice(0,-1).map(point).join(":")||"-";
 const a=link(stops.length?"전체 코스 자동차 길찾기 ↗":"집 → 자동차 길찾기 ↗",
   "https://map.naver.com/p/directions/"+point(home)+"/"+point(last)+"/"+via+"/car");
 a.className="date-btn date-route";
 return a;
}
function route(x,stops=[]){
 if(!mobile)return webRoute(x,stops);
 const all=[x,...stops].filter(validPoint),last=all.at(-1);
 if(!last)return null;
 const q=new URLSearchParams({slat:String(home.lat),slng:String(home.lon),sname:home.title,
   dlat:String(last.lat),dlng:String(last.lon),dname:last.title,appname:location.origin+location.pathname});
 all.slice(0,-1).forEach((p,i)=>{q.set("v"+(i+1)+"lat",String(p.lat));q.set("v"+(i+1)+"lng",String(p.lon));q.set("v"+(i+1)+"name",p.title)});
 const a=E("a","date-btn date-route",stops.length?"전체 코스 자동차 길찾기":"집 → 자동차 길찾기");
 a.href="nmap://route/car?"+q.toString();
 a.title="네이버 지도 앱 필요";
 return a;
}
function searchMap(title,label){
 return link(label,"https://map.naver.com/p/search/"+encodeURIComponent(title));
}
const validStamp=s=>validDay(s)?s:"";
function cleanNearby(x){
 if(!Array.isArray(x))return [];
 return x.filter(v=>v&&validPoint(v)&&plainTitle(v.title)&&["meal","cafe","food"].includes(v.kind)&&Number.isFinite(v.km)&&v.km>=0&&v.km<=3).slice(0,2).map(v=>({title:str(v.title,120),kind:v.kind,km:v.km,lat:v.lat,lon:v.lon,area:str(v.area)}));
}
const mapAnchor=x=>[x.venue||x.title,x.region].join(" ");
const publicSources=new Set(["https://www.data.go.kr/data/15013104/standard.do","https://www.data.go.kr/data/15013106/standard.do","https://www.culture.go.kr/portal/main/contents.do?menuNo=200155","https://festival.seoul.go.kr/festival/main/festivalView.do?festacode=983&hl=ko-KR"]);
function courseBlock(x){
 const box=E("div","date-course");
 box.append(E("strong","","주차 정보"));
 const parking=x.parking?.availability||"주차 가능 여부 확인 필요";
 const fee=x.parking?.fee||"주차비 확인 필요";
 box.append(E("p","",parking),E("p","date-muted","주차비 · "+(x.parking?.fee?fee:"확인 필요")));
 if(x.parking_checked)box.append(E("p","date-muted","관광공사 제공 자료 · 조회 "+x.parking_checked));
 box.append(searchMap(mapAnchor(x)+" 주차장","주변 주차장 검색 ↗"));
 const heading=E("strong","date-course-head","추천 데이트 코스");
 box.append(heading);
 const steps=E("ol","date-course-steps");
 const start=E("li");start.append(E("span","date-step-label","출발 · "+home.title));steps.append(start);
 const main=E("li");main.append(E("span","date-step-label",x.title),E("p","date-muted","메인 장소 · "+x.category));steps.append(main);
 for(const stop of x.nearby){
   const item=E("li");
   const kind=stop.kind==="meal"?"식사":stop.kind==="cafe"?"카페":"음식점 후보 · 메뉴 확인";
   item.append(E("span","date-step-label",kind+" · "+stop.title),E("p","date-muted","메인 장소에서 직선 약 "+(stop.km<1?Math.round(stop.km*1000)+"m":stop.km.toFixed(1)+"km")));
   item.append(searchMap(stop.title+" "+stop.area,"장소 지도 ↗"));steps.append(item);
 }
 box.append(steps);
 const fallback=E("div","date-actions");
 if(!x.nearby.some(y=>y.kind==="meal"||y.kind==="food")&&x.category!=="맛집·카페")fallback.append(searchMap(mapAnchor(x)+" 맛집","주변 맛집 검색 ↗"));
 if(!x.nearby.some(y=>y.kind==="cafe"))fallback.append(searchMap(mapAnchor(x)+" 카페","주변 카페 검색 ↗"));
 if(fallback.children.length)box.append(fallback);
 box.append(E("p","date-muted",x.nearby_checked?"반경 3km 관광공사 수록 장소 · 조회 "+x.nearby_checked+" · 영업·메뉴 확인 필요":"주변 장소 정보 미확인 · 순차 갱신 또는 지도에서 검색"));
 return box;
}
function score(x,selectedDay,budget){
 const dateForWeather=x.start&&x.start>selectedDay?x.start:selectedDay;
 const wx=wxFor(x.region,dateForWeather);
 let weather=15, reason="방문일 날씨 또는 실내외 미확인";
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
function weatherCards(day,region){
 const root=$("dateWeather");root.replaceChildren();
 const show=regions.includes(region)?[region]:metro;
 for(const r of show){
  const card=E("article"),w=wxFor(r,day);
  card.append(E("h3","",weatherLabels[r]||r));
  card.append(E("p","","오늘 "+day.slice(5)+" · "+(w&&Number.isFinite(w.rain)?"최저 "+w.low+"° / 최고 "+w.high+"° · 강수 "+w.rain+"%":"예보 미확인")));
  root.append(card);
 }
}
function cleanItem(x){
 if(!x||!validId(x.id)||!regions.includes(x.region)||!plainTitle(x.title))return null;
 return {id:x.id,region:x.region,title:str(x.title),category:str(x.category,32),setting:["indoor","outdoor","mixed"].includes(x.setting)?x.setting:"unknown",area:str(x.area),plan:str(x.plan),budget:Number.isFinite(x.budget)&&x.budget>=0?x.budget:null,start:validDay(x.start)?x.start:"",end:validDay(x.end)?x.end:"",tour_id:/^\d{1,20}$/.test(x.tour_id)?x.tour_id:"",source:str(x.source,50),source_url:publicSources.has(x.source_url)?x.source_url:"",venue:str(x.venue),agency:str(x.agency,100),event_genre:str(x.event_genre,60),admission:str(x.admission,100),sources:Array.isArray(x.sources)?x.sources.map(v=>str(v,50)).filter(Boolean).slice(0,5):[],local_feed:str(x.local_feed,40),reason:str(x.reason,240),parking:x.parking&&typeof x.parking==="object"?{availability:str(x.parking.availability,400),fee:str(x.parking.fee,400)}:null,parking_checked:validStamp(x.parking_checked),nearby_checked:validStamp(x.nearby_checked),nearby:cleanNearby(x.nearby),lat:validPoint(x)?x.lat:null,lon:validPoint(x)?x.lon:null};
}
function render(){
 const selectedDay=today();
 const end=new Date(selectedDay+"T00:00:00Z");end.setUTCDate(end.getUTCDate()+13);const endDay=end.toISOString().slice(0,10);
 $("datePeriod").textContent="평일·주말 모두 추천 · 기간 한정 행사 "+selectedDay.slice(5)+" ~ "+endDay.slice(5);
 const coverage=new Set((data?.items||[]).filter(x=>regions.includes(x.region)&&plainTitle(x.title)).map(x=>x.region));
 const eventCount=(data?.items||[]).map(cleanItem).filter(x=>x&&x.start&&x.end&&x.start<=endDay&&x.end>=selectedDay).length;
 $("dateStatus").textContent=loading?"데이터 불러오는 중…":!data?"데이터 파일 미확인 · 다음 사이트 갱신 후 확인":
 ("갱신 "+str(data.updated_at,16).replace("T"," ")+" · 전국 "+coverage.size+"/17개 시·도 수록 · 상시 장소 "+(data.items||[]).filter(x=>!x.start&&plainTitle(x.title)).length+"개 · 기간 한정 행사 "+eventCount+"개"+(eventCount===0?" (수집 결과 없음 · 실제 행사가 없다는 뜻은 아님)":""));
 $("dateCourseStatus").textContent=data?"주차 정보 조회 "+(data.course_status?.parking??0)+"개 · 주변 장소 조회 "+(data.course_status?.nearby??0)+"개 · 전국 목록 순차 갱신":"";
 const sourceStatus=$("dateLocalStatus");
 if(sourceStatus){const statuses=Object.values(data?.local_events_status||{});sourceStatus.textContent=statuses.length?"추가 공공 문화행사 "+(data.local_event_count??0)+"개 · "+statuses.filter(v=>["수집 완료","순차 수집","일부 수집"].includes(v)).length+"/"+statuses.length+"개 조회 완료"+(statuses.some(v=>!["수집 완료","순차 수집","일부 수집"].includes(v))?" · 일부 API 권한/연결 확인 필요":" · 순차 갱신"):"";}
 const root=$("dateGrid"),budget=Number($("dateBudget").value),region=$("dateRegion").value||"metro",kind=$("dateKind").value,category=$("dateCategory").value,sortBy=$("dateSort").value||"distance";
 weatherCards(selectedDay,region);
 const rows=(data?.items||[]).map(cleanItem).filter(Boolean).filter(x=>{
  if(x.start&&(!x.end||x.start>endDay||x.end<selectedDay))return false;
  if(region==="metro"&&!metro.includes(x.region)||region!=="all"&&region!=="metro"&&region!==x.region||kind&&kind!==x.setting||budget&&(x.budget===null||x.budget>budget)||category&&category!==x.category&&!(category==="문화"&&x.category==="전시"))return false;
  return true;
 }).map(x=>({x,s:score(x,selectedDay,budget)})).sort((a,b)=>{
   const dist=(a.s.km??Infinity)-(b.s.km??Infinity);
   const points=b.s.value-a.s.value;
   const complete=b.x.nearby.length-a.x.nearby.length;
   const name=a.x.title.localeCompare(b.x.title,"ko");
   return sortBy==="score"?(points||complete||dist||name):(dist||points||complete||name);
 });
 root.replaceChildren();$("dateCount").textContent=rows.length+"개";
 $("dateMore").hidden=rows.length<=limit;
 for(const {x,s} of rows.slice(0,limit)){
  const card=E("article","date-card");
  const top=E("div","date-topline");top.append(E("span","date-pill",x.region+" · "+x.category),E("strong","date-pill",s.value+"점"));card.append(top,E("h3","",x.title),E("p","date-muted",x.area+" · "+({indoor:"실내",outdoor:"야외",mixed:"혼합",unknown:"실내외 확인 필요"}[x.setting])),E("p","date-reason","추천 이유 · "+(x.reason||x.plan+"을 함께 즐기는 데이트 후보예요.")),E("p","",x.plan),E("p","",x.budget===null?"2인 비용 미확인":"2인 계획 예산 약 "+x.budget.toLocaleString("ko-KR")+"원"),E("p","date-muted",x.start?x.start+" ~ "+x.end:"상시 후보 · 운영일 확인 필요"),E("p","date-muted",s.reason+" · "+s.detail));
  if(x.start){
    if(x.event_genre||x.agency)card.append(E("p","date-muted",[x.event_genre,x.agency].filter(Boolean).join(" · ")));
    if(x.admission)card.append(E("p","date-muted","관람료 · "+x.admission+" (식사·교통 별도)"));
    if(x.source)card.append(E("p","date-muted","출처 · "+(x.sources.length?x.sources.join(" / "):x.source)));
  }
  if(s.km!==null)card.append(E("p","date-distance","집 기준 직선 약 "+(s.km<1?s.km.toFixed(1):Math.round(s.km))+"km"));
  else card.append(E("p","date-muted","집 기준 거리 미확인"));
  card.append(courseBlock(x));
  const actions=E("div","date-actions");
  if(validPoint(x)){actions.append(route(x));if(x.nearby.length)actions.append(route(x,x.nearby));if(mobile){const web=webRoute(x,x.nearby);web.textContent="웹 길찾기 ↗";actions.append(web)}}
  actions.append(link("네이버 지도 검색 ↗","https://map.naver.com/p/search/"+encodeURIComponent(mapAnchor(x))));
  if(x.source_url)actions.append(link(x.source_url.startsWith("https://festival.seoul.go.kr/")?"공식 행사 안내 ↗":"공공데이터 출처 ↗",x.source_url));
  if(x.tour_id)actions.append(link("관광공사 ↗","https://korean.visitkorea.or.kr/search/search_list.do?keyword="+encodeURIComponent(x.title)));
  card.append(actions);root.append(card)
 }
 if(!rows.length)root.append(E("p","empty",loading?"추천을 불러오는 중입니다.":"조건에 맞는 후보가 없어요. 예산·지역 필터를 바꿔 보세요."));

}
async function load(){
 if(loaded||loading)return;loading=true;render();
 try{const r=await fetch("./date_data.json",{cache:"no-store"});if(!r.ok)throw Error("HTTP");const x=await r.json();if(x.version!==1||!Array.isArray(x.items)||x.items.length>1200)throw Error("format");data=x;loaded=true}catch{}finally{loading=false;render()}
}
for(const id of ["dateRegion","dateCategory","dateSort","dateKind","dateBudget"])$(id).onchange=()=>{limit=24;render()};
$("dateMore").onclick=()=>{limit+=24;render()};
const obs=new MutationObserver(()=>{if(!$("dateSection").hidden)load()});obs.observe($("dateSection"),{attributes:true,attributeFilter:["hidden"]});
if(!$("dateSection").hidden)load();
})();
