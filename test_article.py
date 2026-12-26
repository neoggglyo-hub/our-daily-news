
import requests
import feedparser
import trafilatura
import time

from googlenewsdecoder import gnewsdecoder
from urllib.parse import urlparse


HEADERS = {
    "User-Agent": "Mozilla/5.0"
}

RSS_FEEDS = {
    "Google 뉴스": (
        "https://news.google.com/rss/search"
        "?q=AI+자동화&hl=ko&gl=KR&ceid=KR:ko"
    ),
    "ZDNet Korea": (
        "https://zdnet.co.kr/news/news_xml.asp"
    ),
    "TechCrunch": (
        "https://techcrunch.com/feed/"
    )
}

success = 0
failed = 0


def extract_article(url):

    response = requests.get(
        url,
        headers=HEADERS,
        timeout=(10, 20)
    )

    response.raise_for_status()

    print("최종 주소:", response.url)
    print("접속 상태:", response.status_code)

    if urlparse(response.url).hostname == "news.google.com":
        return False

    text = trafilatura.extract(
        response.text,
        include_comments=False,
        include_tables=False
    )

    if text and len(text) >= 300:

        print("본문 추출 성공!")
        print("본문 글자 수:", len(text))

        return True

    print("본문 추출 실패")
    return False


for source, rss_url in RSS_FEEDS.items():

    print("\n========================")
    print("뉴스 출처:", source)
    print("========================")

    try:

        response = requests.get(
            rss_url,
            headers=HEADERS,
            timeout=20
        )

        response.raise_for_status()

        feed = feedparser.parse(response.content)

        print("수집된 뉴스:", len(feed.entries))

        if not feed.entries:
            print("RSS 뉴스 없음")
            failed += 1
            continue

        for article in feed.entries[:2]:

            print("\n기사 제목:", article.title)

            try:

                url = article.link

                if source == "Google 뉴스":

                    print("Google 주소 변환 시도")

                    decoded = gnewsdecoder(
                        url,
                        interval=1
                    )

                    print("주소 변환 결과:", decoded)

                    if not decoded.get("status"):

                        failed += 1
                        continue

                    url = decoded.get("decoded_url", "")

                parsed = urlparse(url)

                if (
                    parsed.scheme not in ("http", "https")
                    or not parsed.hostname
                ):
                    failed += 1
                    continue

                print("기사 주소:", url)

                if extract_article(url):

                    success += 1

                else:

                    failed += 1

            except Exception as e:

                failed += 1
                print("오류 유형:", type(e).__name__)
                print("오류 내용:", str(e))

            finally:

                time.sleep(2)

    except Exception as e:

        failed += 1
        print("RSS 수집 오류:", str(e))


print("\n========================")
print("최종 테스트 결과")
print("========================")

print(f"본문 추출 성공: {success}개")
print(f"처리 실패: {failed}건")

if success == 0:
    raise RuntimeError("모든 본문 추출 테스트 실패")

print("기사 본문 추출 테스트 완료!")
