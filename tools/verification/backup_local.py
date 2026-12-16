"""로컬 개발팀·연구팀 DB를 SQL 파일로 백업하고 표별 행 수·SHA256을 기록한다(접속 정보는 출력하지 않는다).

실행: .venv\\Scripts\\python.exe -m tools.verification.backup_local <출력폴더>
출력 폴더는 GitHub·Obsidian 대상이 아닌 곳(프로젝트 내 '이전용_보관')을 쓴다.
"""

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.db import connect_settings, load_settings

TOOLS = {
    "MariaDB": r"C:\Program Files\MariaDB 11.8\bin\mariadb-dump.exe",
    "MySQL": r"C:\Program Files\MySQL\MySQL Server 8.4\bin\mysqldump.exe",
}


def main(out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"만든_시각_KST": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"), "백업": []}
    failed = False
    for team in ("dev", "research"):
        s = load_settings(team)
        if s["host"] not in {"127.0.0.1", "localhost", "::1"}:
            print(team, "로컬이 아니어서 건너뜀")
            failed = True
            continue
        conn = connect_settings(s)
        cur = conn.cursor()
        cur.execute("SELECT VERSION()")
        version = cur.fetchone()[0]
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_type='BASE TABLE' ORDER BY 1"
        )
        tables = [r[0] for r in cur.fetchall()]
        counts = {}
        for t in tables:
            cur.execute(f"SELECT COUNT(*) FROM `{t}`")  # noqa: S608 - DB가 알려 준 표 이름
            counts[t] = cur.fetchone()[0]
        conn.close()
        kind = "MariaDB" if "MariaDB" in version else "MySQL"
        stamp = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y%m%d_%H%M")
        target = out_dir / f"local_{team}_{stamp}.sql"
        cmd = [
            TOOLS[kind], "--host", s["host"], "--port", str(s["port"]), "--user", s["user"],
            "--single-transaction", "--triggers",
            "--default-character-set=utf8mb4", "--skip-ssl", "--result-file", str(target),
            s["database"],
        ]
        env = {**os.environ, "MYSQL_PWD": s["password"]}
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)  # noqa: S603
        if result.returncode != 0:
            print(team, "덤프 실패", result.returncode, result.stderr[:200].replace(s["password"], "***"))
            failed = True
            continue
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        report["백업"].append(
            {"팀": team, "서버": version, "파일": target.name, "크기": target.stat().st_size,
             "sha256": digest, "표별_행수": counts}
        )
        print(team, version, target.name, target.stat().st_size, "bytes", digest[:16], counts)
    (out_dir / "backup_manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
