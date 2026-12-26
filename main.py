
import os
import re
import requests
import feedparser
from datetime import datetime, timedelta
from urllib.parse import quote
from difflib import SequenceMatcher
import pytz

# =====================================
# 1. 기본 설정
# =====================================

NOTION_TOKEN = os.environ.get("NOTION_TOKEN")
DATABASE_ID = os.environ.get("NOTION_DATABASE_ID")

headers = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Content-Type": "application/json",
    "Notion-Version": "2022-06-28"
}

KST = pytz.timezone("Asia/Seoul")

# 제목 유사도 85% 이상이면 중복 처리
SIMILARITY_THRESHOLD = 0.85

# 최근 7일간 저장한 뉴스와 비교
LOOKBACK_DAYS = 7

# 카테고리별 최대 수집 개수
MAX_NEWS = 5


# =====================================
# 2. Google 뉴스 검색 주소 생성
# =====================================

def make_rss_url(keyword):
    query = quote(keyword + " when:1d")

    return (
        "https://news.google.com/rss/search"
        f"?q={query}&hl=ko&gl=KR&ceid=KR:ko"
    )


# =====================================
# 3. 기사 제목 정리
# =====================================

def clean_title(title):

    # 제목 뒤에 붙은 언론사 이름 제거
    title = title.rsplit(" - ", 1)[0]

    # 특수문자 및 공백 제거
    title = re.sub(r"[^\w]", "", title)

    return title.lower()


# =====================================
# 4. 기사 제목 유사도 비교
# =====================================

def is_similar(title, existing_titles):

    cleaned = clean_title(title)

    for old_title in existing_titles:

        old_cleaned = clean_title(old_title)

        similarity = SequenceMatcher(
            None,
            cleaned,
            old_cleaned
        ).ratio()

        if similarity >= SIMILARITY_THRESHOLD:
            return True

    return False


# =====================================
# 5. 노션에 저장된 기존 뉴스 불러오기
# =====================================

def get_existing_news():

    links = set()
    titles = []

    url = (
        f"https://api.notion.com/v1/databases/"
        f"{DATABASE_ID}/query"
    )

    start_date = (
        datetime.now(KST) -
        timedelta(days=LOOKBACK_DAYS)
    ).strftime("%Y-%m-%d")

    payload = {
        "page_size": 100,
        "filter": {
            "property": "날짜",
            "date": {
                "on_or_after": start_date
            }
        }
    }

    while True:

        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=30
        )

        response.raise_for_status()

        result = response.json()

        for page in result.get("results", []):

            props = page.get("properties", {})

            link = props.get("링크", {}).get("url")

            title_parts = (
                props.get("이름", {}).get("title", [])
            )

            title = "".join(
                part.get("plain_text", "")
                for part in title_parts
            )

            if link:
                links.add(link)

            if title:
                titles.append(title)

        if not result.get("has_more"):
            break

        payload["start_cursor"] = result["next_cursor"]

    print(f"기존 뉴스 확인: {len(titles)}개")

    return links, titles


# =====================================
# 6. 노션에 새로운 뉴스 저장
# =====================================

def add_to_notion(title, link, category):

    today = datetime.now(KST).strftime("%Y-%m-%d")

    data = {
        "parent": {
            "database_id": DATABASE_ID
        },
        "properties": {
            "이름": {
                "title": [
                    {"text": {"content": title}}
                ]
            },
            "링크": {
                "url": link
            },
            "카테고리": {
                "select": {"name": category}
            },
            "날짜": {
                "date": {"start": today}
            }
        }
    }

    response = requests.post(
        "https://api.notion.com/v1/pages",
        headers=headers,
        json=data,
        timeout=30
    )

    if response.ok:
        print(f"저장 성공: [{category}] {title}")
        return True

    print(f"저장 실패: {response.text}")
    return False


# =====================================
# 7. 관심 분야 뉴스 수집
# =====================================

def fetch_news():

    keywords = {
        "AI 신기술":
            'ChatGPT OR Claude OR Gemini OR "AI 에이전트"',

        "AI 실전 활용":
            '"바이브코딩" OR "AI 자동화" OR "AI 활용 사례"',

        "제약·바이오":
            '제약산업 OR 신약 OR 제약사 OR "약가 정책"',

        "경제·경영":
            '금리 OR 환율 OR "경제 전망" OR "기업 전략"',

        "영업기획":
            '영업전략 OR "매출 예측" OR "영업 데이터 분석"',

        "자기계발":
            '"업무 생산성" OR "업무 혁신" OR "문제 해결 능력"'
    }

    # 최근 7일간 저장한 뉴스 확인
    seen_links, seen_titles = get_existing_news()

    total_saved = 0
    total_duplicates = 0
    total_failed = 0

    for category, keyword in keywords.items():

        print(f"\n=== {category} 뉴스 수집 ===")

        feed = feedparser.parse(
            make_rss_url(keyword)
        )

        count = 0

        for entry in feed.entries:

            title = entry.title
            link = entry.link

            # 동일 링크 제외
            if link in seen_links:
                print(f"링크 중복 제외: {title}")
                total_duplicates += 1
                continue

            # 유사한 기사 제목 제외
            if is_similar(title, seen_titles):
                print(f"유사 기사 제외: {title}")
                total_duplicates += 1
                continue

            # 새로운 뉴스 저장
            if add_to_notion(title, link, category):

                seen_links.add(link)
                seen_titles.append(title)

                count += 1
                total_saved += 1

            else:
                total_failed += 1

            if count >= MAX_NEWS:
                break

        print(f"{category}: {count}개 저장")

    print("\n============================")
    print("뉴스 수집 결과")
    print(f"신규 저장: {total_saved}개")
    print(f"중복 제외: {total_duplicates}개")
    print(f"저장 실패: {total_failed}개")
    print("============================")

    if total_failed:
        raise RuntimeError("일부 뉴스 저장 실패")


if __name__ == "__main__":
    fetch_news()

