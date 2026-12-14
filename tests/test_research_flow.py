"""연구 흐름 전체(발급 -> 승인 3회 -> 보고서)를 로컬 연구 DB 의 실제 권한·제약으로 확인한다.

모의 LLM·가짜 검색 결과를 쓰고, 연결 하나를 끝에 되돌려(rollback) 시험 행을 남기지 않는다.
"""

import uuid
from contextlib import contextmanager

import pymysql
import pytest
from fastapi.testclient import TestClient

from backend import auth, db, main, research

ITEM = {
    "provider": "openalex", "external_id": f"test-{uuid.uuid4()}", "url": "https://example.org/w1",
    "title": "가상 논문", "authors": "가상 저자", "year": 2000, "language": "ko", "source_type": "article",
}


HIT = {
    "id": f"test-{uuid.uuid4()}", "collection": "sillok", "file": "wpa", "label": "인조실록", "title": "가상 기사",
    "date": "1636-12-01 (음력)", "text": "斥和之議起", "length": 5, "url": "https://example.org/d",
    "terms": "시험용",
}


@pytest.fixture()
def client(monkeypatch):
    try:
        settings = db.load_settings("research")
        if not db._is_loopback(settings["host"]):
            pytest.skip("루프백 연구 DB 가 아님")
        connection = db.connect_settings(settings)
    except (db.DbConfigError, pymysql.MySQLError, OSError):
        pytest.skip("로컬 연구 DB 없음")

    @contextmanager
    def shared(team="research"):
        with connection.cursor() as cursor:
            yield cursor  # 확정하지 않는다(시험 끝에 rollback)

    monkeypatch.setattr(research, "transaction", shared)
    monkeypatch.setattr(auth, "transaction", shared)
    monkeypatch.setattr(research, "_submit", lambda *args: research.execute_stage(*args))
    monkeypatch.setattr(
        research.sources, "search",
        lambda query, limit=5: ([ITEM], [{"provider": "openalex", "ok": True, "count": 1, "error": None}]),
    )
    monkeypatch.setattr(research.web_text, "fetch", lambda query, official="", limit=2: ([], []))
    monkeypatch.setattr(research.corpus, "search", lambda terms, reigns=None, limit=5, years=None: {
        "hits": [HIT], "searched": ["인조실록"], "matched": 1,
    })
    monkeypatch.setattr(research.corpus, "get_article", lambda *args, **kwargs: None)
    monkeypatch.setenv("AUTH_TOKEN_PEPPER", "t" * 64)
    monkeypatch.setenv("AHRL_MOCK_LLM", "true")
    monkeypatch.setenv("RESEARCH_ACCESS_CODE", "")
    monkeypatch.setenv("AHRL_DB_TARGET", "")
    auth._attempts.clear()
    try:
        yield TestClient(main.app)
    finally:
        connection.rollback()
        connection.close()


def _login(client) -> dict:
    issued = client.post("/auth/issue", json={"display_name": "시험"}).json()
    return {"Authorization": f"Bearer {issued['token']}"}


def test_승인_세_번으로_보고서까지_그리고_남의_것은_404(client):
    mine, other = _login(client), _login(client)
    chat = client.post("/chats", json={"title": "예송논쟁"}, headers=mine).json()
    body = {"question": "예송논쟁과 병자호란의 쟁점은?", "request_key": "request-0001"}
    run = client.post(f"/chats/{chat['id']}/runs", json=body, headers=mine).json()
    assert run["status"] == "waiting_hitl" and run["stage"] == "planning" and run["mock"], run
    again = client.post(f"/chats/{chat['id']}/runs", json=body, headers=mine).json()
    assert again["id"] == run["id"]

    assert client.get(f"/runs/{run['id']}", headers=other).status_code == 404
    assert client.get(f"/chats/{chat['id']}/runs", headers=other).status_code == 404

    def decide(current, decision="approved"):
        payload = {"request_id": current["pending"]["request_id"], "version": current["version"],
                   "decision": decision, "comment": "확인"}
        response = client.post(f"/runs/{current['id']}/decision", json=payload, headers=mine)
        assert response.status_code == 200, response.text
        return response.json(), payload

    def refused(current):
        payload = {"request_id": current["pending"]["request_id"], "version": current["version"],
                   "decision": "needs_revision", "comment": ""}
        return client.post(f"/runs/{current['id']}/decision", json=payload, headers=mine).status_code

    assert refused(run) == 409 and not run["can_revise"]  # 계획 단계에서는 재실행을 받지 않는다
    for expected in ("research1", "research2"):
        run, stale = decide(run)
        assert (run["stage"], run["status"]) == (expected, "waiting_hitl"), run["error_code"]
        assert client.post(f"/runs/{run['id']}/decision", json=stale, headers=mine).status_code == 409
    assert run["usage"]["calls"] == 10 and run["can_revise"]
    run, _ = decide(run, "needs_revision")  # 재반론 3회
    assert run["usage"]["calls"] == 13 and not run["can_revise"], run["error_code"]
    assert refused(run) == 409
    run, _ = decide(run)
    assert run["status"] == "succeeded", run["error_code"]
    assert run["usage"]["calls"] == 15
    assert run["report"]["body"] and {s["mark"][0] for s in run["sources"]} == {"P", "S"}
    assert next(s for s in run["sources"] if s["mark"] == "P1")["access_level"] == "fulltext"
    assert all(c["result"] == "unverified" for c in run["report"]["citations"])

    knowledge = client.get("/knowledge", headers=mine).json()
    finding = next(k for k in knowledge if k["kind"] == "finding")
    assert finding["verify"] == "unverified"
    assert client.get("/knowledge", headers=other).json() == []
    verdict = {"verdict": "rejected", "memo": "시험"}
    assert client.post(f"/knowledge/{finding['id']}/verify", json=verdict, headers=other).status_code == 404
    assert client.post(f"/knowledge/{finding['id']}/verify", json=verdict, headers=mine).json()["verify"] == "rejected"
    # DB 제약(검사_지식_검증근거): 근거 기록이 연결돼 있어야 '검증 완료'가 저장된다
    verdict = {"verdict": "verified", "memo": "시험"}
    assert client.post(f"/knowledge/{finding['id']}/verify", json=verdict, headers=mine).json()["verify"] == "verified"


def test_버전이_달라진_작업은_호출도_저장도_하지_않음(client, monkeypatch):
    headers = _login(client)
    chat = client.post("/chats", json={"title": "중단"}, headers=headers).json()
    monkeypatch.setattr(research, "_submit", lambda user, number, keys, version: research.execute_stage(user, number, keys, version + 1))
    called = []
    monkeypatch.setattr(research.llm, "call", lambda *a, **k: called.append(1))
    body = {"question": "중단된 실행", "request_key": "request-0002"}
    run = client.post(f"/chats/{chat['id']}/runs", json=body, headers=headers).json()
    assert not called and run["status"] == "running" and len(run["events"]) == 1

def test_근거_없는_이전_지식은_409_이고_대체된_지식은_404(client):
    headers = _login(client)
    user = client.get("/me", headers=headers).json()
    with research.transaction() as cursor:  # 시험 연결이라 끝에 되돌린다
        cursor.execute(
            "INSERT INTO `연구_지식` (`사용자_번호`, `지식_종류`, `주제`, `내용`) "
            "SELECT `번호`, 'finding', '이전 지식', '근거 없음' FROM `연구_사용자` WHERE `고유식별자`=%s",
            (user["user_id"],),
        )
        number = cursor.lastrowid
    path, verdict = f"/knowledge/{number}/verify", {"verdict": "verified", "memo": "시험"}
    assert client.post(path, json=verdict, headers=headers).status_code == 409
    with research.transaction() as cursor:
        cursor.execute("UPDATE `연구_지식` SET `상태`='superseded' WHERE `번호`=%s", (number,))
    rejected = {"verdict": "rejected", "memo": "시험"}
    assert client.post(path, json=rejected, headers=headers).status_code == 404
    with research.transaction() as cursor:
        cursor.execute("SELECT `검증_상태` FROM `연구_지식` WHERE `번호`=%s", (number,))
        assert cursor.fetchone()[0] == "unverified"


def test_자료_기준이_바뀌기_전의_실행은_이어서_진행하지_않는다(client, monkeypatch):
    headers = _login(client)
    chat = client.post("/chats", json={"title": "이전 기준"}, headers=headers).json()
    body = {"question": "예송논쟁의 쟁점은?", "request_key": "request-0003"}
    run = client.post(f"/chats/{chat['id']}/runs", json=body, headers=headers).json()
    monkeypatch.setattr(research, "POLICY", "sources-next")
    payload = {"request_id": run["pending"]["request_id"], "version": run["version"], "comment": ""}
    path = f"/runs/{run['id']}/decision"
    assert client.post(path, json={**payload, "decision": "approved"}, headers=headers).status_code == 409
    assert client.post(path, json={**payload, "decision": "rejected"}, headers=headers).status_code == 200
