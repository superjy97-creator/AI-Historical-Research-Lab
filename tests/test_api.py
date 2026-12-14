"""DB에 접속하지 않고 최소 FastAPI 상태 점검 창구를 확인한다."""

from fastapi.testclient import TestClient

from backend import auth, main
from backend.db import DbConfigError

app = main.app


client = TestClient(app)


def test_health() -> None:
    """서버 자체는 DB가 없어도 살아 있음을 확인한다."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_db_without_configuration(monkeypatch) -> None:
    """DB 설정 없이도 점검 창구가 비밀정보를 노출하지 않고 응답하는지 확인한다."""
    # 실제 DB가 있더라도 이 시험은 접속하지 않고 설정 누락 상황만 재현한다.
    monkeypatch.setattr(main, "connect", lambda _team: (_ for _ in ()).throw(DbConfigError("설정 없음")))
    app.dependency_overrides[auth.current_user] = lambda: {"id": 1}
    try:
        response = client.get("/health/db")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert set(response.json()) == {"dev", "research"}
    assert set(response.json().values()) <= {"ok", "error"}


def test_docs_is_disabled() -> None:
    """최소 공개 배포에서는 자동 API 문서를 외부에 열지 않는다."""
    response = client.get("/docs")
    assert response.status_code == 404


def test_protected_paths_require_login() -> None:
    """토큰 없이는 DB 상태·연구 자료에 접근할 수 없다."""
    for path in ("/health/db", "/chats", "/knowledge", "/runs/x", "/dev/summary"):
        assert client.get(path).status_code == 401, path


def test_validation_error_does_not_echo_input() -> None:
    """입력 검증에 실패해도 보낸 값(접속 코드·복구 코드)을 되돌려 주지 않는다."""
    secret = "SECRET-" + "x" * 300
    response = client.post("/auth/recover", json={"recovery_code": secret, "access_code": secret})
    assert response.status_code == 422
    assert "SECRET-" not in response.text


def test_dev_summary_is_local_only(monkeypatch) -> None:
    """설정을 켜도 외부 접속에는 개발팀 기록을 보이지 않는다."""
    monkeypatch.setenv("AHRL_DEV_VIEW", "true")
    app.dependency_overrides[auth.current_user] = lambda: {"id": 1}
    try:
        outside = TestClient(app, client=("203.0.113.9", 5000))
        assert outside.get("/dev/summary").status_code == 404
    finally:
        app.dependency_overrides.clear()
