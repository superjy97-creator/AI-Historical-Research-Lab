"""API 키로 조회 요청이 되는지 확인한다. 상태 코드만 출력하고 키·응답 본문은 출력하지 않는다.

LLM 3사는 모델 목록 조회만 하고 생성 호출은 하지 않으므로 실제 연구 동작까지 확인한 것은 아니다.
OpenAlex 는 실제 검색 1건이라 일일 사용 한도(크레딧)를 조금 쓴다. 비어 있는 키는 요청하지 않는다.
실행: .venv\\Scripts\\python.exe tools/verification/api_key_check.py
"""

from pathlib import Path

import httpx
from dotenv import dotenv_values

values = dotenv_values(Path(__file__).resolve().parents[2] / ".env")

# 이름: (설정 이름, 주소, 키 머리글, 머리글 값 형식, 추가 머리글)
CALLS = {
    "Anthropic 모델 목록": (
        "ANTHROPIC_API_KEY", "https://api.anthropic.com/v1/models", "x-api-key", "{}",
        {"anthropic-version": "2023-06-01"},
    ),
    "OpenAI 모델 목록": ("OPENAI_API_KEY", "https://api.openai.com/v1/models", "Authorization", "Bearer {}", {}),
    "Google 모델 목록": (
        "GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/models", "x-goog-api-key", "{}", {},
    ),
    "OpenAlex 검색": (
        "OPENALEX_API_KEY", "https://api.openalex.org/works?search=joseon&per-page=1", "Authorization", "Bearer {}", {},
    ),
}

for name, (setting, url, header, form, extra) in CALLS.items():
    key = (values.get(setting) or "").strip()
    if not key:
        print(name, "건너뜀(키 공란)")
        continue
    try:
        print(name, httpx.get(url, headers={header: form.format(key), **extra}, timeout=30).status_code)
    except Exception as error:  # noqa: BLE001 - 오류 원문 대신 종류만 보고한다
        print(name, "실패", type(error).__name__)
