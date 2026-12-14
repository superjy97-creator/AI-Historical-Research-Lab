"""로컬·클라우드 12개 표를 읽기 전용으로 점검한다. 본문 값은 출력하지 않고 건수·번호·시각만 보인다.

실행: .venv\\Scripts\\python.exe tools/verification/db_audit.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

from backend.db import connect

load_dotenv(ROOT / ".env")

# 이름: (필요한 표, 질의)
CHECKS = {
    "대화별 메시지 수(대화번호, 에이전트, 건수, 순번 중복, 저장 순번 최소·최대)": (
        "개발_메시지",
        ("SELECT d.`번호`, d.`에이전트`, COUNT(m.`번호`), COUNT(m.`번호`)-COUNT(DISTINCT m.`순번`), MIN(m.`순번`), "
        "MAX(m.`순번`) FROM `개발_대화` d LEFT JOIN `개발_메시지` m ON m.`대화_번호`=d.`번호` GROUP BY 1,2 ORDER BY 1"),
    ),
    "메시지 원본ID 중복 / 같은 대화의 같은 본문 반복": (
        "개발_메시지",
        "SELECT COUNT(*)-COUNT(DISTINCT `원본_ID`), COUNT(*)-COUNT(DISTINCT `대화_번호`,`내용_해시`) FROM `개발_메시지`",
    ),
    "메시지 고아 행(대화 없음)": (
        "개발_메시지",
        "SELECT COUNT(*) FROM `개발_메시지` m LEFT JOIN `개발_대화` d ON d.`번호`=m.`대화_번호` WHERE d.`번호` IS NULL",
    ),
    "개발_기록 발생시각의 시:분(UTC)별 건수": (
        "개발_기록",
        ("SELECT DATE_FORMAT(`발생시각`,'%H:%i'), COUNT(*), COUNT(DISTINCT DATE(`발생시각`)) FROM `개발_기록` "
        "GROUP BY 1 ORDER BY 2 DESC LIMIT 6"),
    ),
    "연구_실행(번호, 대화, 단계, 상태, 호출수, 모의 여부)": (
        "연구_실행",
        ("SELECT r.`번호`, r.`대화_번호`, r.`단계`, r.`상태`, r.`모델_호출수`, "
        "JSON_VALUE(e.`부가정보`,'$.mock') FROM `연구_실행` r LEFT JOIN `연구_기록` e "
        "ON e.`실행_번호`=r.`번호` AND e.`순번`=1 ORDER BY 1"),
    ),
    "연구_기록 종류별(건수, 단계 NULL, 내용 NULL, 모델 NULL, 출처 NULL)": (
        "연구_기록",
        ("SELECT `기록_종류`, COUNT(*), SUM(`단계` IS NULL), SUM(`내용` IS NULL), SUM(`모델` IS NULL), "
        "SUM(`출처_번호` IS NULL) FROM `연구_기록` GROUP BY 1"),
    ),
    "승인 결정과 요청의 짝(결정 수, 짝 맞는 수)": (
        "연구_기록",
        ("SELECT COUNT(*), COUNT(q.`번호`) FROM `연구_기록` d LEFT JOIN `연구_기록` q ON q.`번호`=d.`승인요청_번호` "
        "AND q.`실행_번호`=d.`실행_번호` AND q.`기록_종류`='hitl_request' WHERE d.`기록_종류`='hitl_decision'"),
    ),
    "보고서(번호, 실행, 판, 본문 길이, 생성시각)": (
        "연구_보고서",
        "SELECT `번호`, `실행_번호`, `판번호`, CHAR_LENGTH(`본문`), `생성시각` FROM `연구_보고서` ORDER BY 1",
    ),
    "본문이 같은 보고서 묶음별 건수": (
        "연구_보고서",
        "SELECT COUNT(*) FROM `연구_보고서` GROUP BY SHA2(`본문`,256)",
    ),
    "보고서 인용(보고서, 출처, 표시, 결과)": (
        "연구_보고서_출처",
        "SELECT `보고서_번호`, `출처_번호`, `인용_표시`, `검증_결과` FROM `연구_보고서_출처` ORDER BY 1,2",
    ),
    "자료접근(사용자, 건수, 서로 다른 출처)": (
        "연구_자료접근",
        "SELECT `사용자_번호`, COUNT(*), COUNT(DISTINCT `출처_번호`) FROM `연구_자료접근` GROUP BY 1",
    ),
    "지식 종류별(건수, 실행 NULL, 근거 NULL, 출처 NULL, 검증됨)": (
        "연구_지식",
        ("SELECT `지식_종류`, COUNT(*), SUM(`실행_번호` IS NULL), SUM(`근거_기록_번호` IS NULL), SUM(`출처_번호` IS NULL), "
        "SUM(`검증_상태`='verified') FROM `연구_지식` GROUP BY 1"),
    ),
    "지식 소유 불일치(대화 주인과 다른 행)": (
        "연구_지식",
        ("SELECT COUNT(*) FROM `연구_지식` k JOIN `연구_대화` c ON c.`번호`=k.`대화_번호` "
        "WHERE c.`사용자_번호`<>k.`사용자_번호`"),
    ),
}

for team in ("dev", "cloud_dev", "research", "cloud_research"):
    print(f"\n===== {team}")
    try:
        connection = connect(team)
    except Exception as error:  # noqa: BLE001 - 오류 원문에는 접속 정보가 있을 수 있다
        print("접속 실패:", type(error).__name__)
        continue
    try:
        cursor = connection.cursor()
        # 한 시점의 값으로 점검하고 쓰기를 막는다
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        cursor.execute("SELECT `table_name` FROM information_schema.tables WHERE table_schema = DATABASE()")
        prefix = "개발_" if team.endswith("dev") else "연구_"
        tables = sorted(name for (name,) in cursor.fetchall() if name.startswith(prefix))
        for table in tables:
            cursor.execute(
                "SELECT `column_name`, `is_nullable` FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = %s ORDER BY ordinal_position",
                (table,),
            )
            columns = cursor.fetchall()
            sums = ", ".join(f"SUM(`{name}` IS NULL)" for name, _ in columns)
            cursor.execute(f"SELECT COUNT(*), {sums} FROM `{table}`")  # noqa: S608 - DB가 알려 준 이름
            total, *nulls = cursor.fetchone()
            empty = {name: int(count) for (name, _), count in zip(columns, nulls, strict=True) if count}
            print(f"{table}: {total}행, NULL 있는 열 {empty}")
        for title, (table, query) in CHECKS.items():
            if table in tables:
                cursor.execute(query)
                print(f"- {title}: {[tuple(str(v) if v is not None else None for v in row) for row in cursor.fetchall()]}")
    finally:
        connection.close()
