
import os
import requests
import feedparser
from datetime import datetime
from urllib.parse import quote
import pytz

# GitHub Secrets에서 인증 정보 불러오기
NOTION_TOKEN = os.environ.get("NOTION_TOKEN")
DATABASE_ID = os.environ.get("NOTION_DATABASE_ID")

headers = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Content-Type": "application/json",
    "Notion-Version": "2022-06-28"
}

# Google 뉴스 검색 주소 만들기
def make_rss_url(keyword):
    query = quote(keyword + " when:1d")

    return (
        f"https://news.google.com/rss/search"
        f"?q={query}&hl=ko&gl=KR&ceid=KR:ko"
    )

# Notion에 뉴스 저장하기
def add_to_notion(title, link, category):
    kst = pytz.timezone("Asia/Seoul")
    today = datetime.now(kst).strftime("%Y-%m-%d")

    data = {
        "parent": {"database_id": DATABASE_ID},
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
        print(f"성공: [{category}] {title}")
    else:
        print(f"실패: {response.text}")


# 관심 분야별 뉴스 수집하기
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

    # 이번 실행에서 수집한 링크 기록
    seen_links = set()

    for category, keyword in keywords.items():

        print(f"\n=== {category} 뉴스 수집 ===")

        url = make_rss_url(keyword)
        feed = feedparser.parse(url)

        count = 0

        for entry in feed.entries:

            # 같은 링크의 기사 중복 저장 방지
            if entry.link in seen_links:
                continue

            add_to_notion(
                entry.title,
                entry.link,
                category
            )

            seen_links.add(entry.link)
            count += 1

            # 카테고리별 최대 5개
            if count >= 5:
                break

        print(f"{category}: {count}개 처리")


if __name__ == "__main__":
    fetch_news()
