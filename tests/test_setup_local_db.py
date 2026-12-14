"""setup_local_db 의 계정 판정 규칙 시험(12/12 삼자 합의). DB 없이 실행된다."""

# [이유] 판정 규칙이 틀리면 공용 PC에서 위험한 계정을 놓치거나, 반대로 정상 계정 때문에 구축이 막힌다
import pytest

from scripts import setup_local_db as setup
from scripts.setup_local_db import classify_accounts, confirm_self_host

HOST = "DESKTOP-3KI3ECH"


# 실제 이 PC에서 본 계정 구성: 역할은 제외, 루프백은 로컬, 자기 이름은 따로, 원격 없음
def test_이_PC의_계정_구성():
    groups = classify_accounts(
        [
            ("PUBLIC", "", "Y"),
            ("root", "localhost", "N"),
            ("root", "127.0.0.1", "N"),
            ("root", "::1", "N"),
            ("root", "desktop-3ki3ech", "N"),
        ],
        HOST,
    )
    assert groups["role"] == ["PUBLIC@"]
    assert groups["self"] == ["root@desktop-3ki3ech"]  # 대소문자만 다르면 같은 이름
    assert groups["remote"] == []
    assert len(groups["local"]) == 3


# %, 빈 호스트의 일반 계정, 다른 IP·이름, 줄인 이름·FQDN은 원격으로 보고 중단 대상이다
def test_원격으로_보는_계정():
    groups = classify_accounts(
        [
            ("root", "%", "N"),
            ("", "", "N"),
            ("app", "192.168.0.%", "N"),
            ("app", "192.168.0.10", "N"),
            ("root", "desktop-3ki3ech.local", "N"),
            ("root", "desktop", "N"),
        ],
        HOST,
    )
    assert len(groups["remote"]) == 6
    assert groups["self"] == []


# 서버 이름을 알 수 없으면 자기 호스트명으로 인정하지 않는다
def test_서버_이름이_비면_원격():
    groups = classify_accounts([("root", "desktop-3ki3ech", "N")], "")
    assert groups["remote"] == ["root@desktop-3ki3ech"]


# 사용자가 정확히 '진행'을 입력했을 때만 계속한다
def test_자기_호스트명_확인_입력(monkeypatch, capsys):
    names = ["root@desktop-3ki3ech"]
    monkeypatch.setattr("builtins.input", lambda _prompt: "진행")
    assert confirm_self_host(names, {names[0]: "전역 권한 1개 (SUPER 포함)"}) is True
    assert "SUPER 포함" in capsys.readouterr().out
    for answer in ("", "y", "예", " 진행하지 않음"):
        monkeypatch.setattr("builtins.input", lambda _prompt, a=answer: a)
        assert confirm_self_host(names, {}) is False


# ---- 가짜 커서로 conflicts·schema_plan 의 분기를 DB 없이 시험한다(12/12 교차 검증 보완) ----
LOCAL_ROWS = [("PUBLIC", "", "Y"), ("root", "localhost", "N")]
SELF_ROWS = [*LOCAL_ROWS, ("root", "desktop-3ki3ech", "N")]


# 질문(SQL)의 앞부분으로 돌려줄 결과를 고르는 가짜 커서. 쓰기 문장이 오면 실패시킨다
class FakeCursor:
    def __init__(self, answers: dict[str, list]):
        self.answers = answers
        self.rows: list = []

    def execute(self, sql, params=None):
        assert sql.lstrip().upper().startswith("SELECT"), f"쓰기 문장 실행: {sql}"
        key = next(k for k in self.answers if k in sql)
        self.rows = self.answers[key]

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


def answers(users, skip=0, schemata=(), roles=()):
    return {
        "mysql.user": users,
        "@@hostname": [(HOST, skip)],
        "user_privileges": [("'root'@'desktop-3ki3ech'", "SUPER")],
        "roles_mapping": list(roles),
        "schemata": list(schemata),
    }


@pytest.fixture
def no_resume(monkeypatch):
    monkeypatch.setattr(setup.sys, "argv", ["setup_local_db"])


# 역조회가 꺼졌다고 확인되면(1, ON) 묻지 않고, 켜져 있거나(0, OFF) 알 수 없으면(None) 묻는다
@pytest.mark.parametrize(
    ("skip", "asked"),
    [(1, False), ("ON", False), (0, True), ("OFF", True), (None, True)],
)
def test_역조회_설정별_확인(monkeypatch, no_resume, skip, asked):
    calls = []
    monkeypatch.setattr("builtins.input", lambda _p: calls.append(1) or "진행")
    assert setup.conflicts(FakeCursor(answers(SELF_ROWS, skip))) is False
    assert bool(calls) is asked


# 확인을 거절하거나 입력을 받을 수 없으면(EOF) 중단한다
def test_확인_거절과_EOF(monkeypatch, no_resume):
    monkeypatch.setattr("builtins.input", lambda _p: "아니오")
    assert setup.conflicts(FakeCursor(answers(SELF_ROWS))) is True

    def eof(_p):
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert setup.conflicts(FakeCursor(answers(SELF_ROWS))) is True


# 원격 계정이 있으면 자기 호스트명 확인을 묻기 전에 중단한다(--resume 이어도 같다)
@pytest.mark.parametrize("argv", [["x"], ["x", "--resume"]])
def test_원격_계정은_먼저_중단(monkeypatch, argv):
    monkeypatch.setattr(setup.sys, "argv", argv)
    monkeypatch.setattr("builtins.input", lambda _p: pytest.fail("묻지 않아야 한다"))
    assert (
        setup.conflicts(FakeCursor(answers([*SELF_ROWS, ("root", "%", "N")]))) is True
    )


# 일반 실행: 프로젝트 계정·DB가 있으면 중단, 같은 이름의 역할은 계정으로 세지 않는다
def test_일반_실행_프로젝트_충돌(no_resume):
    users = [*LOCAL_ROWS, ("ahrl_dev_user", "", "Y")]
    assert setup.conflicts(FakeCursor(answers(users, 1))) is False
    users = [*LOCAL_ROWS, ("ahrl_dev_user", "127.0.0.1", "N")]
    assert setup.conflicts(FakeCursor(answers(users, 1))) is True
    assert (
        setup.conflicts(FakeCursor(answers(LOCAL_ROWS, 1, [("역사연구실_연구",)])))
        is True
    )


# 재개: 127.0.0.1 계정만 허용하고, 다른 로컬 호스트 계정이나 역할을 받은 계정은 중단한다
def test_재개_계정_상태(monkeypatch):
    monkeypatch.setattr(setup.sys, "argv", ["x", "--resume"])
    ok = [*LOCAL_ROWS, ("ahrl_dev_user", "127.0.0.1", "N")]
    assert setup.conflicts(FakeCursor(answers(ok, 1))) is False
    odd = [*LOCAL_ROWS, ("ahrl_dev_user", "localhost", "N")]
    assert setup.conflicts(FakeCursor(answers(odd, 1))) is True
    roles = [("ahrl_dev_user", "127.0.0.1", "some_role")]
    assert setup.conflicts(FakeCursor(answers(ok, 1, roles=roles))) is True


# 스키마는 두 DB 모두 비어 있을 때만 만든다. 어느 한쪽에라도 테이블·뷰가 있으면 중단한다(재개 포함)
class CountCursor(FakeCursor):
    def __init__(self, counts: dict[str, int]):
        super().__init__({"information_schema.tables": []})
        self.counts = counts

    def execute(self, sql, params=None):
        super().execute(sql, params)
        self.rows = [(self.counts.get(params[0], 0),)]


def test_스키마_판정():
    assert setup.schema_plan(CountCursor({})) == {"역사연구실_개발", "역사연구실_연구"}
    assert setup.schema_plan(CountCursor({"역사연구실_연구": 3})) is None
    assert (
        setup.schema_plan(CountCursor({"역사연구실_개발": 3, "역사연구실_연구": 9}))
        is None
    )
