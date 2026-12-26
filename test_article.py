
import requests
import feedparser
import trafilatura

RSS_URL = (
    "https://news.google.com/rss/search"
    "?q=AI+자동화&hl=ko&gl=KR&ceid=KR:ko"
)

print("뉴스 수집 시작")

response = requests.get(RSS_URL, timeout=30)
response.raise_for_status()

feed = feedparser.parse(response.content)

if not feed.entries:
    raise RuntimeError("뉴스를 찾지 못했습니다.")

article = feed.entries[0]

title = article.title
link = article.link

print("\n========================")
print("기사 제목:", title)
print("RSS 링크:", link)
print("========================")

print("\n원본 기사 접속 시도...")

response = requests.get(
    link,
    headers={"User-Agent": "Mozilla/5.0"},
    allow_redirects=True,
    timeout=30
)

response.raise_for_status()

print("최종 접속 주소:", response.url)
print("응답 상태:", response.status_code)

text = trafilatura.extract(response.text)

if text and len(text) >= 300 and "news.google.com" not in response.url:

    print("\n기사 본문 추출 성공!")
    print("본문 글자 수:", len(text))

    print("\n========================")
    print("기사 본문 미리보기")
    print("========================")

    print(text[:1500])

else:

    print("\n기사 본문 추출 실패")
    print("원본 기사 주소 변환 또는 추가 처리가 필요합니다.")
    raise RuntimeError("본문 추출 테스트 실패")
