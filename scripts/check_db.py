"""두 팀 DB의 접속·암호화·저장·조회를 확인한다. 비밀번호와 접속 주소는 출력하지 않는다.

실행: .venv\\Scripts\\python.exe -m scripts.check_db [--team dev|research|cloud_dev|cloud_research] [--record]
  팀을 생략하면 로컬 설정(dev, research)만 확인한다. 클라우드(Layerbase) 묶음은 이름을 직접 지정할 때만 확인한다.
  --record : 로컬 개발팀 DB에 확인 기록(`개발_기록`) 1건을 남긴다(기록 테이블이라 지워지지 않는다).
             클라우드 쓰기는 아직 승인 전이라 cloud_* 와 함께 쓰면 거절한다.
"""

# [흐름] 설정 읽기 -> 접속 -> 서버·DB 확인 -> 암호화 확인 -> 테이블 수 확인 -> (선택) 기록 저장 후 다시 조회
# [이유] 앱을 만들기 전에 연결 문제를 따로 찾기 위한 점검 도구다. 테이블은 만들지 않는다
import argparse
import sys

import pymysql

from backend.db import (
    ALL_TEAMS,
    CLOUD_TEAMS,
    DbConfigError,
    _is_loopback,
    connect_settings,
    load_settings,
)

# 각 계정에 보여야 하는 테이블 이름. 개수만이 아니라 이름까지 같아야 팀이 뒤바뀐 연결을 잡아낸다
# (클라우드 B안은 두 팀 표가 기본 DB 하나에 있어 DATABASE() 만으로는 팀을 구분할 수 없다)
DEV_TABLES = frozenset({"개발_대화", "개발_메시지", "개발_기록"})
RESEARCH_TABLES = frozenset(
    {
        "연구_사용자",
        "연구_대화",
        "연구_실행",
        "연구_출처",
        "연구_자료접근",
        "연구_기록",
        "연구_보고서",
        "연구_보고서_출처",
        "연구_지식",
    }
)  # 연구팀 v1.2: 연구_사용자·연구_자료접근 추가
EXPECTED_TABLES = {
    "dev": DEV_TABLES,
    "research": RESEARCH_TABLES,
    "cloud_dev": DEV_TABLES,
    "cloud_research": RESEARCH_TABLES,
}


# 오류를 안전하게 출력한다
def _report(team: str, error: Exception) -> None:
    # 오류 원문에는 계정·주소가 담길 수 있어 종류와 번호만 출력한다.
    code = error.args[0] if error.args and isinstance(error.args[0], int) else "-"
    print(f"[{team}] 실패: {type(error).__name__} (코드 {code})")


# 접속에 성공한 뒤의 점검. 하나라도 어긋나면 False 를 돌려준다
def _run_checks(team: str, settings: dict, connection, record: bool) -> bool:
    ok = True
    with connection, connection.cursor() as cursor:
        cursor.execute("SELECT VERSION(), DATABASE(), @@session.time_zone")
        version, database, zone = cursor.fetchone()
        print(f"[{team}] 서버 {version} / DB {database} / 시간대 {zone}")
        if database != settings["database"]:
            print(f"[{team}] 실패: 연결된 DB가 설정과 다릅니다")
            ok = False

        cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        row = cursor.fetchone()
        cipher = row[1] if row else ""
        if settings["tls_mode"] == "required" and not cipher:
            print(f"[{team}] 실패: TLS가 필요한데 암호화되지 않은 연결입니다")
            ok = False
        else:
            print(
                f"[{team}] TLS 모드 {settings['tls_mode']} / 암호화 {'예' if cipher else '아니오(로컬)'}"
            )

        # 실제로 로그인된 계정이 설정한 계정과 같은지 본다(다른 팀 계정으로 잘못 접속한 경우를 잡는다)
        cursor.execute("SELECT SUBSTRING_INDEX(CURRENT_USER(), '@', 1)")
        if cursor.fetchone()[0] != settings["user"]:
            print(f"[{team}] 실패: 로그인된 계정이 설정과 다릅니다")
            ok = False

        # 같은 이름의 뷰(VIEW)를 테이블로 잘못 인정하지 않도록 종류도 함께 읽는다
        cursor.execute(
            "SELECT table_name, table_type FROM information_schema.tables "
            "WHERE table_schema = DATABASE()"
        )
        rows = cursor.fetchall()
        tables = {name for name, _ in rows}
        expected = EXPECTED_TABLES[team]
        print(
            f"[{team}] 접근 가능한 테이블 {len(tables)}개 (기대 {len(expected)}개)"
        )
        if tables != expected or any(kind != "BASE TABLE" for _, kind in rows):
            print(f"[{team}] 실패: 테이블 이름·종류가 이 팀의 설계와 다릅니다")
            ok = False

        # --record 를 준 경우에만 저장한다. commit 으로 확정한 뒤 다시 읽어 실제 저장을 확인한다
        # 값을 %s 로 따로 넘기면 입력값이 SQL 명령으로 해석되는 공격(SQL 삽입)을 막는다
        if record and team == "dev" and ok:
            cursor.execute(
                "INSERT INTO `개발_기록` (`행위자`, `기록_종류`, `요약`) VALUES (%s, %s, %s)",
                ("claude", "test", "check_db 저장·조회 확인(한글 포함)"),
            )
            event_id = cursor.lastrowid
            connection.commit()
            cursor.execute(
                "SELECT `요약` FROM `개발_기록` WHERE `번호` = %s", (event_id,)
            )
            print(f"[dev] 저장·조회 성공: {cursor.fetchone()[0]}")
    return ok


# 한 팀의 점검. 어떤 오류가 나도 다음 팀 점검은 계속하도록 여기서 처리한다
def check_team(team: str, record: bool) -> bool:
    try:
        # 설정은 한 번만 읽고, 같은 값으로 기록 허용 여부 검사·접속·점검을 한다
        settings = load_settings(team)
        # 배포 서버처럼 dev 설정 자체가 Layerbase 를 가리킬 수도 있다. 기록은 이 컴퓨터의 로컬 DB에만 남긴다
        if record and team == "dev" and not _is_loopback(settings["host"]):
            print("거절: 기록 저장은 로컬 DB(루프백 주소)에서만 허용됩니다")
            return False
        connection = connect_settings(settings)
        return _run_checks(team, settings, connection, record)
    except DbConfigError as error:
        print(f"[{team}] 설정 오류: {error}")
    except (pymysql.MySQLError, OSError, TypeError, ValueError) as error:
        _report(team, error)
    return False


# 명령줄 옵션을 읽고 결과를 종료 코드(성공 0, 실패 1)로 알린다
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--team", choices=list(ALL_TEAMS))
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    # 클라우드 저장은 별도 승인 전이므로 조용히 건너뛰지 않고 분명히 거절한다
    if args.record and args.team in CLOUD_TEAMS:
        print("거절: 클라우드 DB 기록 저장은 아직 승인되지 않았습니다(--record 없이 실행하세요)")
        return 1
    teams = [args.team] if args.team else ["dev", "research"]
    results = [check_team(team, args.record) for team in teams]
    print("성공" if all(results) else "실패")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
