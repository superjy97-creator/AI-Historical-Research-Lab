"""12개 표의 시간 열과 시각의 앞뒤 순서를 로컬·클라우드에서 읽기만 해 점검한다(값은 시각·건수만 출력).

사용: .venv\\Scripts\\python.exe -X utf8 -m tools.verification.time_audit
"""

from backend.db import connect

COLUMNS = (
    "SELECT table_name, column_name, column_type FROM information_schema.columns "
    "WHERE table_schema = DATABASE() AND data_type IN ('timestamp','datetime','date','time') "
    "ORDER BY table_name, ordinal_position"
)
# (이름, 0 이어야 하는 건수 조회)
ORDER_CHECKS = {
    "dev": {
        "메시지 발생 > 저장": "SELECT COUNT(*) FROM `개발_메시지` WHERE `발생시각` > `생성시각`",
        "메시지 < 대화 시작": (
            "SELECT COUNT(*) FROM `개발_메시지` m JOIN `개발_대화` d ON d.`번호` = m.`대화_번호` "
            "WHERE m.`발생시각` < d.`시작시각`"
        ),
    },
    "research": {
        "대화 수정 < 생성": "SELECT COUNT(*) FROM `연구_대화` WHERE `수정시각` < `생성시각`",
        "실행 시각 역전": (
            "SELECT COUNT(*) FROM `연구_실행` WHERE `생존신호_시각` < `시작시각` "
            "OR `종료시각` < `시작시각` OR `수정시각` < `생성시각`"
        ),
        "기록 < 실행 생성": (
            "SELECT COUNT(*) FROM `연구_기록` e JOIN `연구_실행` r ON r.`번호` = e.`실행_번호` "
            "WHERE e.`생성시각` < r.`생성시각` - INTERVAL 1 SECOND"
        ),
        "보고서 < 실행 생성": (
            "SELECT COUNT(*) FROM `연구_보고서` e JOIN `연구_실행` r ON r.`번호` = e.`실행_번호` "
            "WHERE e.`생성시각` < r.`생성시각`"
        ),
        "열람시각 1분 넘게 어긋남": (
            "SELECT COUNT(*) FROM `연구_자료접근` WHERE ABS(TIMESTAMPDIFF(SECOND, `열람시각`, `생성시각`)) > 60"
        ),
    },
}


def main() -> int:
    bad = 0
    for base, checks in ORDER_CHECKS.items():
        for team in (base, f"cloud_{base}"):
            connection = connect(team)
            with connection, connection.cursor() as cursor:
                cursor.execute("SELECT @@system_time_zone")
                print(f"[{team}] 서버 시간대 {cursor.fetchone()[0]} (접속 세션은 UTC)")
                cursor.execute(COLUMNS)
                for table, column, kind in cursor.fetchall():
                    cursor.execute(
                        f"SELECT COUNT(*), COUNT(`{column}`), MIN(`{column}`), MAX(`{column}`), "  # noqa: S608 - 카탈로그 이름
                        f"SUM(`{column}` > UTC_TIMESTAMP(6) + INTERVAL 5 MINUTE) FROM `{table}`"
                    )
                    rows, filled, low, high, future = cursor.fetchone()
                    bad += int(future or 0)
                    print(f"  {table}.{column} {kind}: 행 {rows}, 값 {filled}, {low} ~ {high}, 미래 {future or 0}")
                for name, query in checks.items():
                    cursor.execute(query)
                    count = cursor.fetchone()[0]
                    bad += count
                    print(f"  검사 {name}: {count}")
    print(f"이상 건수 합계: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
