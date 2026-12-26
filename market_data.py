"""AI Newsroom 4.2.1 — 종가 데이터 수집 (Gemini/Notion과 독립).

무료 국내 자동 수집: 공공데이터포털에 아래 두 API 활용 신청 후
GitHub Secret PUBLIC_DATA_API_KEY 등록. 미국 지수는 market_closes.json에서
직접 확인한 두 거래일의 종가와 출처를 변경합니다.
개인용 시세 API를 공개 사이트에 무단 재배포하지 않습니다.
"""
import json
import os
import re
from datetime import datetime, timedelta, date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent
SEED = ROOT / "market_closes.json"
CACHE = ROOT / "market_cache.json"
OUTPUT = ROOT / "market_data.json"

KST = ZoneInfo("Asia/Seoul")
SYMBOLS = ("kospi", "nasdaq", "sp500", "gold")
OFFICIAL = {
    "kospi": ("금융위원회 · KRX", "https://www.data.go.kr/data/15094807/openapi.do"),
    "gold": ("금융위원회 · KRX", "https://www.data.go.kr/data/15094806/openapi.do"),
}
BASE = "https://apis.data.go.kr/1160100"


def normalize(value):
    return re.sub(r"[^\w]", "", str(value)).lower()


def close_value(value):
    if isinstance(value, bool):
        raise ValueError("종가 형식 오류")
    number = Decimal(str(value).replace(",", "").strip())
    if not number.is_finite() or number <= 0 or number > 1e10:
        raise ValueError("종가 범위 오류")
    return float(number)


def iso_date(value):
    value = str(value)
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d").date().isoformat()
    return date.fromisoformat(value).isoformat()


def valid_quote(item, today):
    if not isinstance(item, dict):
        raise ValueError("종가 데이터 형식 오류")
    current = iso_date(item["date"])
    previous = iso_date(item["previous_date"])
    if not previous < current <= today.isoformat():
        raise ValueError("거래일 오류")
    if (date.fromisoformat(current) - date.fromisoformat(previous)).days > 21:
        raise ValueError("비교할 두 거래일의 간격 오류")
    source_url = item["source_url"]
    parsed = urlsplit(source_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("출처 URL 오류")
    source = str(item["source"]).strip()
    if not source or len(source) > 90:
        raise ValueError("출처 이름 오류")
    return {
        "date": current, "close": close_value(item["close"]),
        "previous_date": previous, "previous_close": close_value(item["previous_close"]),
        "source": source, "source_url": source_url,
    }


def read_quotes(path, today):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        print(f"::warning::{path.name} 읽기 실패")
        return {}
    result = {}
    if isinstance(data, dict):
        for symbol in SYMBOLS:
            if symbol not in data:
                continue
            try:
                result[symbol] = valid_quote(data[symbol], today)
            except (KeyError, ValueError, TypeError, InvalidOperation):
                print(f"::warning::{symbol} 저장 종가 형식 오류")
    return result


def extract_rows(payload):
    response = payload["response"]
    if str(response.get("header", {}).get("resultCode")) not in ("00", "0"):
        raise ValueError("공공데이터 API 응답 오류")
    body = response.get("body") or {}
    # 날짜 및 종목 조건으로 결과가 100건을 초과하면 누락된 거래일로 계산하지 않음.
    if int(body.get("totalCount", 0)) > 100:
        raise ValueError("조회 결과 초과")
    items = body.get("items") or {}
    rows = items.get("item", []) if isinstance(items, dict) else []
    return [rows] if isinstance(rows, dict) else rows


def market_rows(symbol, rows, today):
    closes = {}
    for row in rows:
        if symbol == "kospi":
            if normalize(row.get("idxNm", "")) not in {"코스피", "kospi"}:
                continue
        else:
            if row.get("isinCd") != "KR70072R0006" and normalize(row.get("itmsNm", "")) != "tigerkrx금현물":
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
        raise ValueError("거래일 두 개 미확인")
    source, url = OFFICIAL[symbol]
    return valid_quote({
        "date": days[0], "close": closes[days[0]],
        "previous_date": days[1], "previous_close": closes[days[1]],
        "source": source, "source_url": url,
    }, today)


def fetch_official(symbol, key, today, get=requests.get):
    # V3 서비스의 기능 경로 및 이전 경로 모두 대응.
    if symbol == "kospi":
        service, operation = "GetMarketIndexInfoService_V3", "getStockMarketIndex"
        filters = [{"idxNm": "코스피"}, {"idxNm": "KOSPI"}]
    else:
        service, operation = "GetSecuritiesProductInfoService_V3", "getETFPriceInfo"
        filters = [{"isinCd": "KR70072R0006"}, {"itmsNm": "TIGER KRX금현물"}]
    params = {
        "serviceKey": unquote(key.strip()), "resultType": "json",
        "pageNo": "1", "numOfRows": "100",
        "beginBasDt": (today - timedelta(days=16)).strftime("%Y%m%d"),
        "endBasDt": today.strftime("%Y%m%d"),
    }
    for suffix in ("_V3", ""):
        for selector in filters:
            try:
                response = get(f"{BASE}/{service}/{operation}{suffix}",
                               params={**params, **selector}, timeout=(5, 12))
                # 권한·한도 문제는 재시도를 반복하지 않습니다.
                if response.status_code in (401, 403, 429):
                    return None
                response.raise_for_status()
                rows = extract_rows(response.json())
                return market_rows(symbol, rows, today)
            except (requests.RequestException, KeyError, ValueError, TypeError, InvalidOperation):
                # API URL, 서비스키, 응답 원문은 로그에 출력하지 않습니다.
                continue
    return None


def atomic_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main():
    now = datetime.now(KST)
    today = now.date()
    manual = read_quotes(SEED, today)
    cached = read_quotes(CACHE, today)
    key = os.getenv("PUBLIC_DATA_API_KEY", "").strip()
    # 캐시에는 공식 API 출처 데이터만 저장. 수동 종가는 새 입력 파일이 우선.
    saved = {s: q for s, q in cached.items()
             if s in OFFICIAL and (q["source"], q["source_url"]) == OFFICIAL[s]}
    output = {}
    for symbol in SYMBOLS:
        quote = manual.get(symbol)
        status = "manual"
        if symbol in OFFICIAL:
            previous = saved.get(symbol)
            if previous and (not quote or previous["date"] >= quote["date"]):
                quote = previous
                status = "cached"
            fresh = fetch_official(symbol, key, today) if key else None
            if fresh:
                if not previous or fresh["date"] >= previous["date"]:
                    saved[symbol] = fresh
                if not quote or fresh["date"] >= quote["date"]:
                    quote, status = fresh, "official"
            if status != "official":
                status = "cached" if status == "cached" else ("fallback" if key else "manual")
                print(f"{symbol}: {'자동 수집 값 없음/이전 확인값 유지' if key else '자동 수집 키 미설정'}")
        if quote:
            output[symbol] = {**quote, "status": status}
            print(f"{symbol}: {quote['date']} / {status}")
        else:
            print(f"::warning::{symbol}: 확인된 종가 없음")
    atomic_json(CACHE, saved)
    atomic_json(OUTPUT, {"version": 1, "checked_at": now.isoformat(), "quotes": output})


if __name__ == "__main__":
    main()
