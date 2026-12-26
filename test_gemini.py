
import os
import requests
import json
import time

API_KEY = os.environ.get("GEMINI_API_KEY")

if not API_KEY:
    raise RuntimeError("API 키가 없습니다.")

MODEL = "gemini-3.1-flash-lite"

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

제목: AI 기반 영업실적 보고 자동화 기술 공개

아래 JSON 형식으로 한국어 답변을 작성해줘.

{
    "summary": "제목 기반 핵심 내용",
    "score": 85,
    "reason": "영업기획 담당자에게 중요한 이유",
    "idea": "실제 업무 적용 아이디어",
    "practice": "바이브코딩 실습 과제"
}

score는 0~100 사이의 정수로 작성해.
각 텍스트 항목은 1~2문장으로 작성해.
기사 본문이 없으므로 사실을 지어내지 마.
"""

data = {
    "contents": [
        {
            "parts": [
                {"text": prompt}
            ]
        }
    ],
    "generationConfig": {
        "temperature": 0.2,
        "maxOutputTokens": 2048,
        "responseMimeType": "application/json"
    }
}

print(f"사용 모델: {MODEL}", flush=True)
print("AI 뉴스 분석 요청 중...", flush=True)

start = time.time()

try:
    response = requests.post(
        url,
        headers=headers,
        json=data,
        timeout=(10, 60)
    )

    print("응답 코드:", response.status_code)

    if not response.ok:
        error = response.json().get("error", {})
        print("오류 유형:", error.get("status"))
        raise RuntimeError("Gemini API 호출 실패")

    result = response.json()

    parts = result["candidates"][0]["content"]["parts"]

    answer = "".join(
        part["text"]
        for part in parts
        if "text" in part and not part.get("thought")
    )

    analysis = json.loads(answer)

    required = ["summary", "score", "reason", "idea", "practice"]

    if not all(key in analysis for key in required):
        raise RuntimeError("필수 분석 항목 누락")

    if type(analysis["score"]) is not int or not 0 <= analysis["score"] <= 100:
        raise RuntimeError("중요도 점수 오류")

    print("AI 뉴스 분석 성공!")
    print("========================")

    print(json.dumps(
        analysis,
        ensure_ascii=False,
        indent=2
    ))

    print("========================")
    print(f"소요 시간: {time.time() - start:.1f}초")

except requests.exceptions.Timeout:
    print("API 응답 시간 초과")
    raise


