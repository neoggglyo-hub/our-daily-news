/* Public read-only record list. No storage or AI. */
(function(){
"use strict";
const $=id=>document.getElementById(id);
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n};
const validDay=s=>typeof s==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
const safeUrl=s=>typeof s==="string"&&/^https:\/\/www\.notion\.so\/[a-f0-9]{32}(?:#[a-f0-9]{32})?$/.test(s);
const byDate=(a,b)=>b.date.localeCompare(a.date);
let records=[],years=[],status="loading",stamp="",loaded=false,loading=false;
function currentYear(){return new Intl.DateTimeFormat("en",{year:"numeric",timeZone:"Asia/Seoul"}).format(new Date())}
function setYears(){
 const old=$("dhYear").value,root=$("dhYear");root.replaceChildren();
 if(!years.length){const o=el("option","","연도 없음");o.value="";root.append(o);return}
 const all=el("option","","전체 연도");all.value="all";root.append(all);
 for(const y of years){const n=el("option","",y+"년");n.value=y;root.append(n)}
 const current=currentYear();
 root.value=old==="all"||years.includes(old)?old:years.includes(current)&&records.some(x=>x.date.slice(0,4)===current)?current:records[0]?.date.slice(0,4)||years[0];
}
function render(){
 const root=$("dhList"),year=$("dhYear").value,month=$("dhMonth").value,q=$("dhSearch").value.trim().toLocaleLowerCase("ko");
 root.replaceChildren();$("dhCount").textContent="";
 const messages={loading:"기록을 불러오는 중입니다.",unconfigured:"Notion 데이트 기록 연결이 아직 설정되지 않았습니다.",invalid_config:"Notion 상위 페이지 URL 또는 ID를 확인해 주세요.",no_pages:"상위 페이지 아래에 연도별 데이트 기록 페이지가 없습니다.",unavailable:"Notion 기록을 불러오지 못했습니다. 다음 갱신 때 다시 조회합니다.",error:"데이트 기록 데이터 파일을 읽을 수 없습니다."};
 const usable=status==="ok"||status==="partial";
 $("dhStatus").textContent=usable?((status==="partial"?"일부 페이지 조회 실패 · ":"")+"최근 갱신 "+stamp.replace("T"," ").slice(0,16)):(messages[status]||messages.error);
 if(!usable){root.append(el("p","cal-message",messages[status]||messages.error));return}
 const filtered=records.filter(x=>(year==="all"||!year||x.date.slice(0,4)===year)&&(!month||x.date.slice(5,7)===month)&&(!q||x.text.toLocaleLowerCase("ko").includes(q)));
 $("dhCount").textContent=filtered.length+"건";
 if(!filtered.length){root.append(el("p","cal-message",q||month?"검색 조건에 맞는 기록이 없습니다.":"이 연도에 기록이 없습니다."));return}
 const groups=new Map();
 for(const x of filtered){const key=x.date.slice(0,7);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(x)}
 for(const [key,items] of groups){
  const section=el("section","dh-month"),title=el("h3","",(year==="all"?key.slice(0,4)+"년 ":"")+Number(key.slice(5))+"월");
  title.append(el("span","",items.length+"건"));section.append(title);
  for(const x of items){
   const link=el("a","dh-entry");link.href=x.url;link.target="_blank";link.rel="noopener noreferrer";
   link.append(el("span","dh-day",x.date.slice(5).replace("-",".")),el("span","dh-text",x.text),el("span","dh-link","Notion ↗"));
   section.append(link)
  }
  root.append(section)
 }
}
async function load(){
 if(loaded||loading)return;loading=true;render();
 try{
  const r=await fetch("./date_history_data.json",{cache:"no-store"});if(!r.ok)throw Error("HTTP");
  const d=await r.json();
  if(d.version!==1||!Array.isArray(d.records)||!Array.isArray(d.years)||d.records.length>10000)throw Error("format");
  status=typeof d.status==="string"?d.status:"error";stamp=typeof d.updated_at==="string"?d.updated_at:"";
  if(status==="ok"||status==="partial"){
   records=d.records.filter(x=>x&&validDay(x.date)&&typeof x.text==="string"&&x.text.trim()&&safeUrl(x.url)).map(x=>({date:x.date,text:x.text.slice(0,2000),url:x.url})).sort(byDate);
   years=[...new Set([...d.years.map(String).filter(y=>/^20\d{2}$/.test(y)),...records.map(x=>x.date.slice(0,4))])].sort().reverse();
  }
  setYears();loaded=true;
 }catch{status="error";records=[];years=[];setYears()}finally{loading=false;render()}
}
$("dhYear").onchange=render;$("dhMonth").onchange=render;$("dhSearch").oninput=render;
const obs=new MutationObserver(()=>{if(!$("dateHistorySection").hidden)load()});
obs.observe($("dateHistorySection"),{attributes:true,attributeFilter:["hidden"]});
if(!$("dateHistorySection").hidden)load();
})();
