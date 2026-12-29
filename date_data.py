"""Weekend recommendations, without AI. Only public tourism/weather data is emitted."""
import argparse
import json
import os
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, date
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parent
REGIONS = {"인천": (2, 37.4563, 126.7052), "서울": (1, 37.5665, 126.978), "경기": (31, 37.2636, 127.0286)}
TOUR = "https://apis.data.go.kr/B551011/KorService2"
# Stable evergreen suggestions; budgets are planning allowances, not venue prices.
SEEDS = [
("songdo","인천","송도 센트럴파크","산책","outdoor","송도","공원 산책 · 근처 카페 · 식사",60000),
("incheon-museum","인천","인천시립박물관","문화","indoor","연수구","박물관 관람 · 근처 카페 · 식사",50000),
("openport","인천","인천 개항장","산책","mixed","중구","개항장 골목 · 근처 카페 · 식사",60000),
("seoul-museum","서울","국립중앙박물관","문화","indoor","용산구","전시 관람 · 근처 카페 · 식사",65000),
("seoul-forest","서울","서울숲","산책","outdoor","성동구","공원 산책 · 성수동 카페 · 식사",70000),
("seoul-mmca","서울","국립현대미술관 서울","전시","indoor","종로구","미술관 관람 · 근처 카페 · 식사",75000),
("suwon","경기","수원화성","산책","outdoor","수원","성곽 산책 · 행궁동 카페 · 식사",70000),
("paju","경기","헤이리 예술마을","문화","mixed","파주","문화공간 · 카페 · 식사",85000),
("gwacheon","경기","국립현대미술관 과천","전시","indoor","과천","미술관 관람 · 근처 카페 · 식사",75000),
("goyang","경기","일산호수공원","산책","outdoor","고양","호수 산책 · 근처 카페 · 식사",65000),
]
def weekend(today):
    sat = today + timedelta(days=-(1) if today.weekday()==6 else (5-today.weekday())%7)
    return sat, sat+timedelta(days=1)

def clean(s, n=200):
    return " ".join(str(s or "").split())[:n]

def day(s):
    try:
        return date.fromisoformat(str(s)[:10]).isoformat()
    except (ValueError, TypeError):
        return ""

def tour_day(s):
    try: return datetime.strptime(str(s),"%Y%m%d").date().isoformat()
    except (ValueError,TypeError): return ""

def get_json(url, params=None):
    if params: url += "?" + urlencode(params)
    with urlopen(Request(url,headers={"User-Agent":"OurDailyNews/1.0"}),timeout=8) as r:
        if urlsplit(r.geturl()).scheme != "https": raise ValueError("HTTPS required")
        data=r.read(3_000_001)
        if len(data)>3_000_000: raise ValueError("response limit")
        return json.loads(data)

def seeds():
    return [dict(id=i,region=r,title=t,category=c,setting=s,area=a,plan=p,budget=b,
                 source="상시 후보",start="",end="",tour_id="")
            for i,r,t,c,s,a,p,b in SEEDS]

def weather(region, sat, sun):
    _,lat,lon=REGIONS[region]
    raw=get_json("https://api.open-meteo.com/v1/forecast", dict(latitude=lat,longitude=lon,
         daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
         timezone="Asia/Seoul",forecast_days=7))["daily"]
    out={}
    for i,d in enumerate(raw["time"]):
        if d not in (sat.isoformat(),sun.isoformat()): continue
        keys=("weather_code","temperature_2m_max","temperature_2m_min","precipitation_probability_max")
        vals=[raw[k][i] for k in keys]
        if not all(type(v) in (int,float) and math.isfinite(v) for v in vals): continue
        out[d]=dict(code=int(vals[0]),high=vals[1],low=vals[2],rain=vals[3])
    return out

def events(region, sat, sun, key):
    code=REGIONS[region][0]
    # Festival search uses a start date; look back 180 days for ongoing exhibitions.
    raw=get_json(TOUR+"/searchFestival2",dict(serviceKey=unquote(key),MobileOS="ETC",
        MobileApp="OurDailyNews",_type="json",areaCode=code,
        eventStartDate=(sat-timedelta(days=180)).strftime("%Y%m%d"),
        eventEndDate=sun.strftime("%Y%m%d"),numOfRows=100,pageNo=1,arrange="S"))
    response=raw["response"]
    if str(response["header"]["resultCode"]) not in ("0000","00"): raise ValueError("TourAPI error")
    body=response["body"]
    items=body.get("items") or {}
    items=items.get("item",[]) if isinstance(items,dict) else []
    if isinstance(items,dict): items=[items]
    out=[]
    for x in items:
        start,end=tour_day(x.get("eventstartdate")),tour_day(x.get("eventenddate"))
        ident=clean(x.get("contentid"),32)
        if not start or not end or not ident.isdigit() or start>sun.isoformat() or end<sat.isoformat(): continue
        title=clean(x.get("title"),120)
        if not title: continue
        out.append(dict(id="tour-"+ident,region=region,title=title,category="행사",setting="unknown",
             area=clean(x.get("addr1")),plan="행사 관람 · 근처 카페 · 식사",
             budget=None,source="한국관광공사 TourAPI",start=start,end=end,tour_id=ident))
    return out[:30], int(body.get("totalCount",0) or 0)>100

def collect(today, previous, offline=False):
    sat,sun=weekend(today)
    stamp=datetime.now(KST).isoformat(timespec="seconds")
    data=dict(version=1,date=today.isoformat(),updated_at=stamp,weekend=[sat.isoformat(),sun.isoformat()],
              weather={},events_status={},items=seeds(),weather_source="Open-Meteo")
    key=os.getenv("TOUR_API_KEY","").strip()
    if offline:
        data["events_status"]={r:"미설정" for r in REGIONS}; return data
    # Existing daily deployment may happen twice. Reuse same-day successful data.
    same=previous.get("date")==data["date"] and previous.get("weekend")==data["weekend"]
    with ThreadPoolExecutor(max_workers=6) as pool:
        wf={r:pool.submit(weather,r,sat,sun) for r in REGIONS if not (same and previous.get("weather",{}).get(r))}
        ef={r:pool.submit(events,r,sat,sun,key) for r in REGIONS if key and not (same and previous.get("events_status",{}).get(r) in ("수집 완료","일부 수집"))}
        for r in REGIONS:
            if r in wf:
                try: data["weather"][r]=wf[r].result()
                except Exception: data["weather"][r]={}; print(f"{r} 날씨 수집 실패")
            else: data["weather"][r]=previous.get("weather",{}).get(r,{})
            old_status=previous.get("events_status",{}).get(r)
            if r in ef:
                try:
                    rows,partial=ef[r].result(); data["items"].extend(rows)
                    data["events_status"][r]="일부 수집" if partial else "수집 완료"; continue
                except Exception: print(f"{r} 관광 행사 API 수집 실패")
            if same and old_status in ("수집 완료","일부 수집"):
                data["events_status"][r]=old_status
                data["items"].extend(x for x in previous.get("items",[]) if x.get("region")==r and x.get("source")=="한국관광공사 TourAPI")
            else: data["events_status"][r]="연결 실패" if key else "미설정"
    data["items"]=list({x["id"]:x for x in data["items"]}.values())
    return data

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--offline",action="store_true")
    args=parser.parse_args()
    prev={}
    base=os.getenv("PAGES_BASE_URL","").rstrip("/")
    if not args.offline and urlsplit(base).scheme=="https":
        try:
            prev=get_json(base+"/date_data.json",{"refresh":os.getenv("GITHUB_RUN_ID","")})
            if not isinstance(prev,dict) or prev.get("version")!=1: prev={}
        except Exception: print("이전 데이트 파일 없음 또는 조회 실패")
    today=datetime.now(KST).date()
    data=collect(today,prev,args.offline)
    out=ROOT/"date_data.json"
    tmp=out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(out)
    print(f"데이트 후보 {len(data['items'])}개 / Gemini 호출 0회")
if __name__=="__main__":
    main()
