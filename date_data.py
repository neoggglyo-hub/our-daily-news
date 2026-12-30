"""Nationwide date recommendations from public tourism/weather data; no AI."""
import argparse
import hashlib
import json
import os
import math
import re
from html import unescape
import time
import socket
import http.client
import gzip
import io
import ssl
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
# Weather coordinates: Geomdan district office, Euljiro 3-ga, Dongan district office.
REGIONS = {"인천": (2, 37.5915, 126.68164), "서울": (1, 37.56626, 126.9912), "경기": (31, 37.39251, 126.95131),
    "부산": (6,35.1796,129.0756), "대구": (4,35.8714,128.6014), "대전": (3,36.3504,127.3845),
    "광주": (5,35.1595,126.8526), "울산": (7,35.5384,129.3114), "세종": (8,36.4801,127.289),
    "강원": (32,37.8813,127.7298), "충북": (33,36.6424,127.489), "충남": (34,36.6588,126.6728),
    "전북": (37,35.8242,127.148), "전남": (38,34.8161,126.4629), "경북": (35,36.5684,128.7294),
    "경남": (36,35.227,128.6811), "제주": (39,33.4996,126.5312)}
METRO=("인천","서울","경기")
REGION_BY_CODE={str(v[0]):k for k,v in REGIONS.items()}
PREFIXES={"서울":"서울","인천":"인천","경기":"경기","부산":"부산","대구":"대구","대전":"대전","광주":"광주",
          "울산":"울산","세종":"세종","강원":"강원","충청북":"충북","충북":"충북","충청남":"충남","충남":"충남",
          "전북":"전북","전라북":"전북","전라남":"전남","전남":"전남","경상북":"경북","경북":"경북","경상남":"경남","경남":"경남","제주":"제주"}
NATIONAL_LIST_LIMIT=14
NATIONAL_TIME_LIMIT=45
EVENT_DAYS=14
WEATHER_BASIS="geomdan-euljiro-dongan-v1"
EVENT_SCHEMA=3
LEGAL_REGION={"인천":"28","서울":"11","경기":"41","부산":"26","대구":"27","대전":"30","광주":"29","울산":"31","세종":"36","강원":"51","충북":"43","충남":"44","전북":"52","전남":"46","경북":"47","경남":"48","제주":"50"}
LEGAL_REGION_BY_CODE={v:k for k,v in LEGAL_REGION.items()}
# One date-bounded fallback verified against the festival's official 2026-27 notice.
# Automatically expires; never treated as a fresh TourAPI result.
VERIFIED_EVENTS=[dict(id="tour-1095732",tour_id="1095732",region="서울",title="서울빛초롱축제",
    category="행사",setting="outdoor",area="서울 청계천 일대 (청계광장~삼일교)",lat=37.569194,lon=126.977583,
    plan="빛 조형물 관람 · 청계천 야간 산책 · 근처 카페",budget=None,source="서울시 공식 행사 안내",
    source_url="https://festival.seoul.go.kr/festival/main/festivalView.do?festacode=983&hl=ko-KR",
    start="2026-12-11",end="2027-01-31",place_type="15",
    reason="저녁 18시~23시 청계천 일대의 빛 조형물과 미디어아트를 함께 관람할 수 있는 기간 한정 행사예요. 방문 전 공식 안내를 확인하세요.")]

def plain_title(value):
    return isinstance(value,str) and bool(value.strip()) and not re.search(r"[()\[\]{}（）［］【】〈〉《》「」『』]",value)
def event_region(row):
    legal=LEGAL_REGION_BY_CODE.get(str(row.get("lDongRegnCd") or row.get("ldongregncd") or ""))
    if legal: return legal
    addr=str(row.get("addr1","")).strip()
    actual=next((region for prefix,region in PREFIXES.items() if addr.startswith(prefix)),None)
    return actual or REGION_BY_CODE.get(str(row.get("areacode","")))

TOUR = "https://apis.data.go.kr/B551011/KorService2"
TOUR_INTERVAL = 1.0
TOUR_RETRY_DELAY = 3.0
# User-approved road address, used only to prioritize nearby public places.
HOME_POINT = {"lat":37.6106603,"lon":126.7027313}
COURSE_LIMIT = 12             # maximum anchors enriched per scheduled run
COURSE_CALL_LIMIT = 36        # includes all supplemental calls
COURSE_TIME_LIMIT = 85        # seconds; an in-flight request may finish afterwards
COURSE_CACHE_DAYS = 14
COURSE_RADIUS_M = 3000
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
    """Only fixed, safe diagnostic labels may be printed."""
    def __init__(self, label, retryable=False, code=None, kind="other"):
        super().__init__(label)
        self.label = label
        self.retryable = retryable
        self.code = code
        self.kind = kind


def normalize_tour_code(value):
    value = str(value if value is not None else "").strip()
    if value.isascii() and value.isdigit() and len(value)<=4:
        return str(int(value)).zfill(2)
    return None


# Some gateways return symbolic codes instead of numeric codes. Never print
# unknown provider strings: the response may contain a secret or URL.
SYMBOLIC_CODES = {
    "NORMAL_SERVICE": "00", "NORMAL_SERVICE.": "00", "NORMAL SERVICE": "00", "NORMAL SERVICE.": "00", "NO_ERROR": "00",
    "APPLICATION_ERROR": "01", "DB_ERROR": "02", "NODATA_ERROR": "03",
    "NO_DATA": "03", "HTTP_ERROR": "04", "SERVICETIME_OUT": "05",
    "INVALID_REQUEST_PARAMETER_ERROR": "10", "NO_MANDATORY_REQUEST_PARAMETERS_ERROR": "11",
    "NO_OPENAPI_SERVICE_ERROR": "12", "SERVICE_ACCESS_DENIED_ERROR": "20",
    "TEMPORARILY_DISABLE_THE_SERVICEKEY_ERROR": "21",
    "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR": "22",
    "LIMITED_NUMBER_OF_SERVICE_REQUESTS_PER_SECOND_EXCEEDS_ERROR": "23",
    "SERVICE_KEY_IS_NOT_REGISTERED_ERROR": "30", "DEADLINE_HAS_EXPIRED_ERROR": "31",
    "UNREGISTERED_IP_ERROR": "29",
}
GLOBAL_STOP_CODES={"20","22","23","29","30","31"}


def normalized_code(value):
    return normalize_tour_code(value) or SYMBOLIC_CODES.get(str(value or "").strip().upper())


def api_error(code):
    code = normalized_code(code)
    if code in TOUR_ERROR_LABELS:
        return TourAPIError(f"API 코드 {code} ({TOUR_ERROR_LABELS[code]})",code in TRANSIENT_TOUR_CODES,code,
                            "auth" if code in {"20","21","29","30","31"} else "quota" if code in {"22","23"} else "parameter" if code in {"10","11"} else "provider")
    return TourAPIError(f"API 코드 {code} (미등록 결과 코드)" if code else "API 응답 오류 (알 수 없는 결과 코드)",code=code,kind="provider")


def format_error(stage):
    return TourAPIError("응답 형식 오류 · "+stage,True,kind="format")


def gateway_json_code(obj):
    if not isinstance(obj,dict): return None
    for envelope in (obj.get("response"),obj.get("OpenAPI_ServiceResponse"),obj):
        if not isinstance(envelope,dict): continue
        for head in (envelope.get("header"),envelope.get("cmmMsgHeader"),envelope):
            if not isinstance(head,dict): continue
            for name in ("returnReasonCode","resultCode","errorCode"):
                if name in head:
                    code=normalized_code(head[name])
                    if code is not None: return code
            for name in ("returnAuthMsg","resultMsg","errMsg","errorMessage"):
                if name in head:
                    code=SYMBOLIC_CODES.get(str(head[name]).strip().upper())
                    if code is not None: return code
    return None


def xml_tree(node):
    """Normalize XML namespaces and repeated elements to a JSON-like object."""
    children=list(node)
    if not children: return (node.text or "").strip()
    grouped={}
    for child in children:
        key=child.tag.rsplit("}",1)[-1]
        grouped.setdefault(key,[]).append(xml_tree(child))
    return {k:values[0] if len(values)==1 else values for k,values in grouped.items()}


def decode_payload(raw):
    if raw.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
                raw=gz.read(3_000_001)
            if len(raw)>3_000_000: raise format_error("압축 해제 응답 3MB 초과")
        except (OSError,EOFError):
            raise format_error("압축 응답 해제 실패") from None
    if not raw or not raw.strip(): raise format_error("빈 응답")
    # UTF-8 BOMs appear on some gateways; XML parser handles encoding declarations.
    stripped=raw.lstrip()
    if stripped.startswith(b"\xef\xbb\xbf"): stripped=stripped[3:].lstrip()
    if raw.startswith((b"\xff\xfe",b"\xfe\xff")):
        try: xml_prefix=raw.decode("utf-16").lstrip().startswith("<")
        except UnicodeError: xml_prefix=False
    else: xml_prefix=stripped.startswith(b"<")
    if xml_prefix:
        # Guard against entity expansion, including UTF-16 encoded declarations.
        markup=raw.replace(b"\x00",b"").upper()
        if b"<!DOCTYPE" in markup or b"<!ENTITY" in markup:
            raise format_error("안전하지 않은 XML")
        if re.match(br"<(?:!doctype\s+html|html|head|body)(?:\s|>)",stripped,re.I):
            raise format_error("HTML 응답")
        try:
            node=ET.fromstring(raw)
        except (ET.ParseError,ValueError,LookupError):
            raise format_error("XML 파싱 실패") from None
        tag=node.tag.rsplit("}",1)[-1]
        if tag.lower()=="html": raise format_error("HTML 응답")
        return {tag:xml_tree(node)},"XML"
    try:
        return json.loads(raw),"JSON"
    except (ValueError,UnicodeError):
        # Legacy Korean encodings can be returned by a public-data gateway.
        try: return json.loads(raw.decode("cp949")),"JSON(CP949)"
        except (ValueError,UnicodeError): raise format_error("JSON 파싱 실패") from None


def gateway_code(raw):
    # Used only on HTTP error responses; never log body, URL or serviceKey.
    try:
        obj,_=decode_payload(raw[:65536])
        return gateway_json_code(obj)
    except Exception:
        return None


def safe_failure(exc):
    if isinstance(exc,TourAPIError): return exc
    if isinstance(exc,HTTPError):
        status=exc.code
        kind="auth" if status in (401,403) else "quota" if status==429 else "parameter" if status in (400,422) else "provider"
        return TourAPIError(f"HTTP {status}" + (" · 인증/권한 확인" if kind=="auth" else " · 호출 제한" if kind=="quota" else ""),
                            status==429 or 500<=status<=599,kind=kind)
    if isinstance(exc,(TimeoutError,socket.timeout)):
        return TourAPIError("요청 시간 초과",True,kind="network")
    if isinstance(exc,ssl.SSLError):
        return TourAPIError("TLS 연결 오류",True,kind="network")
    if isinstance(exc,http.client.IncompleteRead):
        return TourAPIError("응답 전송 중단 (IncompleteRead)",True,kind="network")
    if isinstance(exc,(http.client.RemoteDisconnected,ConnectionError)):
        return TourAPIError("서버 연결 종료/재설정",True,kind="network")
    if isinstance(exc,URLError):
        return TourAPIError("네트워크 연결/시간 초과",True,kind="network")
    if isinstance(exc,(http.client.HTTPException,OSError)):
        return TourAPIError("네트워크 또는 HTTP 전송 오류",True,kind="network")
    if isinstance(exc,(json.JSONDecodeError,UnicodeError,ET.ParseError)):
        return format_error("데이터 디코딩 실패")
    if isinstance(exc,(KeyError,TypeError,ValueError,AttributeError,IndexError)):
        return format_error(type(exc).__name__)
    # The type is a fixed local exception class where possible, never str(exc).
    known_type=next((t.__name__ for t in (NameError,RuntimeError,ArithmeticError,AssertionError,ImportError) if isinstance(exc,t)),None)
    return TourAPIError("수집 처리 오류 · "+(known_type or "내부 예외"),kind="internal")


def stop_provider(error):
    return error.code in GLOBAL_STOP_CODES or error.kind in ("auth","quota")


def fetch_public(url,params,timeout=12):
    """Read bounded bytes from official HTTPS endpoints, with safe HTTP diagnostics."""
    try:
        with urlopen(Request(url+"?"+urlencode(params),headers={
            "User-Agent":"OurDailyNews/1.0","Accept":"application/json, application/xml, text/xml, */*",
            "Accept-Encoding":"identity"}),timeout=timeout) as response:
            if urlsplit(response.geturl()).scheme!="https":
                raise TourAPIError("HTTPS 응답이 아님",kind="network")
            raw=response.read(3_000_001)
            if len(raw)>3_000_000: raise format_error("응답 크기 3MB 초과")
    except HTTPError as exc:
        try: code=gateway_code(exc.read(65536))
        except Exception: code=None
        if code=="03": return {"response":{"header":{"resultCode":"03"},"body":{"totalCount":0,"items":[]}}},"오류코드 03"
        if code and code!="00": raise api_error(code) from None
        raise safe_failure(exc) from None
    except (OSError,http.client.HTTPException) as exc:
        raise safe_failure(exc) from None
    obj,fmt=decode_payload(raw)
    code=gateway_json_code(obj)
    if code=="03": return {"response":{"header":{"resultCode":"03"},"body":{"totalCount":0,"items":[]}}},fmt
    if code and code!="00": raise api_error(code)
    return obj,fmt


def to_count(value):
    if isinstance(value,bool): raise format_error("전체 건수 값")
    try:
        n=int(str(value).strip())
        if n<0: raise ValueError
        return n
    except (ValueError,TypeError):
        raise format_error("전체 건수 값") from None


def item_rows(value,row_keys,depth=0):
    """Flatten documented item/object/list variants but reject unknown schemas."""
    if depth>5: raise format_error("목록 중첩 깊이")
    if value is None or value=="": return []
    if isinstance(value,list):
        out=[]
        invalid=0
        for v in value:
            try: out.extend(item_rows(v,row_keys,depth+1))
            except TourAPIError: invalid+=1
        if invalid: raise format_error("목록 항목 구조")
        return out
    if isinstance(value,dict):
        if any(k in value for k in row_keys): return [value]
        if not value: return []
        for k in ("item","items","row","rows","record","records"):
            if k in value: return item_rows(value[k],row_keys,depth+1)
    raise format_error("목록 구조")


def parse_public_rows(obj,row_keys,allow_headerless=False):
    """Return (rows, total or None, pageSize or None), never confuse unknown with empty."""
    code=gateway_json_code(obj)
    if code=="03": return [],0,None
    if code and code!="00": raise api_error(code)
    if not isinstance(obj,dict): raise format_error("최상위 객체")
    response=obj.get("response",obj)
    if not isinstance(response,dict): raise format_error("response 객체")
    header=response.get("header")
    if code is None and header is not None: raise format_error("header 결과 코드")
    if code is None and not allow_headerless: raise format_error("결과 코드 없음")
    body=response.get("body",response if allow_headerless else None)
    if not isinstance(body,dict): raise format_error("body 객체")
    total=next((to_count(body[k]) for k in ("totalCount","total_count","total") if k in body and body[k] not in (None,"")),None)
    page_size=next((to_count(body[k]) for k in ("numOfRows","pageSize","page_size") if k in body and body[k] not in (None,"")),None)
    container=next((body[k] for k in ("items","item","rows","row","records","record") if k in body),None)
    if not any(k in body for k in ("items","item","rows","row","records","record")):
        if total==0 and code=="00": return [],0,page_size
        raise format_error("items 항목 없음")
    rows=item_rows(container,row_keys)
    if code is None and not rows: raise format_error("성공 코드 없는 빈 목록")
    if total==0 and rows: raise format_error("전체 건수와 목록 불일치")
    if total is not None and total<len(rows): raise format_error("전체 건수와 목록 불일치")
    return rows,total,page_size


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
SEED_REASONS = {
    "songdo":"수변 산책과 도심 풍경을 함께 즐기고, 주변 식사나 카페를 이어가기 좋은 코스예요.",
    "incheon-museum":"인천의 역사와 생활 문화를 실내에서 함께 살펴볼 수 있어 궂은 날에도 부담이 적어요.",
    "openport":"근대 건축과 골목 풍경을 걸으며 구경하는 데이트로, 사진 찍기와 카페 방문을 함께 즐길 수 있어요.",
    "seoul-museum":"역사·미술 유물을 함께 관람하고 감상을 나누기 좋은 실내 데이트예요.",
    "seoul-forest":"숲길 산책과 성수동의 카페·식사를 한 번에 즐기기 좋은 조합이에요.",
    "seoul-mmca":"현대미술 전시를 보고 서로의 감상을 나누거나 주변 도심을 산책할 수 있어요.",
    "suwon":"성곽 경치를 걸으며 역사 여행을 즐기고 행궁동에서 식사와 카페를 이어갈 수 있어요.",
    "paju":"예술 공간과 카페를 여유롭게 둘러보는 문화 데이트에 잘 어울려요.",
    "gwacheon":"현대미술 관람을 중심으로 날씨에 덜 구애받는 데이트를 계획하기 좋아요.",
    "goyang":"호수를 따라 걷고 대화를 나누며 여유를 보내기 좋은 야외 코스예요.",
}
PLACE_TYPES = {
    "12": ("관광", "unknown", "관광지 관람 · 주변 산책 또는 휴식", "관광공사에 등록된 관광지예요. 새로운 동네나 명소를 함께 탐방하는 코스로 추천해요."),
    "14": ("문화", "unknown", "문화시설 관람 · 근처 카페", "문화시설을 둘러보고 서로의 감상을 나누는 데이트 후보예요. 전시·운영 정보를 먼저 확인해 보세요."),
    "39": ("맛집·카페", "unknown", "식사 또는 카페 · 가까운 산책 장소", "관광공사에 등록된 음식점으로, 식사나 카페를 중심으로 짧은 데이트를 구성할 수 있어요. 메뉴와 영업일은 확인이 필요해요."),
}

def coords(x):
    try:
        lat,lon=float(x.get("mapy")),float(x.get("mapx"))
        if 32.5<=lat<=39 and 124<=lon<=132:
            return {"lat":lat,"lon":lon}
    except (TypeError, ValueError):
        pass
    return {}

def title_key(s):
    return "".join(c for c in str(s).lower() if c.isalnum())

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
    if url.startswith(TOUR+"/"):
        obj,_=fetch_public(url,params or {},timeout=12)
        return obj
    if params: url += "?" + urlencode(params)
    with urlopen(Request(url,headers={"User-Agent":"OurDailyNews/1.0"}),timeout=12) as r:
        if urlsplit(r.geturl()).scheme != "https": raise ValueError("HTTPS required")
        # A complete nationwide cache can exceed 3 MB; allow a bounded 15 MB.
        limit=15_000_000 if urlsplit(url).path.endswith("/date_data.json") else 3_000_000
        raw=r.read(limit+1)
        if len(raw)>limit: raise format_error("응답 크기 초과")
    return json.loads(raw)

def seeds():
    return [dict(id=i,region=r,title=t,category=c,setting=s,area=a,plan=p,budget=b,
                 source="상시 후보",start="",end="",tour_id="",reason=SEED_REASONS[i])
            for i,r,t,c,s,a,p,b in SEEDS]

def weather_all(today):
    keys=list(REGIONS)
    raw=get_json("https://api.open-meteo.com/v1/forecast",dict(
        latitude=",".join(str(REGIONS[r][1]) for r in keys),
        longitude=",".join(str(REGIONS[r][2]) for r in keys),
        daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        timezone="Asia/Seoul",forecast_days=7))
    if not isinstance(raw,list) or len(raw)!=len(keys): raise ValueError("weather format")
    result={}
    for r,entry in zip(keys,raw):
        dct=entry.get("daily",{}); out={}
        for i,d in enumerate(dct.get("time",[])):
            try:
                vals=[dct[k][i] for k in ("weather_code","temperature_2m_max","temperature_2m_min","precipitation_probability_max")]
                if not all(type(v) in (int,float) and math.isfinite(v) for v in vals): continue
                out[d]=dict(code=int(vals[0]),high=vals[1],low=vals[2],rain=vals[3])
            except (KeyError,IndexError,TypeError): continue
        result[r]=out
    return result

def event_reason(title):
    if any(w in title for w in ("미디어아트","전시","미술","갤러리")):
        return "기간 한정 전시 행사예요. 함께 작품을 관람하고 감상을 나누는 데이트에 추천해요."
    if any(w in title for w in ("빛축제","빛 축제","일루미네이션","야경","불빛")):
        return "빛과 조명을 테마로 한 기간 한정 행사예요. 함께 야경과 사진을 즐기는 코스로 추천해요. 점등 시간을 확인하세요."
    if any(w in title for w in ("공연","콘서트","음악회")):
        return "기간 한정 공연 행사예요. 함께 공연을 감상하는 특별한 데이트 후보로, 예매 여부를 확인하세요."
    if any(w in title for w in ("마켓","장터","플리마켓")):
        return "기간 한정 마켓 행사예요. 작은 가게와 상품을 구경하며 함께 시간을 보내는 코스로 추천해요."
    return "진행 예정 또는 현재 진행 중인 기간 한정 행사예요. 관람 일정과 프로그램을 확인하고 함께 새로운 경험을 해보세요."

def events(region, sat, sun, key):
    where={"lDongRegnCd":LEGAL_REGION[region]} if region in LEGAL_REGION else {}
    # Query recent start dates, then locally check overlap; no upper end-date cutoff
    # so events running beyond the displayed 14 days remain eligible.
    raw=get_json(TOUR+"/searchFestival2",dict(serviceKey=unquote(key),MobileOS="ETC",
        MobileApp="OurDailyNews",_type="json",**where,
        eventStartDate=(sat-timedelta(days=180)).strftime("%Y%m%d"),
        numOfRows=100,pageNo=1,arrange="C"))
    items,total,_=parse_public_rows(raw,("contentid","title"))
    if not items and total: raise format_error("행사 목록 비어 있음")
    out=[]
    for x in items:
        start,end=tour_day(x.get("eventstartdate")),tour_day(x.get("eventenddate"))
        ident=clean(x.get("contentid"),32)
        if not start or not end or not ident.isdigit() or start>sun.isoformat() or end<sat.isoformat(): continue
        title=clean(x.get("title"),120)
        actual=event_region(x) or (region if region in REGIONS else None)
        if not plain_title(x.get("title")) or not actual or (region=="전국" and actual in METRO) or (region in REGIONS and actual!=region): continue
        out.append(dict(id="tour-"+ident,region=actual,title=title,category="행사",setting="unknown",
             area=clean(x.get("addr1")),plan="행사 관람 · 근처 카페 · 식사",
             budget=None,source="한국관광공사 TourAPI",start=start,end=end,tour_id=ident,
             reason=event_reason(title),place_type="15",**coords(x)))
    return out[:30], (total or len(items))>100

def tour_items(endpoint,key,**params):
    raw=get_json(TOUR+"/"+endpoint,dict(serviceKey=unquote(key),MobileOS="ETC",
        MobileApp="OurDailyNews",_type="json",**params))
    row_keys=("contentid","title","infoname","infotext","parking","parkingculture","parkingfood",
              "parkingfee","parkingfeefood","infocenter","infocenterculture","infocenterfood","eventplace",
              "usetime","usetimeculture","opentimefood","restdate","restdateculture","restdatefood")
    rows,total,_=parse_public_rows(raw,row_keys)
    if not rows and total: raise format_error("관광 목록 비어 있음")
    return rows


def places(region,kind,key,week_number):
    category,setting,plan,reason=PLACE_TYPES[kind]
    rows=tour_items("areaBasedList2",key,areaCode=REGIONS[region][0],contentTypeId=kind,
                    numOfRows=100,pageNo=1,arrange="A")
    out=[]
    # Rotate through returned entries weekly instead of always choosing the first few.
    if rows:
        offset=(week_number*15)%len(rows)
        rows=rows[offset:]+rows[:offset]
    for x in rows:
        ident,title=clean(x.get("contentid"),32),clean(x.get("title"),120)
        if not ident.isdigit() or not plain_title(x.get("title")): continue
        point=coords(x)
        if not point: continue
        c,st,p,r=category,setting,plan,reason
        if kind=="12" and any(w in title for w in ("공원","수목원","둘레길","산책로","정원","호수","해변")):
            c,st,p,r="산책","outdoor","산책 · 풍경 감상 · 근처 식사","야외 산책 장소로, 날씨가 좋은 날 풍경을 즐기며 대화하는 데이트에 어울려요."
        if kind=="14" and any(w in title for w in ("박물관","미술관","전시관","기념관","갤러리")):
            st="indoor"
            r="박물관·전시 공간을 중심으로 함께 관람하고 감상을 나누는 코스예요. 운영일과 전시를 확인하세요."
        if kind=="39" and (any(w in title for w in ("카페","커피","베이커리"))):
            p="카페 · 대화 · 가까운 산책 장소"
            r="카페나 디저트를 중심으로 여유롭게 대화하는 데이트 후보예요. 메뉴와 영업일을 확인하세요."
        out.append(dict(id="tour-"+ident,region=region,title=title,category=c,setting=st,
            area=clean(x.get("addr1")),plan=p,budget=None,source="한국관광공사 TourAPI",
            start="",end="",tour_id=ident,reason=r,place_type=kind,**point))
    return out[:15]

def seed_location(seed,key):
    rows=tour_items("searchKeyword2",key,areaCode=REGIONS[seed["region"]][0],
        keyword=seed["title"],numOfRows=20,pageNo=1)
    needle=title_key(seed["title"])
    matches=[x for x in rows if title_key(x.get("title","").split("(")[0])==needle and coords(x)]
    # Only use an unambiguous exact name; otherwise leave map search available.
    if len(matches)!=1: return {}
    x=matches[0]
    ident=clean(x.get("contentid"),32)
    kind=clean(x.get("contenttypeid"),4)
    result=coords(x)
    if ident.isdigit() and kind in ("12","14","15","39"):
        result.update(tour_id=ident,seed_type=kind)
    return result

def distance_km(a,b):
    try:
        la,lo,lb,lob=map(math.radians,(a["lat"],a["lon"],b["lat"],b["lon"]))
        z=math.sin((lb-la)/2)**2+math.cos(la)*math.cos(lb)*math.sin((lob-lo)/2)**2
        return 6371*2*math.asin(math.sqrt(min(1,max(0,z))))
    except (KeyError,TypeError,ValueError):
        return float("inf")

def safe_text(value,n=400):
    text=unescape(str(value or ""))
    text=re.sub(r"<[^>]*>"," ",text)
    text=clean(text,n)
    return "" if text in ("-","정보 없음","정보없음","null","None") else text

def parking_info(x,key,call):
    kind=x.get("seed_type") or x.get("place_type") or ("15" if x.get("start") else "")
    if kind not in ("12","14","15","39") or not str(x.get("tour_id","")).isdigit():
        return None
    rows=call(lambda:tour_items("detailIntro2",key,contentId=x["tour_id"],contentTypeId=kind,numOfRows=10,pageNo=1),"주차 기본")
    intro=rows[0] if rows and isinstance(rows[0],dict) else {}
    parking=safe_text(intro.get({"12":"parking","14":"parkingculture","15":"parking","39":"parkingfood"}[kind]))
    fee=safe_text(intro.get("parkingfee") or intro.get("parkingfeefood"))
    if not fee and parking and re.search(r"무료|유료|[0-9,]+\s*원",parking):
        fee=parking
    partial=False
    # Tourism and events often report rates only in repeatable information.
    if not fee and kind in ("12","14","15"):
        try:
            info=call(lambda:tour_items("detailInfo2",key,contentId=x["tour_id"],contentTypeId=kind,numOfRows=100,pageNo=1),"주차 상세")
        except Exception:
            # Keep successfully fetched introduction even if optional fee lookup fails.
            info=[]
            partial=True
        for row in info:
            name=safe_text(row.get("infoname"))
            value=safe_text(row.get("infotext"))
            if not value or "주차" not in name: continue
            if "요금" in name or "비용" in name:
                fee=fee or value
            else:
                parking=parking or value
                if not fee and re.search(r"무료|유료|[0-9,]+\s*원",value): fee=value
    return {"availability":parking,"fee":fee,"partial":partial}

def nearby_food(x,key,call):
    rows=call(lambda:tour_items("locationBasedList2",key,contentTypeId=39,
        mapX=x["lon"],mapY=x["lat"],radius=COURSE_RADIUS_M,numOfRows=100,pageNo=1,arrange="E"),"주변 음식점")
    out=[]
    seen=set()
    for row in rows:
        ident=clean(row.get("contentid"),32)
        title=safe_text(row.get("title"),120)
        point=coords(row)
        if not ident.isdigit() or ident==str(x.get("tour_id")) or not plain_title(title) or not point: continue
        if title_key(title)==title_key(x["title"]) or ident in seen: continue
        km=distance_km(x,point)
        # No faraway substitutions, even if the provider returns an outlier.
        if not math.isfinite(km) or km>COURSE_RADIUS_M/1000: continue
        seen.add(ident)
        cat=clean(row.get("cat3"),20)
        if cat=="A05020900" or any(w in title for w in ("카페","커피","베이커리","디저트","로스터리","coffee","Coffee","CAFE")):
            group="cafe"
        elif cat.startswith("A0502") or any(w in title for w in ("식당","한정식","국수","칼국수","갈비","고기","초밥","맛집","정식","레스토랑","돈까스","국밥","파스타")):
            group="meal"
        else:
            group="food"
        out.append(dict(title=title,tour_id=ident,area=safe_text(row.get("addr1"),160),
                        kind=group,km=round(km,2),**point))
    out.sort(key=lambda y:(y["km"],y["title"]))
    meal=next((y for y in out if y["kind"]=="meal"),None) or next((y for y in out if y["kind"]=="food"),None)
    cafe=next((y for y in out if y["kind"]=="cafe"),None)
    # If the anchor is a restaurant/cafe itself, omit redundant same-kind stop.
    if x.get("place_type")=="39":
        is_cafe=any(w in x["title"] for w in ("카페","커피","베이커리","디저트"))
        if is_cafe: cafe=None
        else: meal=None
    return [y for y in (meal,cafe) if y is not None]

def fresh_stamp(value,today,days=COURSE_CACHE_DAYS):
    try: return 0 <= (today-date.fromisoformat(value)).days < days
    except (ValueError,TypeError): return False

def enrich_courses(data,previous,today,key,blocked,last_call_finished):
    """Gradually enrich cards in bounded batches. Old public results remain usable."""
    old_by_id={str(x.get("tour_id") or x.get("id")):x for x in previous.get("items",[]) if isinstance(x,dict)}
    for x in data["items"]:
        old=old_by_id.get(str(x.get("tour_id") or x.get("id")),{})
        # Match actual destination, not similarly named businesses.
        if x.get("tour_id") and x.get("tour_id")!=old.get("tour_id"): continue
        if distance_km(x,old)>0.1: continue
        for field in ("parking","parking_checked","nearby","nearby_checked"):
            if field in old and field not in x: x[field]=old[field]
        if isinstance(x.get("nearby"),list):
            valid=[y for y in x["nearby"] if isinstance(y,dict) and plain_title(y.get("title"))]
            if len(valid)!=len(x["nearby"]): x.pop("nearby_checked",None)
            x["nearby"]=valid
    calls=0
    start=time.monotonic()
    stage_failures={}
    stage_skips=set()
    def call(fn,stage):
        nonlocal calls,last_call_finished,blocked
        if blocked or calls>=COURSE_CALL_LIMIT or time.monotonic()-start>=COURSE_TIME_LIMIT:
            raise TourAPIError("추가정보 수집 한도 도달")
        if stage in stage_skips:
            raise TourAPIError(stage+" · 연속 오류로 이번 실행 조회 생략")
        if last_call_finished is not None:
            delay=TOUR_INTERVAL-(time.monotonic()-last_call_finished)
            if delay>0: time.sleep(delay)
        calls+=1
        try:
            result=fn()
            stage_failures[stage]=0
            return result
        except Exception as exc:
            err=safe_failure(exc)
            if stop_provider(err): blocked=True
            stage_failures[stage]=stage_failures.get(stage,0)+1
            if stage_failures[stage]>=2: stage_skips.add(stage)
            print(f"코스 추가정보 [{stage}]: {err.label}")
            if stage in stage_skips: print(f"코스 추가정보 [{stage}]: 연속 2회 오류 · 이번 실행 해당 조회만 중단")
            raise err
        finally:
            last_call_finished=time.monotonic()
    # First existing curated spots, then nearest temporary events & other places.
    candidates=[x for x in data["items"] if math.isfinite(distance_km(x,HOME_POINT))]
    candidates.sort(key=lambda x:(0 if x.get("source")=="상시 후보" else 1 if x.get("start") else 2,distance_km(x,HOME_POINT)))
    candidates=[x for x in candidates if (x.get("tour_id") and not fresh_stamp(x.get("parking_checked"),today)) or not fresh_stamp(x.get("nearby_checked"),today)]
    metro=[x for x in candidates if x["region"] in METRO]
    rest=[x for x in candidates if x["region"] not in METRO]
    # Give distant destinations a share of each run; incomplete courses first.
    rest.sort(key=lambda x:(bool(x.get("nearby_checked") or x.get("parking_checked")),x.get("nearby_checked",""),distance_km(x,HOME_POINT)))
    candidates=metro[:8]+rest[:4]+metro[8:]+rest[4:]
    touched=0
    if key and not blocked:
        for x in candidates:
            if touched>=COURSE_LIMIT or blocked or calls>=COURSE_CALL_LIMIT or time.monotonic()-start>=COURSE_TIME_LIMIT: break
            need_parking=bool(x.get("tour_id")) and not fresh_stamp(x.get("parking_checked"),today)
            need_nearby=not fresh_stamp(x.get("nearby_checked"),today)
            if not (need_parking or need_nearby): continue
            touched+=1
            # Collect nearby first so a missing parking field doesn't block a whole course.
            if need_nearby:
                try:
                    x["nearby"]=nearby_food(x,key,call)
                    x["nearby_checked"]=today.isoformat()
                except Exception: pass
            if need_parking and not blocked:
                try:
                    value=parking_info(x,key,call)
                    if value is not None:
                        partial=value.pop("partial",False)
                        prior=x.get("parking") if isinstance(x.get("parking"),dict) else {}
                        x["parking"]={k:(value.get(k) or (prior or {}).get(k,"")) for k in ("availability","fee")} if partial else value
                        if not partial: x["parking_checked"]=today.isoformat()
                except Exception: pass
    data["course_calls"]=calls
    data["course_status"]={"nearby":sum(bool(x.get("nearby_checked")) for x in data["items"]),
                           "parking":sum(bool(x.get("parking_checked")) for x in data["items"])}
    print(f"코스 추가정보: {calls}회 / 주변 음식점 조회 {data['course_status']['nearby']}개 / 주차 조회 {data['course_status']['parking']}개")

def append_verified_events(data,today,last):
    for x in VERIFIED_EVENTS:
        if x["start"]>last.isoformat() or x["end"]<today.isoformat(): continue
        if any(y.get("tour_id")==x["tour_id"] or (y.get("region")==x["region"] and y.get("start") and title_key(x["title"]) in title_key(y.get("title",""))) for y in data["items"]): continue
        data["items"].append(dict(x))


# Additional free public feeds, using the existing data.go.kr key. Independent
# of TourAPI failures/quotas. At most 4 extra requests per automatic day.
LOCAL_FEEDS = {
    "festival": ("지자체 문화축제", "https://api.data.go.kr/openapi/tn_pubr_public_cltur_fstvl_api", "https://www.data.go.kr/data/15013104/standard.do"),
    "performance": ("지자체 공연행사", "https://api.data.go.kr/openapi/tn_pubr_public_pblprfr_event_info_api", "https://www.data.go.kr/data/15013106/standard.do"),
}
LOCAL_LIMIT=100 # maximum retained events per feed (after applying region/date filters)
LOCAL_CACHE_DAYS=14
LOCAL_OK_STATUSES={"수집 완료","순차 수집","일부 수집"}
LOCAL_KEY_NAMES={
    "festival":"CULTURE_FESTIVAL_API_KEY",
    "performance":"CULTURE_PERFORMANCE_API_KEY",
}

def local_credentials(feed,tour_key):
    name=LOCAL_KEY_NAMES[feed]
    key=os.getenv(name,"").strip()
    return (key,name) if key else (tour_key,"TOUR_API_KEY")

def local_payload(url, params):
    obj,fmt=fetch_public(url,params,timeout=10)
    return obj,fmt


def local_day(value):
    return tour_day(value) or day(value)

def local_region(*values):
    for value in values:
        v=clean(value)
        for prefix,r in PREFIXES.items():
            if v.startswith(prefix): return r
    return None

def local_coords(lat,lon):
    return coords({"mapy":lat,"mapx":lon})

def local_event(feed,row,today,last):
    name,_,source_url=LOCAL_FEEDS[feed]
    festival=feed=="festival"
    title=row.get("fstvlNm" if festival else "eventNm")
    venue=clean(row.get("opar"))
    addr=clean(row.get("rdnmadr") or row.get("lnmadr"))
    region=local_region(addr,row.get("lnmadr"),venue)
    # Do not infer the event location from the organizer's address.
    area=" · ".join(filter(None,[addr,venue]))
    start=local_day(row.get("fstvlStartDate" if festival else "eventStartDate"))
    end=local_day(row.get("fstvlEndDate" if festival else "eventEndDate"))
    genre="축제" if festival else "공연·문화행사"
    agency=clean(row.get("auspcInsttNm") or row.get("mnnstNm"),100)
    fee=clean(row.get("chrgeInfo") or row.get("admfee"),100)
    point=local_coords(row.get("latitude"),row.get("longitude"))
    if region not in METRO or not plain_title(title) or not start or not end or end<start or end<today.isoformat() or start>last.isoformat():
        return None
    title=clean(title,120)
    # Distinct event dates/venues get distinct IDs; stable across refreshes.
    ident=hashlib.sha256("|".join([feed,region,title_key(title),title_key(venue),start,end]).encode()).hexdigest()[:24]
    setting="unknown"
    if "전시" in genre or "전시" in title: reason=event_reason("전시 "+title)
    elif "공연" in genre or "음악" in genre: reason=event_reason("공연 "+title)
    else: reason=event_reason(title)
    parking=None
    if feed=="performance":
        raw=clean(row.get("prkplceYn") or row.get("parkingYn")).upper()
        if raw in ("Y","예","있음"): parking={"availability":"주차장 보유 · 제공 자료 기준","fee":""}
        elif raw in ("N","아니오","없음"): parking={"availability":"주차장 미보유 · 제공 자료 기준","fee":""}
    x=dict(id="local-"+ident,local_feed=feed,region=region,title=title,category="행사",setting=setting,
          area=area,venue=venue,plan="행사 관람 · 근처 카페 · 식사",budget=None,source=name,
          source_url=source_url,agency=agency,event_genre=genre,admission=safe_text(fee,100),
          start=start,end=end,reason=reason,place_type="15",local_seen=today.isoformat(),**point)
    if parking: x["parking"]=parking
    return x

def local_page(feed,key,page,today,last,page_size=500,request_type="json"):
    _,url,_=LOCAL_FEEDS[feed]
    params=dict(serviceKey=unquote(key),pageNo=page,numOfRows=page_size,type=request_type)
    raw,fmt=local_payload(url,params)
    names=("fstvlNm",) if feed=="festival" else ("eventNm",)
    try:
        rows,total,reported_size=parse_public_rows(raw,names,allow_headerless=True)
    except TourAPIError as exc:
        # The format label is internally generated, not response-provided text.
        raise TourAPIError(f"{exc.label} · {fmt}",exc.retryable,exc.code,exc.kind) from None
    if rows and not any(isinstance(row,dict) and any(k in row for k in names) for row in rows):
        raise format_error("행사명 필드 없음")
    if not rows and total and (page==1 or (page-1)*page_size<total):
        raise format_error("조회 범위 내 목록 비어 있음")
    result=[x for row in rows if isinstance(row,dict) and (x:=local_event(feed,row,today,last))]
    # Respect the server's reported page size, or infer a clamp only on a non-final full page.
    actual=reported_size if reported_size and reported_size<=page_size else page_size
    if page==1 and len(rows) and total is not None and total>len(rows):
        actual=min(actual,len(rows))
    actual=max(1,actual)
    print(f"{feed} 응답: {fmt} / 페이지 {page} / 원본 {len(rows)}건 / 기간·지역 일치 {len(result)}건")
    return result,total,len(rows),actual


LOCAL_PARSER_VERSION=3
LOCAL_PAGE_SIZE=500
LOCAL_FALLBACK_PAGE_SIZE=100

def cached_local_rows(feed,old,today,last):
    if not isinstance(old,dict): return []
    rows=old.get("items",[])
    if not isinstance(rows,list): return []
    return [x for x in rows if isinstance(x,dict) and x.get("local_feed")==feed
            and isinstance(x.get("id"),str) and plain_title(x.get("title")) and x.get("region") in METRO
            and day(x.get("start")) and day(x.get("end")) and x["start"]<=last.isoformat() and x["end"]>=today.isoformat()
            and fresh_stamp(x.get("local_seen"),today,LOCAL_CACHE_DAYS)]


def local_feed_refresh(feed,key,today,last,previous,manual_retry=False):
    old=previous.get("local_events_cache",{}).get(feed,{})
    if not isinstance(old,dict): old={}
    old_rows=cached_local_rows(feed,old,today,last)
    # Recheck once on upgrade, even if v8.2 failed earlier today.
    current_parser=old.get("parser_version")==LOCAL_PARSER_VERSION
    if current_parser and old.get("attempted")==today.isoformat() and (not manual_retry or (old.get("status") in LOCAL_OK_STATUSES and not old.get("failed_page"))):
        return {**old,"items":old_rows}
    request_type=old.get("request_type") if current_parser and old.get("request_type") in ("json","xml") else "json"
    size=old.get("page_size",LOCAL_PAGE_SIZE) if current_parser else LOCAL_PAGE_SIZE
    if type(size) is not int or not 1<=size<=LOCAL_PAGE_SIZE: size=LOCAL_PAGE_SIZE
    page=old.get("next_page",1) if current_parser else 1
    if type(page) is not int or not 1<=page<=100000: page=1
    seen={x["id"]:x for x in old_rows}
    calls=0
    status="미설정"
    successful=0
    failed_page=False
    if key:
        status="일부 수집"
        while calls<2:
            calls+=1
            try:
                rows,total,count,actual=local_page(feed,key,page,today,last,size,request_type)
                successful+=1
                # A confirmed complete dataset may replace prior rows. Partial pages never do.
                if page==1 and total is not None and total<=count: seen={}
                seen.update({x["id"]:x for x in rows})
                if actual!=size:
                    # Clamp changes page boundaries: restart at page 1 if not already there.
                    size=actual
                    if page>1:
                        page=1
                        status="순차 수집"
                        break
                finished=(count==0 or (total is not None and (page-1)*size+count>=total)
                          or (total is None and count<size))
                if finished:
                    status="수집 완료" if page==1 else "순차 수집"
                    page=1
                    break
                status="순차 수집"
                page+=1
            except Exception as exc:
                err=safe_failure(exc)
                print(f"{feed} 추가 문화행사 오류 [요청 {calls}/2 · {request_type.upper()} · 페이지 {page}]: {err.label}")
                # Only retry an appropriate failure, within the same original two-call budget.
                if calls<2 and not successful and (err.kind in ("format","parameter") or err.retryable) and not stop_provider(err):
                    if err.kind in ("format","parameter"):
                        request_type="xml" if request_type=="json" else "json"
                        size=LOCAL_FALLBACK_PAGE_SIZE
                        page=1
                        print(f"{feed}: {request_type.upper()} / {size}건 방식으로 1회 재시도")
                    else:
                        time.sleep(1)
                        print(f"{feed}: 일시적 연결 오류로 1회 재시도")
                    continue
                failed_page=True
                status="일부 수집" if successful else ("이전 자료 · API 확인 필요" if seen else "API 이용권한/연결 확인 필요")
                break
    items=sorted(seen.values(),key=lambda x:(distance_km(x,HOME_POINT),x["start"],x["title"]))[:LOCAL_LIMIT]
    print(f"{feed} 추가 문화행사: {status} / {len(items)}건 / {calls}회")
    return dict(items=items,status=status,attempted=today.isoformat(),next_page=page,calls=calls,
                parser_version=LOCAL_PARSER_VERSION,request_type=request_type,page_size=size,failed_page=failed_page)


def collect_local_events(today,last,previous,key):
    # Independent requests in parallel, at most two sequential per feed.
    manual_retry=os.getenv("DATE_RETRY_LOCAL_EVENTS","").lower()=="true"
    with ThreadPoolExecutor(max_workers=len(LOCAL_FEEDS)) as pool:
        jobs={}
        for feed in LOCAL_FEEDS:
            feed_key,key_name=local_credentials(feed,key)
            print(f"{feed} 인증: {key_name} ({'설정됨' if feed_key else '미설정'}, 값 비공개)")
            jobs[feed]=pool.submit(local_feed_refresh,feed,feed_key,today,last,previous,manual_retry)
        cache={}
        for feed,job in jobs.items():
            try: cache[feed]=job.result()
            except Exception:
                print(f"{feed} 추가 문화행사: 수집 실패")
                old=previous.get("local_events_cache",{}).get(feed,{})
                kept=cached_local_rows(feed,old,today,last)
                cache[feed]=dict(items=kept,status="이전 자료 · API 확인 필요" if kept else "수집 실패",
                                 attempted=today.isoformat(),next_page=1,calls=0,parser_version=LOCAL_PARSER_VERSION)
    ok=sum(v["status"] in LOCAL_OK_STATUSES for v in cache.values())
    print(f"추가 공공 문화행사 조회: {ok}/{len(LOCAL_FEEDS)}개 완료 (v8.3)")
    return cache

def same_event(a,b):
    return (bool(a.get("start") and b.get("start")) and a["region"]==b["region"]
            and title_key(a["title"])==title_key(b["title"])
            and a["start"]<=b.get("end","") and b["start"]<=a.get("end","")
            and (distance_km(a,b)<=1 or not (a.get("lat") and b.get("lat"))
                 or title_key(a.get("venue"))==title_key(b.get("venue"))!=""))

def merge_event(a,b):
    # Prefer TourAPI ID/coordinates for existing courses; preserve additional facts.
    for k in ("venue","agency","admission","event_genre","source_url","parking"):
        if not a.get(k) and b.get(k): a[k]=b[k]
    if not a.get("lat") and b.get("lat"): a.update(lat=b["lat"],lon=b["lon"])
    labels=list(dict.fromkeys([*(a.get("sources") or [a.get("source","")]),*(b.get("sources") or [b.get("source","")])]))
    a["sources"]=[v for v in labels if v]


def offline_collect(data,previous,today,last):
    """Keep only still-usable previous public candidates if this run falls back."""
    items={x["id"]:x for x in data["items"]}
    for x in previous.get("items",[]):
        if not isinstance(x,dict) or not isinstance(x.get("id"),str) or not plain_title(x.get("title")) or x.get("region") not in REGIONS:
            continue
        if x.get("local_feed") and x["local_feed"] not in LOCAL_FEEDS: continue
        if x.get("start"):
            if not day(x.get("start")) or not day(x.get("end")) or x["start"]>last.isoformat() or x["end"]<today.isoformat():
                continue
            if x.get("local_feed") and not fresh_stamp(x.get("local_seen"),today,LOCAL_CACHE_DAYS): continue
        items[x["id"]]=x
    data["items"]=list(items.values())
    data["weather"]={r:{d:v for d,v in previous.get("weather",{}).get(r,{}).items() if d>=today.isoformat()}
                     for r in REGIONS if r not in METRO or previous.get("weather_basis")==WEATHER_BASIS}
    data["events_status"]={r:"이전 자료" if any(x.get("start") and not x.get("local_feed") and (x["region"]==r if r!="전국" else x["region"] not in METRO) for x in data["items"]) else "미확인" for r in (*METRO,"전국")}
    data["places_refreshed"]=dict(previous.get("places_refreshed",{}))
    data["places_status"]={k:"이전 자료" for k in previous.get("places_status",{})}
    cache={}
    for feed in LOCAL_FEEDS:
        old=previous.get("local_events_cache",{}).get(feed,{})
        if not isinstance(old,dict): old={}
        kept=cached_local_rows(feed,old,today,last)
        cache[feed]={**old,"items":kept,"status":"이전 자료 · API 확인 필요" if kept else "미확인","attempted":"","calls":0}
    data["local_events_cache"]=cache
    data["local_events_status"]={f:v["status"] for f,v in cache.items()}
    data["local_event_count"]=sum(bool(x.get("local_feed") or x.get("sources")) for x in data["items"] if x.get("start"))
    append_verified_events(data,today,last)
    data["course_calls"]=0
    data["course_status"]={"nearby":sum(bool(x.get("nearby_checked")) for x in data["items"]),
                           "parking":sum(bool(x.get("parking_checked")) for x in data["items"])}
    print(f"오프라인 보호 모드: 이전 공개 자료 및 기본 후보 {len(data['items'])}개 유지 · 신규 API 호출 없음")
    return data


def collect(today, previous, offline=False):
    sat,sun=today,today+timedelta(days=EVENT_DAYS-1)
    stamp=datetime.now(KST).isoformat(timespec="seconds")
    data=dict(version=1,date=today.isoformat(),updated_at=stamp,
              weather={},weather_basis=WEATHER_BASIS,events_schema=EVENT_SCHEMA,events_status={},places_status={},places_refreshed={},event_window=[sat.isoformat(),sun.isoformat()],catalog_week=f"{today.isocalendar().year}-{today.isocalendar().week:02}",catalog_version=2,items=seeds(),weather_source="Open-Meteo")
    key=os.getenv("TOUR_API_KEY","").strip()
    if offline:
        return offline_collect(data,previous,today,sun)
    print(f"데이트 행사 조회: {sat.isoformat()} ~ {sun.isoformat()} / "
          + ("TOUR_API_KEY 설정됨 (값 비공개)" if key else "TOUR_API_KEY 미설정"))
    same=previous.get("date")==data["date"] and previous.get("event_window")==data["event_window"]
    new_cache=previous.get("catalog_version")==2
    same_week=new_cache and previous.get("catalog_week")==data["catalog_week"]
    # Weather requests can run independently; all TourAPI calls are sequential.
    with ThreadPoolExecutor(max_workers=3) as pool:
        wf=None if same and previous.get("weather_basis")==WEATHER_BASIS and all(previous.get("weather",{}).get(r,{}).get(today.isoformat()) for r in REGIONS) else pool.submit(weather_all,today)
        last_call_finished=None
        blocked=False
        for r in (*METRO,"전국"):
            old_status=previous.get("events_status",{}).get(r)
            if same and new_cache and previous.get("events_schema")==EVENT_SCHEMA and old_status in ("수집 완료","일부 수집"):
                cached=[x for x in previous.get("items",[]) if (x.get("region")==r if r!="전국" else x.get("region") not in METRO) and x.get("source")=="한국관광공사 TourAPI" and x.get("start")]
                data["events_status"][r]=old_status
                data["items"].extend(cached)
                print(f"{r} 관광 행사: 당일 캐시 {len(cached)}건 ({old_status})")
                continue
            if not key or blocked:
                data["events_status"][r]="연결 실패" if blocked else "미설정"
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
                    print(f"{r} 관광 행사: API 성공 / 기간 내 후보 {len(rows)}건"
                          + (" (조회 결과 일부)" if partial else ""))
                    break
                except Exception as exc:
                    error=safe_failure(exc)
                    print(f"{r} 관광 행사 API 수집 실패 [{attempt}/2]: {error.label}")
                    if stop_provider(error): blocked=True
                    if not error.retryable or attempt==2:
                        data["events_status"][r]="연결 실패"
                        break
                    print(f"{r} 관광 행사: 일시적 오류로 1회 재시도")
                    time.sleep(TOUR_RETRY_DELAY)
                finally:
                    last_call_finished=time.monotonic()
        for item in previous.get("items",[]):
            if item.get("start") and not item.get("local_feed") and plain_title(item.get("title")) and item.get("end","")>=today.isoformat() and item.get("start","")<=sun.isoformat():
                r=item.get("region"); status=data["events_status"].get(r if r in METRO else "전국")
                if status!="수집 완료": data["items"].append(item)
        # Weekly catalog cache; no additional AI calls or new API keys.
        def catalog_call(fn):
            nonlocal last_call_finished, blocked
            for attempt in range(2):
                if last_call_finished is not None:
                    delay=TOUR_INTERVAL-(time.monotonic()-last_call_finished)
                    if delay>0: time.sleep(delay)
                try:
                    return fn()
                except Exception as exc:
                    error=safe_failure(exc)
                    print("상시 장소 API: "+error.label)
                    if stop_provider(error): blocked=True
                    if not error.retryable or attempt: raise error
                    time.sleep(TOUR_RETRY_DELAY)
                finally:
                    last_call_finished=time.monotonic()
        old_items=previous.get("items",[])
        prior_refresh=previous.get("places_refreshed",{})
        week=data["catalog_week"]
        national_calls=0
        national_started=None
        national_failures=0
        # First cover all 17 regions with tourist places; then culture and food.
        tasks=[(r,k) for r in METRO for k in PLACE_TYPES]+[(r,k) for k in PLACE_TYPES for r in REGIONS if r not in METRO]
        # Missing/stale national groups before recently collected ones, preserving prior lists.
        def prior_stamp(r,k):
            label=r+"-"+k
            return prior_refresh.get(label) or (previous.get("catalog_week","") if previous.get("places_status",{}).get(label)=="수집 완료" else "")
        tasks=tasks[:9]+sorted(tasks[9:],key=lambda t:prior_stamp(*t))
        for r,kind in tasks:
            label=r+"-"+kind
            old=[x for x in old_items if x.get("region")==r and x.get("place_type")==kind and plain_title(x.get("title"))]
            prev_stamp=prior_stamp(r,kind)
            if prev_stamp: data["places_refreshed"][label]=prev_stamp
            if prev_stamp==week:
                data["items"].extend(old); data["places_status"][label]="수집 완료"; continue
            national=r not in METRO
            if national and national_started is None: national_started=time.monotonic()
            allowed=not national or (national_calls<NATIONAL_LIST_LIMIT and national_failures<3 and time.monotonic()-national_started<NATIONAL_TIME_LIMIT)
            if key and not blocked and allowed:
                try:
                    if national:
                        # One attempt per new catalogue; bounded separately from existing work.
                        if last_call_finished is not None:
                            delay=TOUR_INTERVAL-(time.monotonic()-last_call_finished)
                            if delay>0: time.sleep(delay)
                        national_calls+=1
                        try: rows=places(r,kind,key,today.isocalendar().week)
                        finally: last_call_finished=time.monotonic()
                    else:
                        rows=catalog_call(lambda: places(r,kind,key,today.isocalendar().week))
                    data["items"].extend(rows)
                    if national: national_failures=0
                    data["places_refreshed"][label]=week
                    data["places_status"][label]="수집 완료"
                    print(f"{label} 상시 장소: {len(rows)}건")
                    continue
                except Exception as exc:
                    err=safe_failure(exc)
                    if stop_provider(err): blocked=True
                    if national: national_failures+=1
                    if national: print(f"{label} 전국 추가 조회: {err.label}")
            data["items"].extend(old)
            data["places_status"][label]="이전 자료" if old else "미확인"
        data["national_calls"]=national_calls
        for seed in data["items"][:len(SEEDS)]:
            old=next((x for x in old_items if x.get("id")==seed["id"]),{})
            if old.get("lat") is not None and old.get("lon") is not None:
                seed.update(lat=old["lat"],lon=old["lon"])
            if old.get("tour_id") and old.get("seed_type"):
                seed.update(tour_id=old["tour_id"],seed_type=old["seed_type"])
            elif same_week and old.get("seed_detail_checked"):
                seed["seed_detail_checked"]=True
            elif key and not blocked:
                try:
                    seed.update(catalog_call(lambda: seed_location(seed,key)))
                    seed["seed_detail_checked"]=True
                except Exception: pass
        if wf is not None:
            try: data["weather"]=wf.result()
            except Exception as exc:
                print("전국 날씨 수집 실패: "+safe_failure(exc).label)
                data["weather"]={r:previous.get("weather",{}).get(r,{}) for r in REGIONS if r not in METRO or previous.get("weather_basis")==WEATHER_BASIS}
        else: data["weather"]=previous.get("weather",{})
    append_verified_events(data,today,sun)
    data["local_events_cache"]=collect_local_events(today,sun,previous,key)
    data["local_events_status"]={f:v["status"] for f,v in data["local_events_cache"].items()}
    for v in data["local_events_cache"].values(): data["items"].extend(v["items"])
    unique=[]
    known_ids=set()
    for x in data["items"]:
        if not plain_title(x.get("title")) or x.get("region") not in REGIONS: continue
        ident=x.get("tour_id") or x["id"]
        if ident in known_ids: continue
        event_duplicate=next((y for y in unique if same_event(x,y)),None) if x.get("start") else None
        if event_duplicate:
            merge_event(event_duplicate,x)
            continue
        duplicate=next((y for y in unique if not x.get("start") and not y.get("start")
                        and x["region"]==y["region"] and title_key(x["title"])==title_key(y["title"])
                        and distance_km(x,y)<=0.1),None)
        if duplicate:
            if not duplicate.get("tour_id") and x.get("tour_id"):
                duplicate.update(tour_id=x["tour_id"],seed_type=x.get("place_type"))
            continue
        unique.append(x)
        known_ids.add(ident)
    data["items"]=unique
    enrich_courses(data,previous,today,key,blocked,last_call_finished)
    data["local_event_count"]=sum(bool(x.get("local_feed") or x.get("sources")) for x in unique if x.get("start"))
    event_count=sum(bool(x.get("start")) for x in data["items"])
    print(f"수집 결과: 상시 장소 {len(data['items'])-event_count}개 / 행사 {event_count}개")
    return data

def valid_previous(obj):
    return isinstance(obj,dict) and obj.get("version")==1 and isinstance(obj.get("items"),list) and all(
        isinstance(obj.get(k,{}),dict) for k in ("weather","local_events_cache","events_status","places_status","places_refreshed"))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--offline",action="store_true")
    args=parser.parse_args()
    prev={}
    base=os.getenv("PAGES_BASE_URL","").rstrip("/")
    snapshot=ROOT/".date_previous.json"
    # Normal run reads the previously published snapshot. If a later failure
    # invokes --offline, restore those bytes without another network request.
    if not args.offline:
        try: snapshot.unlink(missing_ok=True)
        except OSError: pass
        if urlsplit(base).scheme=="https":
            try:
                candidate=get_json(base+"/date_data.json",{"refresh":os.getenv("GITHUB_RUN_ID","")})
                if valid_previous(candidate):
                    prev=candidate
                    snapshot_tmp=snapshot.with_suffix(".tmp")
                    snapshot_tmp.write_text(json.dumps(prev,ensure_ascii=False),encoding="utf-8")
                    snapshot_tmp.replace(snapshot)
            except Exception as exc: print("이전 데이트 자료 조회/보관 실패: "+safe_failure(exc).label)
    else:
        for path in (snapshot,ROOT/"date_data.json"):
            try:
                candidate=json.loads(path.read_text(encoding="utf-8"))
                if valid_previous(candidate):
                    prev=candidate
                    break
            except (OSError,ValueError,TypeError): pass
    today=datetime.now(KST).date()
    print("===== 데이트 추천 v8.3 · AI 미사용 =====")
    data=collect(today,prev,args.offline)
    out=ROOT/"date_data.json"
    tmp=out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(out)
    print(f"데이트 후보 {len(data['items'])}개 / Gemini 호출 0회")
if __name__=="__main__":
    main()
