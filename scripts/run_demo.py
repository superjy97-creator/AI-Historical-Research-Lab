"""시연용으로 서버(FastAPI)와 화면(Streamlit)을 한 번에 켠다. Ctrl+C 로 둘 다 끈다.

[흐름] 설정 확인 -> 서버 켜기 -> 화면 켜기(브라우저가 열린다). 비밀값은 출력하지 않는다.

  리허설(모의 응답, 로컬 DB):  .venv\\Scripts\\python.exe -m scripts.run_demo
  Layerbase 로 시연:           .venv\\Scripts\\python.exe -m scripts.run_demo --cloud
  실제 AI 호출(비용 발생):     위 명령에 --real 을 붙이고 화면 사이드바에 본인 키를 넣는다
"""

import argparse
import os
import secrets
import subprocess
import sys

from backend.config import setting
from backend.db import ROOT

API = "http://127.0.0.1:9000"


def main() -> int:
    parser = argparse.ArgumentParser(description="시연 서버·화면 실행")
    parser.add_argument("--cloud", action="store_true", help="Layerbase(CLOUD_* 설정)를 사용")
    parser.add_argument("--real", action="store_true", help="실제 LLM 호출(비용 발생)")
    args = parser.parse_args()
    env = {
        **os.environ,
        "AHRL_MOCK_LLM": "false" if args.real else "true",
        "AHRL_DB_TARGET": "cloud" if args.cloud else "",
        "AHRL_DEV_VIEW": "true",
        "API_BASE_URL": API,
    }
    if len(setting("AUTH_TOKEN_PEPPER")) < 32:
        env["AUTH_TOKEN_PEPPER"] = secrets.token_hex(32)
        print("AUTH_TOKEN_PEPPER 가 없어 이번 실행에만 쓰는 임시값을 만들었습니다.")
        print("끄면 발급한 토큰·복구 코드는 다시 쓸 수 없습니다(시연 때 새로 발급하세요).")
    print(f"DB: {'Layerbase' if args.cloud else '내 PC'} / AI: {'실제 호출' if args.real else '모의 응답'}")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "9000"],
        cwd=ROOT, env=env,
    )
    try:
        return subprocess.call(
            [sys.executable, "-m", "streamlit", "run", "frontend/streamlit_app.py",
             "--server.address", "127.0.0.1", "--browser.gatherUsageStats", "false"],
            cwd=ROOT, env=env,
        )
    except KeyboardInterrupt:
        return 0
    finally:
        server.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
