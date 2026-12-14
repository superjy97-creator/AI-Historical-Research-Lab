"""Layerbase(클라우드) 앱 계정의 권한·격리 확인. 읽기만 하며 데이터를 저장하지 않는다.

CLOUD_DEV_DB_*·CLOUD_RESEARCH_DB_* 가 설정되지 않은 PC에서는 건너뛴다.
"""

# [이유] 클라우드 계정은 인터넷 어디서나('%') 접속할 수 있어, 910 권한 파일보다 넓은 권한이 하나라도 있으면 안 된다
import re

import pymysql
import pytest

from backend.db import DbConfigError, connect, load_settings
from tests.test_db_local import DENIED, actual_privileges, expected_privileges

CLOUD_ACCOUNTS = {"cloud_research": "ahrl_research_user", "cloud_dev": "ahrl_dev_user"}
# 다른 팀 테이블 하나씩(읽기 시도만, LIMIT 0 이라 행을 가져오지 않는다)
OTHER_TEAM_TABLE = {
    "cloud_dev": ("cloud_research", "연구_사용자"),
    "cloud_research": ("cloud_dev", "개발_기록"),
}


# 이 프로젝트의 클라우드 DB 이름(설정값을 SQL 에 넣기 전에 이 목록으로 확인한다)
# B안: 클라우드는 기본 DB 하나에 두 팀 표를 함께 둔다
CLOUD_DATABASES = {"ai_historical_research_lab"}
MISSING = "설정 항목이 비어 있습니다"


# 클라우드 설정이 아예 없을 때만 건너뛴다. 설정은 있는데 TLS·포트·인증서가 틀리면 실패로 드러낸다
def _cloud_settings_or_skip(team):
    try:
        return load_settings(team)
    except DbConfigError as error:
        if str(error).startswith(MISSING):
            pytest.skip(f"클라우드 설정 없음: {error}")
        pytest.fail(f"클라우드 설정 오류: {error}")


def _cloud_or_skip(team):
    _cloud_settings_or_skip(team)
    return connect(team)


# B안: 두 클라우드 묶음이 같은 인스턴스(호스트·포트)의 같은 기본 DB를 가리켜야 공동 배치가 입증된다
# 값은 출력하지 않고 일치 여부만 본다(실패 메시지도 고정 문구)
def test_클라우드_두_묶음이_같은_기본_DB():
    dev = _cloud_settings_or_skip("cloud_dev")
    research = _cloud_settings_or_skip("cloud_research")
    same = all(dev[k] == research[k] for k in ("host", "port", "database"))
    if not same:
        pytest.fail("CLOUD_DEV_DB_* 와 CLOUD_RESEARCH_DB_* 의 HOST·PORT·NAME 이 서로 다릅니다")
    if research["database"] not in CLOUD_DATABASES:
        pytest.fail("클라우드 DB 이름이 이 프로젝트의 기본 DB 이름이 아닙니다")


# 직접 권한이 910 파일과 정확히 같고, 역할·전역 권한·재부여 권한이 없으며, TLS 가 계정에 강제되어 있다
@pytest.mark.parametrize("team", ["cloud_research", "cloud_dev"])
def test_클라우드_직접_권한이_910과_같음(team):
    connection = _cloud_or_skip(team)
    try:
        actual = actual_privileges(connection)
        user = CLOUD_ACCOUNTS[team]
        assert actual["account"] == f"{user}@%"
        assert actual["role"] is None  # 지금 켜진 역할 없음
        assert actual["global"] == {"USAGE"}
        assert actual["grantable"] <= {"NO"}
        assert actual["direct"] == expected_privileges(user, "910_cloud_grants.sql")
        cur = connection.cursor()
        cur.execute("SELECT COUNT(*) FROM information_schema.applicable_roles")
        assert cur.fetchone()[0] == 0  # 켤 수 있는 역할도 없음
        cur.execute("SHOW GRANTS")
        # 출력에 비밀번호 해시가 있을 수 있어 원문을 비교식에 두지 않고 고정 문구로만 실패를 알린다
        if not any("REQUIRE SSL" in row[0] for row in cur.fetchall()):
            pytest.fail("계정에 REQUIRE SSL 이 없습니다(평문 접속 가능)")
    finally:
        connection.close()


PUBLIC_RE = re.compile(r"^GRANT (.+?) ON (\*|`[^`]+`|[^.\s]+)\.(\*|`[^`]+`) TO PUBLIC")


# MariaDB 권한 대상 이름 규칙(% 는 여러 글자, _ 는 한 글자, \_ 는 글자 그대로)을 정규식으로 바꾼다
def _pattern_matches(pattern: str, name: str) -> bool:
    out, i = "", 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            out += re.escape(pattern[i + 1])
            i += 2
            continue
        out += ".*" if ch == "%" else "." if ch == "_" else re.escape(ch)
        i += 1
    return re.fullmatch(out, name) is not None


# PUBLIC 권한 줄에서 문제(전역 실권한, 프로젝트 DB에 닿는 권한)를 찾는다.
# 모든 줄을 본 뒤, 위반이 있으면 위반을 돌려주고, 위반 없이 해석 못 한 줄만 있으면 None(미검증)
def public_problems(lines):
    problems, unknown = [], False
    for line in lines:
        match = PUBLIC_RE.match(line)
        if not match:
            unknown = True
            continue
        privileges, database = match.group(1).strip(), match.group(2).strip("`")
        if database == "*":
            if privileges != "USAGE":
                problems.append("전역 권한")
        elif any(_pattern_matches(database, name) for name in CLOUD_DATABASES):
            problems.append("프로젝트 DB 권한")
    if unknown and not problems:
        return None
    return problems


# PUBLIC(모든 계정에 자동 적용되는 역할)에 프로젝트 DB 권한이 없다
def test_클라우드_PUBLIC에_프로젝트_권한_없음():
    connection = _cloud_or_skip("cloud_research")
    try:
        cur = connection.cursor()
        try:
            cur.execute("SHOW GRANTS FOR PUBLIC")
        except pymysql.MySQLError as error:
            if error.args and error.args[0] in DENIED:
                pytest.skip("앱 계정으로 PUBLIC 권한을 볼 수 없음(관리자로 확인)")
            if error.args and error.args[0] == 1141:  # PUBLIC 에 준 권한이 하나도 없음
                return
            raise
        problems = public_problems([row[0] for row in cur.fetchall()])
        if problems is None:
            pytest.skip("PUBLIC 권한을 판정할 수 없음: 관리자 확인 전까지 미검증")
        assert problems == []
    finally:
        connection.close()


# 한 팀 계정으로 다른 팀 테이블을 읽으려 하면 권한 오류로 거절된다
@pytest.mark.parametrize("team", ["cloud_dev", "cloud_research"])
def test_클라우드_다른_팀_읽기_거절(team):
    other, table = OTHER_TEAM_TABLE[team]
    other_db = _cloud_settings_or_skip(other)["database"]
    if other_db not in CLOUD_DATABASES:
        pytest.fail("클라우드 DB 이름이 이 프로젝트의 이름이 아닙니다")
    connection = _cloud_or_skip(team)
    try:
        cur = connection.cursor()
        with pytest.raises(pymysql.MySQLError) as caught:
            cur.execute(f"SELECT 1 FROM `{other_db}`.`{table}` LIMIT 0")  # noqa: S608 (이름은 허용 목록·고정값)
        assert caught.value.args[0] in DENIED
    finally:
        connection.close()


# (DB 없이) 910 파일이 900 과 같은 권한을 '%' 계정·기본 DB 하나(B안)로 옮겼는지 본다
# 로컬 개발팀의 DB 단위 권한(역사연구실_개발.*)은 클라우드에서 개발 표 3개 각각의 표 단위 권한이 되어야 한다
def test_910이_900과_같은_권한_구조():
    from scripts.check_db import DEV_TABLES
    from scripts.setup_local_db import statements

    text = " ".join(statements("910_cloud_grants.sql"))
    assert "127.0.0.1" not in text and "FLUSH" not in text
    assert ".* TO" not in text  # 같은 DB에 다른 팀 표가 있으므로 DB 단위 권한은 없어야 한다
    cloud_db = "ai_historical_research_lab"
    for user in CLOUD_ACCOUNTS.values():
        local = expected_privileges(user)
        cloud = expected_privileges(user, "910_cloud_grants.sql")
        widened = {(cloud_db, t, p) for _, p in local[0] for t in DEV_TABLES}
        assert cloud[0] == set()
        assert cloud[1] == {(cloud_db, t, p) for _, t, p in local[1]} | widened
        assert cloud[2] == {(cloud_db, t, c, p) for _, t, c, p in local[2]}


# (DB 없이) PUBLIC 판정 규칙: 실권한 없는 USAGE 는 통과, 프로젝트 DB에 닿는 패턴은 잡는다
def test_PUBLIC_판정_규칙():
    assert public_problems(["GRANT USAGE ON *.* TO PUBLIC"]) == []
    assert public_problems(["GRANT ALL PRIVILEGES ON `test`.* TO PUBLIC"]) == []
    assert public_problems(["GRANT ALL PRIVILEGES ON `test\\_%`.* TO PUBLIC"]) == []
    assert public_problems(["GRANT SELECT ON *.* TO PUBLIC"]) == ["전역 권한"]
    assert public_problems(["GRANT SELECT ON `ai%`.* TO PUBLIC"]) == ["프로젝트 DB 권한"]
    assert public_problems(["GRANT SELECT ON `ai_historical_research_lab`.* TO PUBLIC"]) == ["프로젝트 DB 권한"]
    assert public_problems(["알 수 없는 줄"]) is None
    # 밑줄을 이스케이프한 정확한 이름도 프로젝트 DB로 잡는다
    assert public_problems(
        ["GRANT SELECT ON `ai\\_historical\\_research\\_lab`.* TO PUBLIC"]
    ) == ["프로젝트 DB 권한"]
    # 해석 못 하는 줄이 섞여 있어도 명시적 위반은 놓치지 않는다
    assert public_problems(["알 수 없는 줄", "GRANT SELECT ON *.* TO PUBLIC"]) == ["전역 권한"]
