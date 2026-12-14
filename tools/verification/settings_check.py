"""설정의 존재·길이만 확인한다. 값은 출력하지 않는다.

실행: .venv\\Scripts\\python.exe tools/verification/settings_check.py
"""

from pathlib import Path

from dotenv import dotenv_values

values = dotenv_values(Path(__file__).resolve().parents[2] / ".env")
SECRETS = ("AUTH_TOKEN_PEPPER", "AUTH_IP_HASH_KEY", "AHRL_COLLECT_ID_KEY", "RESEARCH_ACCESS_CODE")
OTHERS = (
    "OPENALEX_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "OWNER_USER_ID",
    "OWNER_SERVER_KEYS_ALLOWED", "AHRL_MOCK_LLM", "API_BASE_URL",
)

for name in SECRETS + OTHERS:
    value = (values.get(name) or "").strip()
    note = ("32자 이상" if len(value) >= 32 else "32자 미만") if value and name in SECRETS else ""
    print(name, "설정" if value else "공란", note)

filled = [values[name] for name in SECRETS if values.get(name)]
print("비밀키끼리 서로 다름:", len(set(filled)) == len(filled))
