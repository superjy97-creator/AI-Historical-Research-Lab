"""팀별 DB의 표별 행 수와 개발_메시지 설명을 읽기 전용으로 확인한다(접속 정보는 출력하지 않는다).

실행: .venv\\Scripts\\python.exe tools/verification/db_counts.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

from backend.db import connect

load_dotenv(ROOT / ".env")

for team in ("dev", "cloud_dev", "research", "cloud_research"):
    try:
        connection = connect(team)
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT `table_name`, `table_comment` FROM information_schema.tables "
                "WHERE table_schema = DATABASE() ORDER BY 1"
            )
            counts = []
            for name, comment in cursor.fetchall():
                cursor.execute(f"SELECT COUNT(*) FROM `{name}`")  # noqa: S608 - DB가 알려 준 표 이름
                counts.append((name, cursor.fetchone()[0]))
                if name == "개발_메시지":
                    print(team, "개발_메시지 설명:", comment)
            print(team, counts)
        finally:
            connection.close()
    except Exception as error:  # noqa: BLE001 - 오류 원문에는 접속 정보가 있을 수 있다
        print(team, "확인 실패:", type(error).__name__)
