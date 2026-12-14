"""저장소 스키마(db/100·110)로 만든 일회용 DB 와 실제 로컬·클라우드의 12개 표 구조를 대조한다(읽기만 한다).

열(이름·형식·NULL·기본값·설명), 색인, 외래 키, CHECK, 표 설명을 비교한다. 데이터는 읽지 않는다.
사용: .venv\\Scripts\\python.exe -X utf8 -m tools.verification.schema_compare
"""

from backend.db import connect
from scripts.setup_cloud_schema import statements
from tools.verification.ddl_denial_throwaway import throwaway_server

QUERIES = {
    "표 설명": "SELECT table_name, table_comment FROM information_schema.tables WHERE table_schema = DATABASE()",
    "열": (
        "SELECT table_name, column_name, column_type, is_nullable, column_default, extra, column_comment, "
        "collation_name FROM information_schema.columns WHERE table_schema = DATABASE()"
    ),
    "색인": (
        "SELECT table_name, index_name, seq_in_index, column_name, non_unique "
        "FROM information_schema.statistics WHERE table_schema = DATABASE()"
    ),
    "외래 키": (
        "SELECT table_name, constraint_name, column_name, referenced_table_name, referenced_column_name "
        "FROM information_schema.key_column_usage WHERE table_schema = DATABASE() AND referenced_table_name IS NOT NULL"
    ),
}


def snapshot(cursor) -> dict[str, set[tuple]]:
    result = {}
    for name, query in QUERIES.items():
        cursor.execute(query)
        result[name] = {tuple(row) for row in cursor.fetchall()}
    # 앱 계정에는 information_schema.check_constraints 가 비어 보여, 표 정의문에서 CHECK 를 읽는다
    result["CHECK"] = set()
    for table in sorted({row[0] for row in result["표 설명"]}):
        cursor.execute(f"SHOW CREATE TABLE `{table}`")
        for line in cursor.fetchone()[1].splitlines():
            if "CHECK (" in line:
                result["CHECK"].add((table, line.strip().rstrip(",")))
    return result


def main() -> int:
    with throwaway_server() as (server, _port), server.cursor() as cursor:
        cursor.execute("CREATE DATABASE t CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        cursor.execute("USE t")
        for filename in ("100_ahrl_dev.sql", "110_ahrl_research.sql"):
            for statement in statements(filename):
                cursor.execute(statement)
        design = snapshot(cursor)
    tables = {row[0] for row in design["표 설명"]}
    print(f"저장소 스키마: 표 {len(tables)}개")
    total = 0
    # 로컬은 팀별 DB 둘, 클라우드는 DB 하나(12표)다
    for target, teams in (("local", ("dev", "research")), ("cloud", ("cloud_dev", "cloud_research"))):
        live: dict[str, set[tuple]] = {name: set() for name in design}
        for team in teams:
            connection = connect(team)
            with connection, connection.cursor() as cursor:
                for name, rows in snapshot(cursor).items():
                    live[name] |= rows
        for name in design:
            only_design, only_live = design[name] - live[name], live[name] - design[name]
            total += len(only_design) + len(only_live)
            if only_design or only_live:
                where = sorted({f"{r[0]}.{r[1]}" if name != "표 설명" else r[0] for r in only_design | only_live})
                print(f"[{target}] {name} 차이: {', '.join(where)}")
    print(f"구조 차이 합계: {total}")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
