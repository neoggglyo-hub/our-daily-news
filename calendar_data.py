"""Read-only Notion calendar export for GitHub Pages. Never exports page contents."""
import json
import os
import re
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

KST = ZoneInfo("Asia/Seoul")
API = "https://api.notion.com/v1"
VERSION = "2025-09-03"
OUTPUT = Path("calendar_data.json")
PAST_DAYS, FUTURE_DAYS = 30, 180
MAX_PAGES = 50


class CalendarError(Exception):
    pass


def notion_id(value):
    value = value.strip()
    if value.startswith("https://"):
        url = urlsplit(value)
        if url.hostname not in ("notion.so", "www.notion.so") and not (url.hostname or "").endswith(".notion.site"):
            raise CalendarError("Notion 데이터베이스 주소 확인")
        value = url.path.rstrip("/").split("/")[-1]
        match = re.search(r"([0-9a-fA-F]{32}|[0-9a-fA-F-]{36})$", value)
        if not match:
            raise CalendarError("Notion 데이터베이스 ID 확인")
        value = match.group(1)
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise CalendarError("Notion 데이터베이스 ID 확인") from None


def request(session, method, path, **kwargs):
    for attempt in range(3):
        try:
            response = session.request(method, API + path, timeout=(8, 20), **kwargs)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < 2:
                    time.sleep(3 * (attempt + 1))
                    continue
            if not response.ok:
                raise CalendarError(f"Notion HTTP {response.status_code} (연결 권한/ID 확인)")
            result = response.json()
            if not isinstance(result, dict):
                raise CalendarError("Notion 응답 형식 오류")
            return result
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise CalendarError("Notion 연결 또는 응답 오류") from None
            time.sleep(3 * (attempt + 1))


def schema_names(properties):
    names = {"title": "이름", "date": "날짜",
             "tag": "태그" if "태그" in properties else "태크", "done": "완료"}
    allowed = {"title": {"title"}, "date": {"date"},
               "tag": {"select", "multi_select"}, "done": {"checkbox"}}
    if all(properties.get(name, {}).get("type") in allowed[key]
           for key, name in names.items()):
        return names
    return None


def choose_source(session, database):
    data = request(session, "GET", f"/databases/{database}")
    matches = []
    for source in data.get("data_sources", []):
        sid = notion_id(source["id"])
        details = request(session, "GET", f"/data_sources/{sid}")
        names = schema_names(details.get("properties", {}))
        if names:
            matches.append((sid, names))
        time.sleep(0.35)
    if len(matches) != 1:
        raise CalendarError("이름/날짜/태그/완료 속성이 있는 데이터 소스가 정확히 1개 필요합니다.")
    return matches[0]


def normalize_date(raw):
    if len(raw) == 10:
        return date.fromisoformat(raw).isoformat()
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST).isoformat(timespec="minutes")


def public_event(page, names, lo, hi):
    if page.get("object") != "page" or page.get("archived") or page.get("in_trash"):
        return None
    props = page["properties"]
    value = props[names["date"]].get("date")
    if not value:
        return None
    start = normalize_date(value["start"])
    end = normalize_date(value["end"]) if value.get("end") else start
    if end < start or end[:10] < lo or start[:10] > hi:
        return None
    title = "".join(str(part.get("plain_text", "")) for part in
                    props[names["title"]].get("title", [])).strip()
    if not title:
        title = "제목 없음"
    tag_prop = props[names["tag"]]
    tags = [tag_prop.get("select")] if tag_prop.get("type") == "select" else tag_prop.get("multi_select", [])
    tag = " · ".join(str(t.get("name", "")) for t in tags if t)
    completed = props[names["done"]].get("checkbox")
    if type(completed) is not bool:
        raise CalendarError("완료 체크박스 형식 오류")
    page_id = notion_id(page["id"]).replace("-", "")
    return {"title": title[:500], "start": start, "end": end,
            "tag": tag[:150], "completed": completed,
            "url": "https://www.notion.so/" + page_id}


def collect(token, database, lo, hi):
    with requests.Session() as session:
        session.headers.update({"Authorization": f"Bearer {token}",
                                "Notion-Version": VERSION, "Content-Type": "application/json"})
        source, names = choose_source(session, notion_id(database))
        body = {"page_size": 100, "filter": {"property": names["date"],
                "date": {"is_not_empty": True}},
                "sorts": [{"property": names["date"], "direction": "ascending"}]}
        events = {}
        for _ in range(MAX_PAGES):
            result = request(session, "POST", f"/data_sources/{source}/query", json=body)
            for page in result["results"]:
                event = public_event(page, names, lo, hi)
                if event:
                    events[event["url"]] = event
            if not result.get("has_more"):
                return sorted(events.values(), key=lambda e: (e["start"], e["title"]))
            cursor = result.get("next_cursor")
            if not cursor or cursor == body.get("start_cursor"):
                raise CalendarError("Notion 페이지 조회 오류")
            body["start_cursor"] = cursor
            time.sleep(0.4)
        raise CalendarError("일정 조회 상한 도달. 전체 일정 게시를 중단합니다.")


def main():
    now = datetime.now(KST)
    lo = (now.date() - timedelta(days=PAST_DAYS)).isoformat()
    hi = (now.date() + timedelta(days=FUTURE_DAYS)).isoformat()
    output = {"status": "unconfigured", "updated_at": now.isoformat(),
              "range_start": lo, "range_end": hi, "events": []}
    token = os.environ.get("NOTION_CALENDAR_TOKEN", "").strip()
    database = os.environ.get("NOTION_CALENDAR_DATABASE_ID", "").strip()
    if token and database:
        try:
            output["events"] = collect(token, database, lo, hi)
            output["status"] = "ok"
            print(f"일정 조회 성공: {len(output['events'])}건")
        except CalendarError as exc:
            output["status"] = "unavailable"
            print(f"::warning::일정 조회 실패: {exc}")
        except Exception as exc:
            output["status"] = "unavailable"
            print(f"::warning::일정 조회 실패: {type(exc).__name__}")
    else:
        print("::notice::일정표 Secrets 미등록. 뉴스와 시장지표는 정상 배포합니다.")
    OUTPUT.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
