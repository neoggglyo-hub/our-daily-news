
import os
import requests

API_KEY = os.environ.get("GEMINI_API_KEY")

if not API_KEY:
    raise RuntimeError("API 키가 등록되지 않았습니다.")

url = "https://generativelanguage.googleapis.com/v1beta/models"

headers = {
    "x-goog-api-key": API_KEY
}

print("Gemini API 연결 시도 중...", flush=True)

response = requests.get(
    url,
    headers=headers,
    timeout=30
)

print("응답 상태 코드:", response.status_code)

if response.ok:
    print("Gemini API 연결 성공!")
    print("사용 가능한 AI 모델 목록")
    print("==========================")

    for model in response.json().get("models", []):
        methods = model.get(
            "supportedGenerationMethods", []
        )

        if "generateContent" in methods:
            print(model["name"])

else:
    print("API 연결 실패")
    print(response.text)
    raise RuntimeError("Gemini API 오류")

