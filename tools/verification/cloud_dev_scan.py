"""클라우드 개발 표의 글을 읽기 전용으로 다시 검사해 보류 유형별 건수만 알려 준다(값 미출력).

검사 규칙은 전송 선별과 같은 `scripts.collect_dev.cloud_risks` 를 쓴다.
한계: 같은 규칙이므로 규칙이 놓치는 것은 여기서도 놓친다. 수업 자료 인용·요약은 검사하지 않는다.
실행: .venv\\Scripts\\python.exe tools/verification/cloud_dev_scan.py
"""

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

from backend.db import connect
from scripts import collect_dev

load_dotenv(ROOT / ".env")
HEX64 = re.compile(r"[0-9a-f]{64}")
# 구조 열만 이름으로 빼고 가명·해시 형식을 따로 확인한다. 일지의 원본_ID 는 글자가 섞여 본문처럼 검사한다
HASH_COLUMNS = {
    "개발_대화": {"오르카_세션번호"}, "개발_메시지": {"원본_ID", "내용_해시"}, "개발_기록": set(),
}

mask = collect_dev.make_masker(identities=collect_dev._local_identities())
connection = connect("cloud_dev")
try:
    cursor = connection.cursor()
    for table in ("개발_대화", "개발_메시지", "개발_기록"):
        cursor.execute(f"SELECT * FROM `{table}`")  # noqa: S608 - 고정된 표 이름
        rows = cursor.fetchall()
        columns = [column[0] for column in cursor.description]
        hits = Counter()
        for row in rows:
            found = set()
            for column, value in zip(columns, row, strict=True):
                if not isinstance(value, str):
                    continue
                if column in HASH_COLUMNS[table]:
                    if not HEX64.fullmatch(value):
                        found.add("가명·해시 형식 아님")
                    continue
                found |= collect_dev.cloud_risks(mask, value)
            hits.update(found)
        print(table, len(rows), dict(hits) or "해당 없음")
finally:
    connection.close()
