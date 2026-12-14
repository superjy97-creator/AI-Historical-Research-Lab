"""[관리자용 · Layerbase B안] 클라우드 기본 DB에 두 팀의 테이블 12개를 만드는 도구(설계 v1.2 §11).

B안은 Layerbase 기본 DB 하나에 개발 3표와 연구 9표를 함께 둔다. 앱 계정에는 구조 변경(DDL) 권한이
없으므로 이 도구는 관리자 계정으로 접속해 db/100·110 SQL 을 적용한다. 첫 구축·재프로비저닝·이전(C-2)처럼
비어 있는 DB에 스키마를 다시 만들 때 쓴다. 데이터 복구·이전·부분 재개 도구는 아니다.

[흐름] .env 의 CLOUD_* 에서 접속 대상·TLS만 읽기 -> 두 묶음이 같은 기본 DB인지 확인 -> 대시보드 Direct 값 대조
       -> 관리자 계정 입력 -> 접속·대상 DB 확인 -> 표 판정(0개만 적용, 정확한 12표는 생략, 그 외 중단)
       -> '적용' 확인 -> 직전 재확인 -> 적용 -> 12표 재대조
[안전] 관리자 사용자명·비밀번호는 실행할 때만 입력받고 .env·명령 인자·출력에 남기지 않는다. 화면에 보이는
       입력으로 바뀌는 환경이면 접속하지 않고 중단한다. 계정 생성·권한 부여(910)는 하지 않는다(DBeaver 절차).
       DDL 은 실행 즉시 확정(암묵 커밋)되므로 적용 중 오류가 나면 자동 재시도·이어서 하기 없이 멈춘다.

실행: .venv\\Scripts\\python.exe -m scripts.setup_cloud_schema
"""

from __future__ import annotations

import getpass
import warnings
from pathlib import Path

import pymysql

from backend.db import DbConfigError, connect_settings, load_settings

ROOT = Path(__file__).resolve().parents[1]
# 무료 플랜에서 백업·이전·복원 대상이 되는 Layerbase 공급(기본) DB. 다른 DB에는 적용하지 않는다
CLOUD_DATABASE = "ai_historical_research_lab"
# 적용 순서(개발 -> 연구)와 각 파일이 만드는 표
SCHEMAS = (
    ("100_ahrl_dev.sql", frozenset({"개발_대화", "개발_메시지", "개발_기록"})),
    (
        "110_ahrl_research.sql",
        frozenset(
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
        ),
    ),
)
ALL_TABLES = frozenset().union(*(tables for _, tables in SCHEMAS))
CONFIRM_WORD = "적용"


class SetupStop(Exception):
    """쓰기 전에(또는 적용 중 오류로) 멈춰야 하는 상황. 메시지에는 비밀값·접속 주소를 넣지 않는다."""


# DB 드라이버는 한 번에 한 문장씩 실행하므로 파일을 문장 단위로 자른다
def statements(filename: str) -> list[str]:
    """주석 줄을 빼고 세미콜론 기준으로 문장을 나눈다(이 폴더의 SQL은 문자열 안에 세미콜론이 없다)."""
    text = (ROOT / "db" / filename).read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.strip().startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


# 두 클라우드 묶음에서 접속 대상·TLS만 읽는다. 앱 계정 USER·PASSWORD 는 요구하지 않는다(계정은 스키마 뒤에 만든다)
# 일반 서비스용 DEV_DB_*·RESEARCH_DB_* 로는 대신 읽지 않는다(로컬 PC에서는 로컬 DB를 가리킨다)
def cloud_target() -> dict:
    dev = load_settings("cloud_dev", credentials=False)
    research = load_settings("cloud_research", credentials=False)
    keys = ("host", "port", "database")
    if any(dev[key] != research[key] for key in keys):
        raise DbConfigError("B안: CLOUD_DEV_DB_* 와 CLOUD_RESEARCH_DB_* 의 HOST·PORT·NAME 이 같아야 합니다")
    if dev["database"] != CLOUD_DATABASE:
        raise DbConfigError(f"대상 DB는 Layerbase 기본 DB({CLOUD_DATABASE})여야 합니다")
    return dev


# 입력 취소(Ctrl+C)·입력 끝(EOF)은 오류 화면 없이 중단으로 바꾼다
def ask(prompt: str) -> str:
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        raise SetupStop("입력이 취소되어 중단합니다") from None


# .env 의 HOST·PORT 가 두 묶음끼리 같다는 것만으로는 승인된 Layerbase 대상임이 입증되지 않는다.
# 관리자 자격증명을 받기 전에, 사용자가 대시보드 Direct 화면에서 따로 확인한 값을 입력받아 대조한다(값은 출력하지 않음)
def confirm_direct(target: dict) -> None:
    host = ask("대시보드 Direct 호스트(대조용, 출력되지 않음): ").strip()
    port = ask("대시보드 Direct 포트: ").strip()
    if host.lower() != target["host"].lower() or port != str(target["port"]):
        raise SetupStop("대시보드 Direct 값과 .env 의 CLOUD_* 값이 달라 접속하지 않고 중단합니다(포트는 유휴 뒤 바뀔 수 있음)")


# 관리자 비밀번호는 화면에 보이지 않게 입력받는다. 숨김 입력이 불가능해 화면에 보이는 입력으로
# 바뀌려 하면(GetPassWarning) 그 전에 중단한다. 취소(Ctrl+C)·입력 끝(EOF)도 접속 없이 중단한다
def ask_admin() -> tuple[str, str]:
    try:
        user = ask("Layerbase 관리자 사용자명: ").strip()
        if not user:
            raise SetupStop("관리자 사용자명이 비어 있어 중단합니다")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Layerbase 관리자 비밀번호(화면에 표시되지 않음): ")
    except getpass.GetPassWarning:
        raise SetupStop("비밀번호를 숨겨서 입력할 수 없는 환경이라 중단합니다") from None
    except (EOFError, KeyboardInterrupt):
        raise SetupStop("입력이 취소되어 접속하지 않고 중단합니다") from None
    if not password:
        raise SetupStop("관리자 비밀번호가 비어 있어 중단합니다")
    return user, password


# 현재 DB의 표·뷰 이름과 종류를 읽는다(관리자는 모든 객체를 본다). 데이터는 읽지 않는다
def objects(cursor) -> list[tuple[str, str]]:
    cursor.execute(
        "SELECT table_name, table_type FROM information_schema.tables WHERE table_schema = DATABASE()"
    )
    return [(name, kind) for name, kind in cursor.fetchall()]


# 판정: 아무것도 없으면 적용, 설계와 이름·종류가 정확히 같은 12표면 생략, 그 외(부분 적용·뷰·예상 밖 객체)는 쓰기 전에 중단
# [이유] 일부만 있는 상태에서 이어서 만들면 이름이 같아도 구조가 다른 표를 맞다고 믿게 된다(12/12 로컬 합의와 같은 원칙)
def plan(rows: list[tuple[str, str]]) -> str:
    if not rows:
        return "apply"
    names = {name for name, _ in rows}
    if names == ALL_TABLES and len(rows) == len(ALL_TABLES) and all(kind == "BASE TABLE" for _, kind in rows):
        return "skip"
    raise SetupStop(
        f"기존 표·뷰 {len(rows)}개가 설계(12표)와 달라 쓰기 전에 중단합니다. "
        "DBeaver 에서 SHOW FULL TABLES 로 상태를 확인해 보고해 주세요"
    )


# 적용 직후 다시 읽어 12표가 이름·종류 그대로인지 확인한다
def verify(cursor) -> None:
    rows = objects(cursor)
    if {name for name, _ in rows} != ALL_TABLES or len(rows) != len(ALL_TABLES) or any(
        kind != "BASE TABLE" for _, kind in rows
    ):
        raise SetupStop(f"적용 후 표·뷰가 {len(rows)}개로 설계(12표)와 다릅니다. 다시 실행하지 말고 보고해 주세요")


# 고정된 순서(100 -> 110)로 한 문장씩 실행한다. 오류가 나면 그 자리에서 멈춘다(재시도·이어서 하기 없음)
def apply(cursor) -> None:
    for filename, _ in SCHEMAS:
        for statement in statements(filename):
            try:
                cursor.execute(statement)
            except pymysql.MySQLError as error:
                code = error.args[0] if error.args and isinstance(error.args[0], int) else "-"
                raise SetupStop(
                    f"{filename} 적용 중 오류(코드 {code}). 이미 만든 표는 되돌려지지 않습니다. "
                    "다시 실행하지 말고 DBeaver 에서 SHOW FULL TABLES 로 상태를 확인해 보고해 주세요"
                ) from None


def run() -> None:
    target = cloud_target()
    print(f"대상: Layerbase 기본 DB {CLOUD_DATABASE} (TLS 인증서·호스트 이름 검증)")
    print("접속 주소는 표시하지 않습니다. 대시보드 Direct 화면의 호스트·포트를 입력해 .env 와 대조합니다.")
    confirm_direct(target)
    user, password = ask_admin()
    with connect_settings({**target, "user": user, "password": password}) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT DATABASE()")
        if cursor.fetchone()[0] != CLOUD_DATABASE:
            raise SetupStop("접속한 DB가 대상 DB와 달라 중단합니다")
        if plan(objects(cursor)) == "skip":
            print(f"이미 있음: 표 {len(ALL_TABLES)}개의 이름·종류가 설계와 일치해 적용을 생략합니다(구조 검증은 아님)")
            return
        answer = ask(f"비어 있는 {CLOUD_DATABASE}에 표 12개를 만듭니다. 진행하려면 '{CONFIRM_WORD}' 입력: ")
        if answer.strip() != CONFIRM_WORD:
            raise SetupStop("확인 문구가 달라 적용하지 않고 중단합니다")
        # 확인을 기다리는 동안 상태가 바뀌었을 수 있어 첫 DDL 직전에 같은 연결에서 다시 확인한다
        # (운영 전제: 이 도구를 실행하는 동안 다른 초기화·수동 DDL 을 하지 않는다)
        if objects(cursor):
            raise SetupStop("확인하는 동안 표·뷰가 생겨 적용하지 않고 중단합니다. DBeaver 에서 상태를 확인해 보고해 주세요")
        apply(cursor)
        verify(cursor)
    print(f"적용 완료: 표 {len(ALL_TABLES)}개 생성·이름·종류 확인. 다음은 DBeaver 에서 앱 계정 생성과 910 권한 적용입니다")


def main() -> int:
    """비밀값·접속 주소 없이 결과만 표시한다. 실패하면 1을 돌려준다."""
    try:
        run()
    except DbConfigError as error:  # 설정 안내 문구에는 비밀값이 없다
        print(f"설정 오류: {error}")
        return 1
    except SetupStop as error:
        print(f"중단: {error}")
        return 1
    except (pymysql.MySQLError, OSError) as error:
        # 드라이버 오류 메시지에는 계정·주소가 들어갈 수 있어 종류와 번호만 보인다
        code = error.args[0] if error.args and isinstance(error.args[0], int) else "-"
        print(f"실패: {type(error).__name__} (코드 {code}). 다시 실행하기 전에 DBeaver 에서 상태를 확인하세요")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
