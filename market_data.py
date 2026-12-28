"""AI Newsroom 4.4 — 국내 종가 수집 및 인증키 연결 확인.
실제 수집은 market_watchlist.json에 있는 종목을 처리합니다.
--check는 대표 3종목의 API 연결만 진단하며 파일이나 사이트를 바꾸지 않습니다.
"""
import argparse
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote as urlquote, unquote, urlsplit
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent
WATCHLIST = ROOT / "market_watchlist.json"
SEED = ROOT / "market_closes.json"
CACHE = ROOT / "market_cache.json"
OUTPUT = ROOT / "market_data.json"
KST = ZoneInfo("Asia/Seoul")
BASE = "https://apis.data.go.kr/1160100"

# 4.4.1: 세 API를 병렬 수집하되 동일 서비스는 순차 요청합니다.
# 네트워크 장애 시 주소/종목코드 변형을 재시도하지 않습니다.
CONNECT_TIMEOUT = 3
READ_TIMEOUT = 7
COLLECTION_BUDGET = 40
BUDGET_MESSAGE = "수집 시간 예산 소진"
NETWORK_MESSAGE = "연결 또는 응답 시간 초과"

# 공공데이터포털 신청 서비스 3종
SERVICES = {
    "index": ("GetMarketIndexInfoService_V3", "getStockMarketIndex", "PUBLIC_DATA_INDEX_API_KEY", "15094807"),
    "etf": ("GetSecuritiesProductInfoService_V3", "getETFPriceInfo", "PUBLIC_DATA_ETF_API_KEY", "15094806"),
    "stock": ("GetStockSecuritiesInfoService_V3", "getStockPriceInfo", "PUBLIC_DATA_STOCK_API_KEY", "15094808"),
}
DEFAULT_DOMESTIC = [
    {"type": "index", "code": "KOSPI", "name": "코스피"},
    {"type": "etf", "code": "0072R0", "name": "TIGER KRX금현물"},
]
US_SYMBOLS = ("nasdaq", "sp500")
FX_SYMBOL = "usdkrw"
FX_NAME = "원·달러 환율"
FX_SOURCE = ("한국은행 ECOS", "https://ecos.bok.or.kr/")
INDEX_ALIASES = {"KOSPI": ("코스피", "KOSPI"), "KOSDAQ": ("코스닥", "KOSDAQ")}


def normalize(value):
    return re.sub(r"[^\w]", "", str(value)).casefold()


def short_code(value):
    value = str(value).strip().upper()
    # 일부 API는 단축코드 앞에 A를 붙입니다.
    if re.fullmatch(r"A[0-9A-Z]{6}", value):
        return value[1:]
    return value


def public_source(kind):
    return "금융위원회 · KRX", f"https://www.data.go.kr/data/{SERVICES[kind][3]}/openapi.do"


def validate_item(item):
    if not isinstance(item, dict) or item.get("type") not in SERVICES:
        raise ValueError("관심 종목 type 오류: index, stock, etf 중 선택")
    kind = item["type"]
    code = item.get("code")
    name = item.get("name")
    if not isinstance(code, str) or not isinstance(name, str):
        raise ValueError("code 및 name은 따옴표로 감싼 문자열이어야 합니다.")
    code, name = code.strip(), name.strip()
    if not code or not name or len(code) > 60 or len(name) > 60:
        raise ValueError("관심 종목 code/name 길이 오류")
    if kind == "index":
        code = code.upper() if code.upper() in INDEX_ALIASES else code
        symbol = ("kospi" if code == "KOSPI" else "kosdaq" if code == "KOSDAQ" else f"index_{normalize(code)}")
        if not normalize(code):
            raise ValueError("지수명 오류")
    else:
        code = short_code(code)
        if not re.fullmatch(r"[0-9A-Z]{6}", code):
            raise ValueError("종목코드는 6자리 영문·숫자입니다. 앞의 0도 유지하세요.")
        symbol = "gold" if kind == "etf" and code == "0072R0" else f"{kind}_{code.lower()}"
    return {"id": symbol, "type": kind, "code": code, "name": name}


def read_watchlist():
    if not WATCHLIST.exists():
        rows = DEFAULT_DOMESTIC
    else:
        rows = json.loads(WATCHLIST.read_text(encoding="utf-8"))["domestic"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 30:
        raise ValueError("관심 종목은 1~30개를 등록하세요.")
    items = [validate_item(row) for row in rows]
    if len({row["id"] for row in items}) != len(items):
        raise ValueError("중복된 관심 종목이 있습니다.")
    return items


def close_value(value):
    if isinstance(value, bool):
        raise ValueError("종가 형식 오류")
    number = Decimal(str(value).replace(",", "").strip())
    if not number.is_finite() or not 0 < number <= 10**10:
        raise ValueError("종가 범위 오류")
    return float(number)


def iso_date(value):
    value = str(value)
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d").date().isoformat()
    return date.fromisoformat(value).isoformat()


def valid_quote(item, today):
    current = iso_date(item["date"])
    previous = iso_date(item["previous_date"])
    if not previous < current <= today.isoformat():
        raise ValueError("거래일 오류")
    if (date.fromisoformat(current) - date.fromisoformat(previous)).days > 30:
        raise ValueError("비교할 두 거래일의 간격 오류")
    source_url = item["source_url"]
    parsed = urlsplit(source_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("출처 URL 오류")
    source = str(item["source"]).strip()
    if not source or len(source) > 90:
        raise ValueError("출처 이름 오류")
    return {"date": current, "close": close_value(item["close"]),
            "previous_date": previous, "previous_close": close_value(item["previous_close"]),
            "source": source, "source_url": source_url}


def read_quotes(path, today, symbols):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        print(f"::warning::{path.name} 읽기 실패")
        return {}
    result = {}
    if isinstance(data, dict):
        for symbol in symbols:
            if symbol in data:
                try:
                    result[symbol] = valid_quote(data[symbol], today)
                except (KeyError, ValueError, TypeError, InvalidOperation):
                    print(f"::warning::{symbol} 저장 종가 형식 오류")
    return result


class ApiResponseError(Exception):
    def __init__(self, label, terminal=False):
        super().__init__(label)
        self.terminal = terminal


def extract_rows(payload):
    response = payload["response"]
    header = response.get("header") or {}
    code = str(header.get("resultCode", ""))
    if code not in ("00", "0"):
        safe_code = code if re.fullmatch(r"[0-9]{1,4}", code) else "unknown"
        raise ApiResponseError(f"API 응답코드 {safe_code}", safe_code in {"20", "22", "30", "31", "32"})
    body = response.get("body") or {}
    if int(body.get("totalCount", 0)) > 100:
        raise ValueError("조회 결과가 100건을 초과해 비교 보류")
    items = body.get("items") or {}
    if isinstance(items, dict):
        rows = items.get("item", []) or []
    elif isinstance(items, list):
        rows = items
    else:
        rows = []
    return [rows] if isinstance(rows, dict) else rows


def matches(item, row):
    if item["type"] == "index":
        aliases = INDEX_ALIASES.get(item["code"], (item["code"],))
        return normalize(row.get("idxNm", "")) in {normalize(a) for a in aliases}
    row_code = short_code(row.get("srtnCd", ""))
    if row_code:
        return row_code == item["code"]
    # TIGER KRX금현물의 기존 ISIN 조건도 호환합니다.
    return item["id"] == "gold" and row.get("isinCd") == "KR70072R0006"


def market_rows(item, rows, today):
    closes = {}
    for row in rows:
        if not isinstance(row, dict) or not matches(item, row):
            continue
        try:
            trade_date = iso_date(row["basDt"])
            close = close_value(row["clpr"])
        except (KeyError, ValueError, TypeError, InvalidOperation):
            continue
        if trade_date <= today.isoformat() and date.fromisoformat(trade_date).weekday() < 5:
            if trade_date in closes and closes[trade_date] != close:
                raise ValueError("동일 거래일 종가 불일치")
            closes[trade_date] = close
    days = sorted(closes, reverse=True)
    if len(days) < 2:
        raise ValueError("동일 종목의 거래일 두 개 미확인")
    source, url = public_source(item["type"])
    return valid_quote({"date": days[0], "close": closes[days[0]],
                        "previous_date": days[1], "previous_close": closes[days[1]],
                        "source": source, "source_url": url}, today)


def selectors(item):
    if item["type"] == "index":
        return [{"idxNm": v} for v in INDEX_ALIASES.get(item["code"], (item["code"],))]
    code = item["code"]
    if item["id"] == "gold":
        return [{"srtnCd": code}, {"srtnCd": "A" + code}, {"isinCd": "KR70072R0006"}]
    return [{"srtnCd": code}, {"srtnCd": "A" + code}]


def secret_for(kind):
    return (os.getenv(SERVICES[kind][2], "").strip() or os.getenv("PUBLIC_DATA_API_KEY", "").strip())


def fetch_official(item, key, today, get=requests.get, deadline=None):
    if not key:
        return None, "인증키 미등록"
    service, operation, _, _ = SERVICES[item["type"]]
    params = {"serviceKey": unquote(key.strip()), "resultType": "json",
              "pageNo": "1", "numOfRows": "100",
              "beginBasDt": (today - timedelta(days=25)).strftime("%Y%m%d"),
              "endBasDt": (today + timedelta(days=1)).strftime("%Y%m%d")}
    last_error = "응답 없음"
    for suffix in ("_V3", ""):
        for selector in selectors(item):
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining < 1:
                    return None, BUDGET_MESSAGE
                connect_timeout = min(CONNECT_TIMEOUT, remaining / 2)
                read_timeout = min(READ_TIMEOUT, remaining / 2)
            else:
                connect_timeout, read_timeout = CONNECT_TIMEOUT, READ_TIMEOUT

            try:
                response = get(f"{BASE}/{service}/{operation}{suffix}",
                               params={**params, **selector},
                               timeout=(connect_timeout, read_timeout))
            except requests.RequestException:
                # 접속 장애면 종목코드나 URL을 바꿔도 해결되지 않습니다.
                # API 키가 포함된 URL과 예외 원문은 로그에 남기지 않습니다.
                return None, NETWORK_MESSAGE

            status = response.status_code
            if status in (401, 403, 429):
                return None, f"HTTP {status} (권한/호출 한도 확인)"
            if status == 408 or status >= 500:
                return None, f"HTTP {status} (서버 응답 장애)"
            if not response.ok:
                last_error = f"HTTP {status}"
                # 경로나 요청 변수 형식이 다른 경우에만 호환 경로를 확인.
                if status not in (400, 404, 405, 422):
                    return None, last_error
                continue
            try:
                quote = market_rows(item, extract_rows(response.json()), today)
                return quote, "정상"
            except ApiResponseError as exc:
                last_error = str(exc)
                if exc.terminal:
                    return None, last_error
            except (KeyError, ValueError, TypeError, InvalidOperation, AttributeError):
                last_error = "유효한 최근 두 거래일을 확인하지 못함"
            # 응답은 정상으로 도착했지만 거래일/종목 식별자가 맞지 않을 때만
            # 호환 코드 및 경로를 사용합니다.
            time.sleep(0.15)
    return None, last_error


def service_unavailable(reason):
    if reason in (NETWORK_MESSAGE, BUDGET_MESSAGE, "인증키 미등록"):
        return True
    if reason.startswith("HTTP "):
        parts = reason.split()
        try:
            status = int(parts[1])
        except (IndexError, ValueError):
            return False
        return status in (401, 403, 408, 429) or status >= 500
    return reason in {f"API 응답코드 {code}" for code in ("20", "22", "30", "31", "32")}


def collect_service(items, key, today, deadline, get=requests.get):
    """서비스별 단일 요청 흐름으로 과도한 API 호출을 막습니다."""
    result = {}
    blocked = None
    for item in items:
        if blocked:
            result[item["id"]] = (None, f"동일 API 장애로 추가 조회 생략 ({blocked})")
            continue
        if time.monotonic() >= deadline:
            result[item["id"]] = (None, BUDGET_MESSAGE)
            continue
        print(f"조회: {item['name']}", flush=True)
        quote, reason = fetch_official(item, key, today, get=get, deadline=deadline)
        result[item["id"]] = (quote, reason)
        if quote:
            print(f"  {item['name']}: {quote['date']} 확인", flush=True)
        else:
            print(f"  {item['name']}: {reason}", flush=True)
            if service_unavailable(reason):
                blocked = reason
    return result


def collect_official_quotes(items, today, budget=COLLECTION_BUDGET):
    """지수·ETF·주식 3개 독립 서비스를 동시에 수집."""
    groups = {kind: [] for kind in SERVICES}
    for item in items:
        groups[item["type"]].append(item)
    deadline = time.monotonic() + budget
    result = {}

    def run_group(kind, group):
        # 같은 서비스의 연결을 재사용해 TLS 연결 비용을 줄입니다.
        with requests.Session() as session:
            return collect_service(group, secret_for(kind), today, deadline,
                                   get=session.get)

    print(f"국내 시장지표 병렬 수집: {len(items)}개 / 조회 시작 시간 예산 {budget}초",
          flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(run_group, kind, group): group
                   for kind, group in groups.items() if group}
        for future in as_completed(futures):
            group = futures[future]
            try:
                result.update(future.result())
            except Exception:
                # API 키 또는 개인 설정이 포함될 수 있는 예외 원문은 출력하지 않습니다.
                for item in group:
                    result[item["id"]] = (None, "서비스 수집 중 오류")
    return result


def parse_ecos_rate(payload, today):
    """ECOS 731Y001 / 0000001: 원/미국달러(매매기준율) 일별 통계."""
    if not isinstance(payload, dict):
        raise ValueError("환율 응답 형식 오류")
    if "RESULT" in payload:
        raise ValueError("ECOS 응답 오류")
    rows = payload.get("StatisticSearch", {}).get("row", [])
    if not isinstance(rows, list):
        raise ValueError("환율 응답 형식 오류")
    dated = {}
    for row in rows:
        try:
            if row["STAT_CODE"] != "731Y001" or row["ITEM_CODE1"] != "0000001":
                continue
            day = iso_date(row["TIME"])
            if not (today - timedelta(days=30)).isoformat() <= day <= today.isoformat():
                continue
            rate = close_value(row["DATA_VALUE"])
            if day in dated and dated[day] != rate:
                raise ValueError("동일 날짜 환율 불일치")
            dated[day] = rate
        except (KeyError, TypeError, InvalidOperation, AttributeError):
            continue
    if len(dated) < 2:
        raise ValueError("최근 두 고시일의 환율 없음")
    latest, previous = sorted(dated, reverse=True)[:2]
    return valid_quote({"date": latest, "close": dated[latest],
                        "previous_date": previous, "previous_close": dated[previous],
                        "source": FX_SOURCE[0], "source_url": FX_SOURCE[1]}, today)


def fetch_ecos_rate(today, get=requests.get):
    key = os.getenv("ECOS_API_KEY", "").strip()
    if not key:
        return None, "ECOS_API_KEY 미등록"
    start = (today - timedelta(days=30)).strftime("%Y%m%d")
    end = today.strftime("%Y%m%d")
    # 키가 URL 경로에 포함되는 API이므로 요청 URL이나 예외 원문을 로그에 남기지 않습니다.
    endpoint = ("https://ecos.bok.or.kr/api/StatisticSearch/"
                + urlquote(key, safe="") + f"/json/kr/1/100/731Y001/D/{start}/{end}/0000001")
    try:
        response = get(endpoint, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), allow_redirects=False)
        if response.status_code != 200:
            return None, f"ECOS HTTP {response.status_code}"
        data = response.json()
        if isinstance(data, dict) and isinstance(data.get("RESULT"), dict):
            code = str(data["RESULT"].get("CODE", ""))
            return None, ("ECOS 응답코드 " + code if re.fullmatch(r"[A-Z]+-[0-9]+", code) else "ECOS 응답 오류")
        return parse_ecos_rate(data, today), ""
    except requests.RequestException:
        return None, "ECOS 연결 또는 응답 시간 초과"
    except (ValueError, TypeError, KeyError, InvalidOperation, AttributeError):
        return None, "유효한 최근 두 고시일 환율 확인 실패"
    except Exception:
        return None, "ECOS 수집 오류"


def merge_ecos_rate(fresh, reason, cached, saved, output):
    previous = cached.get(FX_SYMBOL)
    if previous and (previous["source"], previous["source_url"]) != FX_SOURCE:
        previous = None
    if fresh and (not previous or fresh["date"] >= previous["date"]):
        data, status = fresh, "official"
    elif previous:
        data, status = previous, "cached"
        print(f"::warning::{FX_NAME}: {reason or '더 최근의 확인값 유지'}")
    else:
        print(f"::warning::{FX_NAME}: {reason or '확인된 환율 없음'}")
        return
    saved[FX_SYMBOL] = data
    output[FX_SYMBOL] = {**data, "status": status}
    delta = data["close"] - data["previous_close"]
    pct = delta / data["previous_close"] * 100
    print(f"{FX_NAME}: {data['date']} 매매기준율 {data['close']:,.2f}원 / "
          f"직전 고시일 {data['previous_date']} {data['previous_close']:,.2f}원 / "
          f"{delta:+,.2f}원 ({pct:+.2f}%) / {status}")


def atomic_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def print_quote(name, quote, status):
    delta = quote["close"] - quote["previous_close"]
    percent = delta / quote["previous_close"] * 100
    print(f"{name}: {quote['date']} 종가 {quote['close']:,.2f} / "
          f"전 거래일 {quote['previous_date']} {quote['previous_close']:,.2f} / "
          f"{delta:+,.2f} ({percent:+.2f}%) / {status}")


def check_apis(today):
    # 테스트용 삼성전자는 실제 관심 종목 설정에 추가하지 않습니다.
    examples = [*DEFAULT_DOMESTIC, {"type": "stock", "code": "005930", "name": "삼성전자 (연결 확인용)"}]
    print("===== AI NEWSROOM 4.4: 국내 API 연결 확인 =====")
    passed = 0
    for raw in examples:
        item = validate_item(raw)
        # 연결 확인에서는 반드시 각각의 신규 Secret을 사용합니다.
        env_name = SERVICES[item["type"]][2]
        quote, message = fetch_official(item, os.getenv(env_name, "").strip(), today)
        if quote:
            passed += 1
            print_quote(item["name"], quote, "연결 성공")
        else:
            print(f"::error::{item['name']} 연결 실패: {message} / Secret {env_name}")
    print(f"API 연결 확인: {passed}/3 성공")
    print("뉴스 수집, Notion 저장, 사이트 배포, 캐시 변경 없음")
    return 0 if passed == 3 else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="API 연결 확인 전용, 파일 변경 없음")
    args = parser.parse_args()
    now = datetime.now(KST)
    today = now.date()
    if args.check:
        return check_apis(today)

    items = read_watchlist()
    symbols = [row["id"] for row in items] + list(US_SYMBOLS) + [FX_SYMBOL]
    manual = read_quotes(SEED, today, symbols)
    cached = read_quotes(CACHE, today, symbols)
    # 독립된 ECOS API를 KRX 수집과 동시에 실행해 대기 시간을 최소화합니다.
    with ThreadPoolExecutor(max_workers=2) as pool:
        fx_future = pool.submit(fetch_ecos_rate, today)
        fresh_quotes = collect_official_quotes(items, today)
        try:
            fx_fresh, fx_reason = fx_future.result()
        except Exception:
            fx_fresh, fx_reason = None, "ECOS 수집 오류"
    saved = {}
    output = {s: {**manual[s], "status": "manual"} for s in US_SYMBOLS if s in manual}
    for item in items:
        symbol = item["id"]
        kind = item["type"]
        quote = manual.get(symbol)
        status = "manual"
        previous = cached.get(symbol)
        if previous and (previous["source"], previous["source_url"]) == public_source(kind):
            saved[symbol] = previous
            if not quote or previous["date"] >= quote["date"]:
                quote, status = previous, "cached"
        fresh, reason = fresh_quotes.get(symbol, (None, "수집 결과 없음"))
        if fresh:
            if symbol not in saved or fresh["date"] >= saved[symbol]["date"]:
                saved[symbol] = fresh
            if not quote or fresh["date"] >= quote["date"]:
                quote, status = fresh, "official"
        if status != "official":
            status = "cached" if status == "cached" else "fallback"
            print(f"::warning::{item['name']}: {reason if not fresh else '더 최근의 확인값 유지'}")
        if quote:
            output[symbol] = {**quote, "status": status, "name": item["name"], "type": kind, "code": item["code"]}
            print_quote(item["name"], quote, status)
        else:
            print(f"::warning::{item['name']}: 확인된 종가 없음")
    merge_ecos_rate(fx_fresh, fx_reason, cached, saved, output)
    # 기존 배포 코드가 읽는 필드와 호환됩니다.
    atomic_json(CACHE, saved)
    atomic_json(OUTPUT, {"version": 1, "checked_at": datetime.now(KST).isoformat(), "quotes": output, "watchlist": items})
    verified = sum(1 for quote, _ in fresh_quotes.values() if quote)
    print(f"공식 API 조회 성공: {verified}/{len(items)}개 / 확인된 값 표시: "
          f"{sum(1 for item in items if item['id'] in output)}/{len(items)}개", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
