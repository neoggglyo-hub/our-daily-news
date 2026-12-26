
import os
import requests

# GitHub Secrets에서 Gemini API 키 불러오기
API_KEY = os.environ.get("GEMINI_API_KEY")

# API 키 등록 여부 확인
if not API_KEY:
    raise RuntimeError("Gemini API 키가 등록되지 않았습니다.")

# 사용할 AI 모델
MODEL = "gemini-3.8-flash"

url = (
    "https://generativelanguage.googleapis.com/"
    f"v1beta/models/{MODEL}:generateContent"
)

headers = {
    "Content-Type": "application/json",
    "x-goog-api-key": API_KEY
}

prompt = """
너는 제약회사 영업기획팀의 AI 뉴스 분석 전문가야.

다음 가상의 뉴스 제목을 분석해줘.

뉴스 제목:
AI를 활용한 영업실적 보고 자동화 기술 공개

다음 항목을 한국어로 작성해줘.

1. 제목 기반 핵심 내용
2. 중요도 점수 (100점 만점)
3. 나에게 중요한 이유
4. 업무 적용 아이디어
5. 바이브코딩 실습 과제

기사 본문이 없으므로 구체적인 사실을 지어내지 마.
"""

data = {
    "contents": [
        {
            "parts": [
                {"text": prompt}
            ]
        }
    ]
}

response = requests.post(
    url,
    headers=headers,
    json=data,
    timeout=120
)

if response.ok:
    result = response.json()

    parts = result["candidates"][0]["content"]["parts"]
    answer = "\n".join(
        part["text"]
        for part in parts
        if "text" in part and not part.get("thought")
    )

    if not answer.strip():
        raise RuntimeError("AI 응답 내용이 비어 있습니다.")

    print("Gemini API 연결 성공!")
    print("==========================")
    print(answer)
    print("==========================")

else:
    print("Gemini API 연결 실패")
    print("상태 코드:", response.status_code)
    raise RuntimeError("Gemini API 호출 실패")
