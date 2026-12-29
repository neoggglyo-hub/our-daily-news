"""Weekend recommendations, without AI. Only public tourism/weather data is emitted."""
import argparse
import json
import os
import math
import time
import socket
import xml.etree.ElementTree as ET
from urllib.error import HTTPError, URLError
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
TOUR_INTERVAL = 1.0
TOUR_RETRY_DELAY = 3.0
TOUR_ERROR_LABELS = {
    "01":"API 내부 처리 오류", "02":"DB 오류", "03":"데이터 없음",
    "04":"HTTP 오류", "05":"서비스 시간 초과", "10":"잘못된 요청 파라미터",
    "11":"필수 파라미터 누락", "12":"서비스 없음 또는 폐기",
    "20":"API 이용 권한/인증키 확인 필요", "21":"일시적으로 사용할 수 없는 인증키",
    "22":"일일 호출 한도 초과", "23":"초당 호출 한도 초과",
    "29":"호출 IP 차단", "30":"미등록 인증키", "31":"인증키 사용 기한 만료",
}
TRANSIENT_TOUR_CODES = {"01","02","04","05","21","23"}

class TourAPIError(Exception):
    def __init__(self, label, retryable=False):
        super().__init__(label)
        self.label = label
        self.retryable = retryable

def normalize_tour_code(value):
    value = str(value if value is not None else "").strip()
    # Only short numeric provider codes are retained, not arbitrary response text.
    if value.isascii() and value.isdigit() and len(value)<=4:
        return str(int(value)).zfill(2)
    return None

def api_error(code):
    code = normalize_tour_code(code)
    if code in TOUR_ERROR_LABELS:
        return TourAPIError(f"API 코드 {code} ({TOUR_ERROR_LABELS[code]})",code in TRANSIENT_TOUR_CODES)
    return TourAPIError("API 응답 오류 (미등록/비표준 코드)")

def gateway_json_code(obj):
    if not isinstance(obj,dict): return None
    for envelope in (obj.get("response"),obj.get("OpenAPI_ServiceResponse"),obj):
        if not isinstance(envelope,dict): continue
        for head in (envelope.get("header"),envelope.get("cmmMsgHeader"),envelope):
            if not isinstance(head,dict): continue
            for name in ("returnReasonCode","resultCode","errorCode"):
                if name in head: return normalize_tour_code(head[name])
    return None

def gateway_code(raw):
    # data.go.kr can send XML error envelopes even when _type=json.
    # Never log the body, full URL, exception message or serviceKey.
    raw = raw[:65536]
    if raw.lstrip().startswith(b"<"):
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            return None
        try:
            root=ET.fromstring(raw)
            for tag in ("returnReasonCode","resultCode","errorCode"):
                for el in root.iter():
                    if el.tag.rsplit("}",1)[-1]==tag:
                        return normalize_tour_code(el.text)
        except (ET.ParseError, ValueError):
            return None
    try:
        return gateway_json_code(json.loads(raw))
    except (ValueError,UnicodeError):
        return None

def safe_failure(exc):
    if isinstance(exc,TourAPIError): return exc
    if isinstance(exc,HTTPError):
        status=exc.code
        return TourAPIError(f"HTTP {status}", status==429 or 500<=status<=599)
    if isinstance(exc,(TimeoutError,socket.timeout)):
        return TourAPIError("요청 시간 초과",True)
    if isinstance(exc,URLError):
        # URLError.reason may include the credential-bearing URL; never print it.
        return TourAPIError("네트워크 연결/시간 초과",True)
    if isinstance(exc,(json.JSONDecodeError,UnicodeError,KeyError,TypeError,ValueError,AttributeError)):
        return TourAPIError("응답 형식 오류",True)
    return TourAPIError("수집 처리 오류")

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
    is_tour=url.startswith(TOUR+"/")
    if params: url += "?" + urlencode(params)
    try:
        with urlopen(Request(url,headers={"User-Agent":"OurDailyNews/1.0"}),timeout=12) as r:
            if urlsplit(r.geturl()).scheme != "https": raise ValueError("HTTPS required")
            data=r.read(3_000_001)
            if len(data)>3_000_000: raise ValueError("response limit")
    except HTTPError as exc:
        if is_tour:
            try: code=gateway_code(exc.read(65536))
            except Exception: code=None
            if code=="03":
                return {"response":{"header":{"resultCode":"03"},"body":{"totalCount":0,"items":""}}}
            if code and code!="00": raise api_error(code) from None
            raise safe_failure(exc) from None
        raise
    if is_tour and data.lstrip().startswith(b"<"):
        code=gateway_code(data)
        if code=="03":
            return {"response":{"header":{"resultCode":"03"},"body":{"totalCount":0,"items":""}}}
        if code and code!="00": raise api_error(code)
        raise TourAPIError("JSON 대신 XML 응답 수신 (형식 확인 필요)",True)
    try:
        return json.loads(data)
    except (ValueError,UnicodeError):
        if is_tour: raise TourAPIError("JSON 응답 분석 실패",True) from None
        raise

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
    code=gateway_json_code(raw)
    if code=="03": return [],False
    if code and code!="00": raise api_error(code)
    response=raw["response"]
    result=normalize_tour_code(response["header"]["resultCode"])
    if result=="03": return [],False
    if result!="00": raise api_error(response["header"]["resultCode"])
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
    print(f"주말 행사 조회: {sat.isoformat()} ~ {sun.isoformat()} / "
          + ("TOUR_API_KEY 설정됨 (값 비공개)" if key else "TOUR_API_KEY 미설정"))
    same=previous.get("date")==data["date"] and previous.get("weekend")==data["weekend"]
    # Weather requests can run independently; all TourAPI calls are sequential.
    with ThreadPoolExecutor(max_workers=3) as pool:
        wf={r:pool.submit(weather,r,sat,sun) for r in REGIONS if not (same and previous.get("weather",{}).get(r))}
        last_call_finished=None
        for r in REGIONS:
            old_status=previous.get("events_status",{}).get(r)
            if same and old_status in ("수집 완료","일부 수집"):
                cached=[x for x in previous.get("items",[]) if x.get("region")==r and x.get("source")=="한국관광공사 TourAPI"]
                data["events_status"][r]=old_status
                data["items"].extend(cached)
                print(f"{r} 관광 행사: 당일 캐시 {len(cached)}건 ({old_status})")
                continue
            if not key:
                data["events_status"][r]="미설정"
                print(f"{r} 관광 행사: 인증키 미설정")
                continue
            for attempt in range(1,3):
                if last_call_finished is not None:
                    delay=TOUR_INTERVAL-(time.monotonic()-last_call_finished)
                    if delay>0: time.sleep(delay)
                try:
                    rows,partial=events(r,sat,sun,key)
                    data["items"].extend(rows)
                    data["events_status"][r]="일부 수집" if partial else "수집 완료"
                    print(f"{r} 관광 행사: API 성공 / 주말 후보 {len(rows)}건"
                          + (" (조회 결과 일부)" if partial else ""))
                    break
                except Exception as exc:
                    error=safe_failure(exc)
                    print(f"{r} 관광 행사 API 수집 실패 [{attempt}/2]: {error.label}")
                    if not error.retryable or attempt==2:
                        data["events_status"][r]="연결 실패"
                        break
                    print(f"{r} 관광 행사: 일시적 오류로 1회 재시도")
                    time.sleep(TOUR_RETRY_DELAY)
                finally:
                    last_call_finished=time.monotonic()
        for r in REGIONS:
            if r in wf:
                try:
                    data["weather"][r]=wf[r].result()
                    print(f"{r} 날씨: {len(data['weather'][r])}일 수집")
                except Exception as exc:
                    data["weather"][r]={}
                    print(f"{r} 날씨 수집 실패: {safe_failure(exc).label}")
            else:
                data["weather"][r]=previous.get("weather",{}).get(r,{})
                print(f"{r} 날씨: 당일 캐시 {len(data['weather'][r])}일")
    data["items"]=list({x["id"]:x for x in data["items"]}.values())
    event_count=sum(x.get("source")=="한국관광공사 TourAPI" for x in data["items"])
    print(f"수집 결과: 기본 장소 {len(SEEDS)}개 / 주말 행사 {event_count}개")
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
