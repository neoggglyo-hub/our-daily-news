
import requests
import feedparser
import trafilatura
import time

from googlenewsdecoder import gnewsdecoder
from urllib.parse import urlparse


RSS_URL = (
    "https://news.google.com/rss/search"
    "?q=AI+자동화&hl=ko&gl=KR&ceid=KR:ko"
)

MAX_TEST = 3

success = 0
failed = 0

print("==========================")
print("기사 본문 추출 테스트 2.0")
print("==========================")

response = requests.get(RSS_URL, timeout=30)
response.raise_for_status()

feed = feedparser.parse(response.content)

print(f"수집된 뉴스: {len(feed.entries)}개")

if not feed.entries:
    raise RuntimeError("뉴스를 찾지 못했습니다.")


for i, article in enumerate(feed.entries[:MAX_TEST], 1):

    print("\n==========================")
    print(f"기사 테스트 {i}/{MAX_TEST}")
    print("==========================")

    title = article.title
    link = article.link

    print("기사 제목:", title)

    try:

        # 1. Google 뉴스 주소 변환
        print("\n원본 기사 주소 변환 중...")

        decoded = gnewsdecoder(link, interval=1)

        if not decoded.get("status"):

            print("주소 변환 실패:", decoded.get("message"))
            failed += 1
            continue

        original_url = decoded.get("decoded_url", "")

        print("원본 기사 주소:", original_url)

        parsed = urlparse(original_url)

        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.hostname == "news.google.com"
        ):
            print("유효한 원본 기사 주소가 아닙니다.")
            failed += 1
            continue

        # 2. 원본 기사 접속
        print("\n원본 기사 접속 중...")

        response = requests.get(
            original_url,
            headers={
                "User-Agent": "Mozilla/5.0"
            },
            timeout=(10, 20)
        )

        response.raise_for_status()

        print("접속 상태:", response.status_code)

        # 3. 기사 본문 추출
        text = trafilatura.extract(
            response.text,
            include_comments=False,
            include_tables=False,
            favor_precision=True
        )

        if text and len(text) >= 300:

            success += 1

            print("\n기사 본문 추출 성공!")
            print("본문 글자 수:", len(text))

            print("\n본문 미리보기")
            print("--------------------------")
            print(text[:500])
            print("--------------------------")

        else:

            failed += 1
            print("기사 본문 추출 실패")

    except Exception as e:

        failed += 1
        print("오류 유형:", type(e).__name__)
        print("오류 내용:", str(e))

    finally:

        time.sleep(2)


print("\n==========================")
print("최종 테스트 결과")
print("==========================")

print(f"본문 추출 성공: {success}개")
print(f"본문 추출 실패: {failed}개")

if success == 0:
    raise RuntimeError("모든 기사 본문 추출 실패")

print("본문 추출 기능 테스트 완료!")

