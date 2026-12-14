"""scripts/setup_cloud_schema.py(B안 클라우드 스키마 적용) 오프라인 시험. 실제 DB 접속·비밀값은 쓰지 않는다."""

import getpass
import warnings

import pymysql
import pytest

from backend import db
from scripts import setup_cloud_schema as cloud

FAKE_ADMIN = "fake_admin_name"
FAKE_SECRET = "fake-admin-secret-value"  # noqa: S105 (시험용 가짜 값)
FAKE_HOST = "fake-host.invalid"
TWELVE = [(name, "BASE TABLE") for name in sorted(cloud.ALL_TABLES)]
PREFIXES = ("CLOUD_DEV_DB", "CLOUD_RESEARCH_DB", "DEV_DB", "RESEARCH_DB")
KEYS = ("HOST", "PORT", "NAME", "USER", "PASSWORD", "TLS_MODE", "SSL_CA")


def target_env(research_port="4000", name=cloud.CLOUD_DATABASE):
    # 앱 계정 USER·PASSWORD 없이 접속 대상만 적은 상태(스키마 적용 시점의 실제 순서)
    return (
        f"CLOUD_DEV_DB_HOST={FAKE_HOST}\nCLOUD_DEV_DB_PORT=4000\nCLOUD_DEV_DB_NAME={name}\n"
        f"CLOUD_RESEARCH_DB_HOST={FAKE_HOST}\nCLOUD_RESEARCH_DB_PORT={research_port}\nCLOUD_RESEARCH_DB_NAME={name}\n"
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    for prefix in PREFIXES:
        for key in KEYS:
            monkeypatch.delenv(f"{prefix}_{key}", raising=False)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    monkeypatch.setattr(db, "ROOT", tmp_path)

    def write(text):
        (tmp_path / ".env").write_text(text, encoding="utf-8")

    return write


class FakeCursor:
    def __init__(self, listings, fail_at=None):
        self.listings, self.fail_at = list(listings), fail_at
        self.ddl, self.last = [], None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, *_):
        self.last = sql
        if sql.startswith("CREATE"):
            if self.fail_at is not None and len(self.ddl) == self.fail_at:
                raise pymysql.err.OperationalError(1050, f"Table exists for {FAKE_ADMIN}@{FAKE_HOST}")
            self.ddl.append(sql)

    def fetchone(self):
        return (cloud.CLOUD_DATABASE,)

    def fetchall(self):
        # 정해 둔 목록 조회 결과를 차례로 돌려주고, 그 뒤에는 DDL 실행 여부에 맞춰 답한다
        if self.listings:
            return self.listings.pop(0)
        return TWELVE if self.ddl else []


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return self._cursor


def run_main(monkeypatch, capsys, cursor=None, answers=("적용",), connect_error=None, direct=(FAKE_HOST, "4000")):
    inputs = iter([*direct, FAKE_ADMIN, *answers])

    def fake_input(*_):
        value = next(inputs)
        if isinstance(value, type) and issubclass(value, BaseException):
            raise value
        return value

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(cloud.getpass, "getpass", lambda *_: FAKE_SECRET)
    seen = {}

    def fake_connect(settings):
        seen.update(settings)
        if connect_error:
            raise connect_error
        return FakeConnection(cursor)

    monkeypatch.setattr(cloud, "connect_settings", fake_connect)
    code = cloud.main()
    out = capsys.readouterr().out
    for secret in (FAKE_ADMIN, FAKE_SECRET, FAKE_HOST):
        assert secret not in out
    return code, out, seen


# 판정 규칙: 빈 DB만 적용, 정확한 12표는 생략, 부분·뷰·예상 밖 객체는 쓰기 전 중단
def test_판정_빈_DB만_적용_정확한_12표는_생략():
    assert cloud.plan([]) == "apply"
    assert cloud.plan(TWELVE) == "skip"


@pytest.mark.parametrize(
    "rows",
    [
        [("개발_대화", "BASE TABLE"), ("개발_메시지", "BASE TABLE"), ("개발_기록", "BASE TABLE")],  # 개발만(부분)
        TWELVE[:-1],  # 하나 빠짐
        [*TWELVE, ("다른_표", "BASE TABLE")],  # 예상 밖 표
        [*TWELVE[:-1], (TWELVE[-1][0], "VIEW")],  # 같은 이름의 뷰
        [("vec_test", "BASE TABLE")],  # 남은 실습 표
    ],
)
def test_판정_부분_적용과_예상_밖_객체는_중단(rows):
    with pytest.raises(cloud.SetupStop):
        cloud.plan(rows)


def test_SQL_파일은_고정_순서로_12개_CREATE_TABLE():
    names = [s.split("`")[1] for filename, _ in cloud.SCHEMAS for s in cloud.statements(filename)]
    assert all(s.startswith("CREATE TABLE") for f, _ in cloud.SCHEMAS for s in cloud.statements(f))
    assert names[:3] == ["개발_대화", "개발_메시지", "개발_기록"]
    assert sorted(names) == sorted(cloud.ALL_TABLES)


# 접속 대상: 앱 계정 없이도 읽히고, 두 묶음이 다르거나 기본 DB가 아니면 거절. DEV_DB_* 로 대신하지 않는다
def test_대상은_앱_계정_없이_CLOUD_묶음에서만_읽는다(env):
    env(target_env())
    target = cloud.cloud_target()
    assert target["database"] == cloud.CLOUD_DATABASE and target["tls_mode"] == "required"
    assert "user" not in target and "password" not in target


@pytest.mark.parametrize("text", [target_env(research_port="4001"), target_env(name="다른_DB")])
def test_대상_불일치나_기본_DB가_아니면_거절(env, text):
    env(text)
    with pytest.raises(db.DbConfigError):
        cloud.cloud_target()


def test_일반_DEV_DB_설정으로_대신하지_않는다(env):
    env("DEV_DB_HOST=127.0.0.1\nDEV_DB_PORT=3307\nDEV_DB_NAME=가짜\nDEV_DB_USER=u\nDEV_DB_PASSWORD=1234\n")
    with pytest.raises(db.DbConfigError):
        cloud.cloud_target()


def test_앱_설정의_기존_검사는_그대로(env):
    env(target_env())
    with pytest.raises(db.DbConfigError, match="CLOUD_DEV_DB_USER"):
        db.load_settings("cloud_dev")


# 관리자 입력: 숨김 입력 불가(화면에 보이는 입력으로 바뀌려 함)·취소·빈 값은 접속 전에 중단
def test_숨김_입력_불가면_중단(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *_: FAKE_ADMIN)

    def echoing(*_):
        warnings.warn("Can not control echo", getpass.GetPassWarning, stacklevel=2)
        return FAKE_SECRET

    monkeypatch.setattr(cloud.getpass, "getpass", echoing)
    with pytest.raises(cloud.SetupStop, match="숨겨서"):
        cloud.ask_admin()


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
def test_입력_취소는_접속_없이_중단(env, monkeypatch, capsys, error):
    env(target_env())

    def cancel(*_):
        raise error

    monkeypatch.setattr("builtins.input", cancel)
    monkeypatch.setattr(cloud, "connect_settings", lambda *_: pytest.fail("접속하면 안 됨"))
    assert cloud.main() == 1
    assert "중단" in capsys.readouterr().out


def test_빈_비밀번호는_중단(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *_: FAKE_ADMIN)
    monkeypatch.setattr(cloud.getpass, "getpass", lambda *_: "")
    with pytest.raises(cloud.SetupStop):
        cloud.ask_admin()


# 실행 흐름: 비밀값·주소를 출력하지 않고, 확인 문구 뒤에만 100 -> 110 순서로 적용한다
def test_빈_DB에_적용하고_12표_재대조(env, monkeypatch, capsys):
    env(target_env())
    cursor = FakeCursor([[], []])
    code, out, seen = run_main(monkeypatch, capsys, cursor)
    assert code == 0 and "적용 완료" in out
    assert len(cursor.ddl) == 12 and "개발_대화" in cursor.ddl[0]
    assert seen["user"] == FAKE_ADMIN and seen["tls_mode"] == "required"


def test_확인_문구가_다르면_DDL_없음(env, monkeypatch, capsys):
    env(target_env())
    cursor = FakeCursor([[], []])
    code, _, _ = run_main(monkeypatch, capsys, cursor, answers=("yes",))
    assert code == 1 and cursor.ddl == []


def test_정확한_12표는_적용_생략(env, monkeypatch, capsys):
    env(target_env())
    cursor = FakeCursor([TWELVE])
    code, out, _ = run_main(monkeypatch, capsys, cursor, answers=())
    assert code == 0 and "생략" in out and cursor.ddl == []


def test_적용_중_오류는_재시도_없이_중단(env, monkeypatch, capsys):
    env(target_env())
    cursor = FakeCursor([[], []], fail_at=4)
    code, out, _ = run_main(monkeypatch, capsys, cursor)
    assert code == 1 and "다시 실행하지 말고" in out
    assert len(cursor.ddl) == 4  # 실패한 문장 뒤로 더 실행하지 않는다


def test_접속_오류에도_계정_주소_비밀번호_미출력(env, monkeypatch, capsys):
    env(target_env())
    error = pymysql.err.OperationalError(1045, f"Access denied for '{FAKE_ADMIN}'@'{FAKE_HOST}' {FAKE_SECRET}")
    code, out, _ = run_main(monkeypatch, capsys, connect_error=error)
    assert code == 1 and "1045" in out


def test_설정_오류_경로도_비밀값_미출력(env, monkeypatch, capsys):
    env(target_env(research_port="4001"))
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("설정 오류면 입력을 받지 않음"))
    assert cloud.main() == 1
    out = capsys.readouterr().out
    assert "설정 오류" in out and FAKE_HOST not in out


# Codex 검증(12/13) 반영: 대시보드 Direct 값 대조, 확인 대기 중 상태 변화, 확인 입력 취소
@pytest.mark.parametrize("direct", [("other-host.invalid", "4000"), (FAKE_HOST, "4001"), (EOFError,)])
def test_대시보드_값이_다르거나_취소면_자격증명_요청_없이_중단(env, monkeypatch, capsys, direct):
    env(target_env())
    monkeypatch.setattr(cloud.getpass, "getpass", lambda *_: pytest.fail("자격증명을 요청하면 안 됨"))
    code, out, seen = run_main(monkeypatch, capsys, FakeCursor([[]]), answers=(), direct=direct)
    assert code == 1 and seen == {} and "other-host" not in out


def test_대시보드_호스트는_대소문자_무관(env, monkeypatch, capsys):
    env(target_env())
    cursor = FakeCursor([TWELVE])
    code, _, _ = run_main(monkeypatch, capsys, cursor, answers=(), direct=(FAKE_HOST.upper(), " 4000 "))
    assert code == 0


def test_확인_대기_중_객체가_생기면_DDL_없음(env, monkeypatch, capsys):
    env(target_env())
    cursor = FakeCursor([[], [("개발_대화", "BASE TABLE")]])
    code, out, _ = run_main(monkeypatch, capsys, cursor)
    assert code == 1 and cursor.ddl == [] and "확인하는 동안" in out


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
def test_적용_확인_입력_취소는_DDL_없이_중단(env, monkeypatch, capsys, error):
    env(target_env())
    cursor = FakeCursor([[], []])
    code, _, _ = run_main(monkeypatch, capsys, cursor, answers=(error,))
    assert code == 1 and cursor.ddl == []
