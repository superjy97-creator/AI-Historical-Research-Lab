"""스테이징한 추가 줄에서 아래 형태만 파일·건수로 알려 준다(값 미출력).

검사 범위: Git 사용자 이름·이메일, 이메일 형태, Windows 사용자 폴더 경로, Orca 메시지 ID, DB 호스트 형태.
범위 밖(그 밖의 개인정보, 비밀값, 자료 인용)은 확인하지 않는다. 비밀값은 gitleaks 로 따로 검사한다.
시험 코드의 가짜 값도 건수에 들어가므로 해당 줄을 직접 확인한다.
실행: .venv\\Scripts\\python.exe tools/verification/staged_pii_scan.py
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def git(*args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", "-c", "core.quotepath=false", *args],  # noqa: S607
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", check=False,
    )
    # 설정이 없는 `git config` 는 1을 돌려주므로 정상으로 본다
    if result.returncode and not (args[0] == "config" and result.returncode == 1):
        raise SystemExit(f"검사 실패: git {args[0]} 종료 코드 {result.returncode}")
    return result.stdout


names = {git("config", "user.name").strip(), git("config", "user.email").strip()} - {""}
current, hits, lines = "", {}, 0
for line in git("diff", "--cached", "-U0").splitlines():
    if line.startswith("+++ "):
        current = line[6:]
    elif line.startswith("+"):
        lines += 1
        line = line[1:]  # diff 표시 '+' 는 내용이 아니다
        for label, found in (
            ("계정·이메일", any(name.lower() in line.lower() for name in names)),
            ("이메일 형태", re.search(r"(?i)[\w.+-]+@(?!anthropic\.com|example\.)[\w-]+\.[a-z]{2,}", line)),
            ("사용자 경로", re.search(r"(?i)[a-z]:[\\/]+users[\\/]+(?!<|\.\.\.)\w+", line)),
            ("내부 메시지 ID", re.search(r"\bmsg_[0-9a-f]{10,}\b", line)),
            ("클라우드 호스트", re.search(r"(?i)[a-z0-9-]+\.layerbase\.[a-z]{2,}", line)),
        ):
            if found:
                hits[(current, label)] = hits.get((current, label), 0) + 1
if not lines:
    raise SystemExit("검사할 스테이징 내용이 없습니다")
print(f"검사한 추가 줄 {lines}:", hits or "해당 형태 없음")
