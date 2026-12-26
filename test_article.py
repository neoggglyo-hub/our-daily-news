
import requests
import feedparser
import trafilatura
import time

from googlenewsdecoder import gnewsdecoder
from urllib.parse import urlparse


# 테스트 설정
MAX_TEST = 5

RSS_URL = (
    "https://news.google.com/rss/search"
    "?q=AI+자동화&hl=ko&gl=KR&ceid=KR:ko"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}

success = 0
failed = 0

print("==========================")
print("기사 본문 추출 테스트 4.0")
print("==========================")

# 1. 뉴스 수집
response = requests.get(
    RSS_URL,
    headers=HEADERS,
    timeout=30
)

response.raise_for_status()

feed = feedparser.parse(response.content)

print(f"수집된 뉴스: {len(feed.entries)}개")

if not feed.entries:
    raise RuntimeError("수집된 뉴스가 없습니다.")


# 2. 기사별 본문 추출
for i, article in enumerate(feed.entries[:MAX_TEST], 1):

    print("\n==========================")
    print(f"기사 테스트 {i}/{MAX_TEST}")
    print("==========================")
    print("기사 제목:", article.title)

    try:

        # Google 뉴스 주소 변환
        decoded = gnewsdecoder(
            article.link,
            interval=1
        )

        print("주소 변환 결과:", decoded)

        # 기존 오류 수정: status → success
        if not decoded.get("success"):

            print("주소 변환 실패")
            failed += 1
            continue

        original_url = decoded.get("decoded_url", "")

        parsed = urlparse(original_url)

        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.hostname == "news.google.com"
        ):
            print("유효하지 않은 기사 주소")
            failed += 1
            continue

        print("원본 기사 주소 변환 성공!")
        print("원본 주소:", original_url)

        # 실제 언론사 기사 접속
        response = requests.get(
            original_url,
            headers=HEADERS,
            timeout=(10, 20)
        )

        response.raise_for_status()

        print("기사 접속 상태:", response.status_code)

        if urlparse(response.url).hostname == "news.google.com":
            print("원본 기사 접속 실패")
            failed += 1
            continue

        # 기사 본문 추출
        text = trafilatura.extract(
            response.text,
            include_comments=False,
            include_tables=False
        )

        if text and len(text) >= 300:

            success += 1

            print("기사 본문 추출 성공!")
            print("본문 글자 수:", len(text))

            print("\n[기사 본문 미리보기]")
            print("--------------------------")
            print(text[:500])
            print("--------------------------")

        else:

            failed += 1
            print("본문 추출 실패 또는 본문 부족")

    except Exception as e:

        failed += 1
        print("오류 유형:", type(e).__name__)
        print("오류 내용:", str(e))

    finally:

        time.sleep(2)


# 3. 최종 결과
print("\n==========================")
print("최종 테스트 결과")
print("==========================")

print(f"본문 추출 성공: {success}개")
print(f"본문 추출 실패: {failed}개")

if success == 0:
    raise RuntimeError("모든 기사 본문 추출 실패")

print("기사 본문 추출 테스트 완료!")
