"""scripts/check_db 의 DB 없는 동작 시험(가짜 값만, 실제 접속 없음)."""

import sys

import pytest

from scripts import check_db


# 클라우드 기록 저장은 승인 전이라 접속하기 전에 분명히 거절한다
@pytest.mark.parametrize("team", ["cloud_dev", "cloud_research"])
def test_클라우드_기록은_거절(monkeypatch, capsys, team):
    called = []
    monkeypatch.setattr(check_db, "check_team", lambda *a: called.append(a) or True)
    monkeypatch.setattr(sys, "argv", ["check_db", "--team", team, "--record"])
    assert check_db.main() == 1
    assert not called
    assert "거절" in capsys.readouterr().out


# 팀을 생략하면 예전처럼 로컬 두 팀만 확인한다(클라우드는 직접 지정할 때만)
def test_기본_실행은_로컬_두_팀(monkeypatch):
    called = []
    monkeypatch.setattr(check_db, "check_team", lambda t, r: called.append(t) or True)
    monkeypatch.setattr(sys, "argv", ["check_db"])
    assert check_db.main() == 0
    assert called == ["dev", "research"]


# 클라우드 팀도 같은 테이블 이름 기준으로 확인한다
def test_클라우드_기대_테이블(monkeypatch):
    assert check_db.EXPECTED_TABLES["cloud_dev"] == check_db.EXPECTED_TABLES["dev"]
    assert len(check_db.EXPECTED_TABLES["cloud_research"]) == 9


# dev 설정이 원격(Layerbase)을 가리키면 --record 는 접속 전에 거절한다(배포 서버 설정 방식 대비)
@pytest.mark.parametrize("argv", [["--team", "dev", "--record"], ["--record"]])
def test_원격_dev_기록은_거절(tmp_path, monkeypatch, capsys, argv):
    from backend import db

    remote = {
        "HOST": "db.example.invalid",
        "PORT": "10313",
        "NAME": "가짜",
        "USER": "fake",
        "PASSWORD": "fake-long-password-1234",
        "TLS_MODE": "required",
    }
    monkeypatch.setattr(db, "ROOT", tmp_path)  # 실제 .env 를 읽지 않는다
    monkeypatch.delenv("DEV_DB_SSL_CA", raising=False)
    for key, val in remote.items():
        monkeypatch.setenv(f"DEV_DB_{key}", val)
    called = []
    monkeypatch.setattr(check_db, "connect_settings", lambda s: called.append(s))
    monkeypatch.setattr(sys, "argv", ["check_db", *argv])
    assert check_db.main() == 1
    assert not called
    assert "거절" in capsys.readouterr().out
