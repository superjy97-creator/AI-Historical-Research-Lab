"""backend/db.py 설정 읽기 시험(DB 없이 실행). 가짜 값만 쓰고 실제 비밀값·API 호출은 없다."""

# [이유] DB 접속 설정을 읽을 때 .env 의 다른 항목(API 키)이 프로세스 환경에 올라가면,
# 서버가 SDK 자동 인식을 막으려고 지운 키가 되살아난다(설계 v1.2 §7.1). 우선순위는 예전과 같아야 한다
import os

import pytest

from backend import db

FAKE_ENV = """\
RESEARCH_DB_HOST=127.0.0.1
RESEARCH_DB_PORT=3307
RESEARCH_DB_NAME=가짜_연구
RESEARCH_DB_USER=fake_user
RESEARCH_DB_PASSWORD=1234
RESEARCH_DB_TLS_MODE=disabled
ANTHROPIC_API_KEY=fake-anthropic
OPENAI_API_KEY=fake-openai
GEMINI_API_KEY=fake-gemini
"""
KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")
DB_NAMES = [
    f"RESEARCH_DB_{k}"
    for k in ("HOST", "PORT", "NAME", "USER", "PASSWORD", "TLS_MODE", "SSL_CA")
]


# 임시 폴더의 가짜 .env 를 읽게 하고, 시험 동안 관련 환경 변수를 비운다(시험 뒤 원래대로 돌아간다)
@pytest.fixture
def fake_root(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(FAKE_ENV, encoding="utf-8")
    monkeypatch.setattr(db, "ROOT", tmp_path)
    for name in (*KEYS, *DB_NAMES, "PYTHON_DOTENV_DISABLED"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


# 설정을 여러 번 읽어도 .env 의 API 키가 프로세스 환경에 생기지 않는다(지운 키가 되살아나지 않는다)
def test_env_파일_키가_환경에_올라가지_않음(fake_root):
    for _ in range(2):
        settings = db.load_settings("research")
    assert settings["database"] == "가짜_연구"
    assert settings["password"] == "1234"  # noqa: S105 (시험용 가짜 값)
    for name in (*KEYS, *DB_NAMES):
        assert name not in os.environ


# 서버(프로세스) 환경 변수가 .env 보다 우선한다(Render·Streamlit 배포 방식 유지)
def test_프로세스_환경이_우선(fake_root, monkeypatch):
    monkeypatch.setenv("RESEARCH_DB_NAME", "서버_설정_DB")
    monkeypatch.setenv("RESEARCH_DB_PASSWORD", "5678")
    settings = db.load_settings("research")
    assert settings["database"] == "서버_설정_DB"
    assert settings["password"] == "5678"  # noqa: S105 (시험용 가짜 값)
    assert settings["user"] == "fake_user"  # 환경에 없는 항목은 .env 값


# 환경에 빈 값으로 있으면 .env 로 채우지 않는다(예전 load_dotenv 의 override=False 와 같은 의미)
def test_빈_환경값은_그대로(fake_root, monkeypatch):
    monkeypatch.setenv("RESEARCH_DB_PASSWORD", "")
    with pytest.raises(db.DbConfigError, match="RESEARCH_DB_PASSWORD"):
        db.load_settings("research")


# .env 파일이 없어도 환경 변수만으로 설정된다(클라우드 배포)
def test_env_파일_없이_환경만(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "ROOT", tmp_path)
    values = {
        "HOST": "127.0.0.1",
        "PORT": "3307",
        "NAME": "n",
        "USER": "u",
        "PASSWORD": "1234",
        "TLS_MODE": "disabled",
    }
    for key, val in values.items():
        monkeypatch.setenv(f"RESEARCH_DB_{key}", val)
    assert db.load_settings("research")["database"] == "n"


# ${이름} 보간은 예전처럼 프로세스 환경을 먼저 본다(load_dotenv(override=False)와 같은 결과)
def test_보간_우선순위가_예전과_같음(fake_root, monkeypatch):
    (fake_root / ".env").write_text(
        FAKE_ENV + "BASE=파일값\nRESEARCH_DB_NAME=${BASE}_연구\n", encoding="utf-8"
    )
    monkeypatch.setenv("BASE", "환경값")
    assert db.load_settings("research")["database"] == "환경값_연구"
    monkeypatch.delenv("BASE")
    assert db.load_settings("research")["database"] == "파일값_연구"
    assert "BASE" not in os.environ


# 큰따옴표로 감싼 비밀번호의 앞뒤 공백과 #은 그대로 유지한다
def test_비밀번호_공백_보존(fake_root):
    (fake_root / ".env").write_text(
        FAKE_ENV.replace(
            "RESEARCH_DB_PASSWORD=1234", 'RESEARCH_DB_PASSWORD=" ab #12 "'
        ),
        encoding="utf-8",
    )
    assert db.load_settings("research")["password"] == " ab #12 "  # noqa: S105 (시험용 가짜 값)


# PYTHON_DOTENV_DISABLED 를 켜면 .env 를 읽지 않는다(예전 load_dotenv 동작 유지: 빠진 항목은 설정 오류)
@pytest.mark.parametrize("flag", ["1", "true", "YES"])
def test_dotenv_비활성화_스위치(fake_root, monkeypatch, flag):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", flag)
    with pytest.raises(db.DbConfigError, match="RESEARCH_DB_HOST"):
        db.load_settings("research")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "0")
    assert db.load_settings("research")["database"] == "가짜_연구"


# 클라우드 묶음(CLOUD_*)은 로컬 묶음과 이름이 달라 서로 값을 빌려 오지 않는다
CLOUD_ENV = """\
CLOUD_RESEARCH_DB_HOST=db.example.invalid
CLOUD_RESEARCH_DB_PORT=10313
CLOUD_RESEARCH_DB_NAME=가짜_클라우드
CLOUD_RESEARCH_DB_USER=fake_cloud
CLOUD_RESEARCH_DB_PASSWORD=fake-long-password-1234
"""
CLOUD_NAMES = [
    f"CLOUD_RESEARCH_DB_{k}"
    for k in ("HOST", "PORT", "NAME", "USER", "PASSWORD", "TLS_MODE", "SSL_CA")
]


@pytest.fixture
def cloud_root(fake_root, monkeypatch):
    (fake_root / ".env").write_text(FAKE_ENV + CLOUD_ENV, encoding="utf-8")
    for name in CLOUD_NAMES:
        monkeypatch.delenv(name, raising=False)
    return fake_root


# 클라우드와 로컬 설정이 한 .env 에 같이 있어도 각자 자기 값만 읽는다(로컬 기능 유지)
def test_클라우드_로컬_묶음_분리(cloud_root):
    cloud = db.load_settings("cloud_research")
    local = db.load_settings("research")
    assert (cloud["database"], cloud["tls_mode"]) == ("가짜_클라우드", "required")
    assert (local["database"], local["tls_mode"]) == ("가짜_연구", "disabled")
    assert "cloud_research" not in db.TEAMS  # 서비스 상태 점검 대상에는 들어가지 않는다


# 클라우드 묶음은 TLS 를 끌 수 없다(루프백 주소라도)
def test_클라우드는_TLS_필수(cloud_root, monkeypatch):
    monkeypatch.setenv("CLOUD_RESEARCH_DB_TLS_MODE", "disabled")
    monkeypatch.setenv("CLOUD_RESEARCH_DB_HOST", "127.0.0.1")
    with pytest.raises(db.DbConfigError, match="required"):
        db.load_settings("cloud_research")


# 클라우드 항목이 비어 있으면 유효한 로컬 값(DEV_DB_*)이 있어도 그것으로 채우지 않고 설정 오류를 낸다
def test_클라우드_빈칸은_로컬로_채우지_않음(fake_root, monkeypatch):
    local_dev = FAKE_ENV.replace("RESEARCH_DB_", "DEV_DB_")
    (fake_root / ".env").write_text(FAKE_ENV + local_dev, encoding="utf-8")
    for key in ("HOST", "PORT", "NAME", "USER", "PASSWORD", "TLS_MODE", "SSL_CA"):
        monkeypatch.delenv(f"DEV_DB_{key}", raising=False)
        monkeypatch.delenv(f"CLOUD_DEV_DB_{key}", raising=False)
    assert db.load_settings("dev")["database"] == "가짜_연구"  # 로컬 dev 는 유효하다
    with pytest.raises(db.DbConfigError, match="CLOUD_DEV_DB_HOST"):
        db.load_settings("cloud_dev")
