"""FastAPI 서버의 시작점. 화면(Streamlit)의 요청을 받아 인증·연구 흐름·DB 로 연결한다.

[흐름] 화면 -> 이 서버의 주소(API) -> 토큰으로 사용자 확인 -> 연구 흐름(research.py) -> MariaDB
[이유] DB 비밀번호와 연구 규칙을 서버에만 두고, 화면은 요청만 하게 해야 안전하다.

로컬 실행: .venv\\Scripts\\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 9000
"""

from typing import Annotated, Literal

import pymysql
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints

from backend import auth, llm, research
from backend.config import flag, setting, team_name
from backend.db import TEAMS, DbConfigError, connect

# 공개 서버에서 API 설명서(/docs 등)가 보이지 않도록 끈다. openapi_url 을 없애면 설명서 화면도 함께 꺼진다.
app = FastAPI(title="AI 역사학 연구실", openapi_url=None, docs_url=None, redoc_url=None)

User = Annotated[dict, Depends(auth.current_user)]


def Text(maximum: int, minimum: int = 1):
    """입력 길이를 제한한 문자열. 지나치게 긴 입력은 DB 에 가기 전에 거절한다."""
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=minimum, max_length=maximum)]


class IssueBody(BaseModel):
    display_name: Text(50, 0) | None = None
    access_code: Text(200, 0) | None = None


class RecoverBody(BaseModel):
    recovery_code: Text(100)
    access_code: Text(200, 0) | None = None


class ChatBody(BaseModel):
    title: Text(200)


class RunBody(BaseModel):
    question: Text(1000, 2)
    request_key: Text(64, 8)
    models: dict[str, str] | None = None


class DecisionBody(BaseModel):
    request_id: Text(64)
    version: int
    decision: Literal["approved", "needs_revision", "rejected"]
    comment: Text(2000, 0) = ""


class VerifyBody(BaseModel):
    verdict: Literal["verified", "rejected"]
    memo: Text(1000)


def llm_keys(
    x_anthropic_key: str = Header(default=""),
    x_openai_key: str = Header(default=""),
    x_google_key: str = Header(default=""),
) -> dict:
    keys = {"anthropic": x_anthropic_key, "openai": x_openai_key, "google": x_google_key}
    return {name: value.strip() for name, value in keys.items() if value.strip()}


Keys = Annotated[dict, Depends(llm_keys)]


# DB 오류 원문에는 접속 주소·계정이 담길 수 있어 밖으로 보내지 않는다
@app.exception_handler(pymysql.MySQLError)
@app.exception_handler(DbConfigError)
def database_error(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": "데이터베이스에 연결하거나 저장하지 못했습니다"}, status_code=503)


# 기본 422 응답은 입력값을 그대로 되돌려 접속 코드·복구 코드가 노출되므로 위치와 종류만 알려 준다
@app.exception_handler(RequestValidationError)
def invalid_input(request: Request, error: RequestValidationError) -> JSONResponse:
    where = [{"loc": [str(part) for part in item["loc"]], "type": item["type"]} for item in error.errors()]
    return JSONResponse({"detail": "입력값이 올바르지 않습니다", "errors": where}, status_code=422)


# 서버 프로세스가 살아 있는지만 확인한다. DB에 접속하지 않으므로 DB가 고장 나도 응답한다.
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# 로그인한 사용자만 DB 상태를 볼 수 있다(누구나 열면 외부에서 DB를 계속 깨울 수 있다).
# async 가 아닌 def 로 둔 이유: DB 접속이 끝날 때까지 기다리는 코드라서, FastAPI 가 별도 작업 공간에서 실행해
# 그동안 다른 요청이 멈추지 않게 한다.
@app.get("/health/db")
def health_db(user: User) -> dict:
    result = {}
    for team in TEAMS:
        try:
            with connect(team_name(team)) as connection, connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            result[team] = "ok"
        except (DbConfigError, pymysql.MySQLError, OSError):
            result[team] = "error"
    return result


@app.get("/config")
def config() -> dict:
    models = {}
    for provider in llm.PROVIDERS:
        allowed, default = llm.allowed_models(provider)
        models[provider] = {"allowed": allowed, "default": default}
    return {
        "mock_llm": flag("AHRL_MOCK_LLM"),
        "access_code_required": bool(setting("RESEARCH_ACCESS_CODE")),
        "dev_view": flag("AHRL_DEV_VIEW"),
        "models": models,
    }


@app.post("/auth/issue")
def auth_issue(body: IssueBody, request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"  # 토큰은 한 번만 보이며 어디에도 저장되지 않게 한다
    auth.guard(request, body.access_code)
    return auth.issue(body.display_name or None)


@app.post("/auth/recover")
def auth_recover(body: RecoverBody, request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    auth.guard(request, body.access_code)
    return auth.recover(body.recovery_code)


@app.get("/me")
def me(user: User) -> dict:
    return {"user_id": user["user_id"], "display_name": user["display_name"]}


@app.get("/chats")
def chats(user: User) -> list:
    return research.list_chats(user)


@app.post("/chats")
def new_chat(body: ChatBody, user: User) -> dict:
    return research.create_chat(user, body.title)


@app.get("/chats/{chat_id}/runs")
def runs(chat_id: str, user: User) -> list:
    return research.list_runs(user, chat_id)


@app.post("/chats/{chat_id}/runs")
def new_run(chat_id: str, body: RunBody, user: User, keys: Keys) -> dict:
    return research.start_run(user, chat_id, body.question, body.request_key, body.models, keys)


@app.get("/runs/{run_id}")
def run(run_id: str, user: User) -> dict:
    return research.get_run(user, run_id)


@app.post("/runs/{run_id}/decision")
def decision(run_id: str, body: DecisionBody, user: User, keys: Keys) -> dict:
    return research.decide(user, run_id, body.request_id, body.version, body.decision, body.comment, keys)


@app.get("/knowledge")
def knowledge(user: User) -> list:
    return research.list_knowledge(user)


@app.post("/knowledge/{number}/verify")
def knowledge_verify(number: int, body: VerifyBody, user: User) -> dict:
    return research.verify_knowledge(user, number, body.verdict, body.memo)


# 개발팀 기록은 서버 설정으로 켜고 이 컴퓨터에서 접속한 경우에만 보인다(외부 접속은 설정이 켜져도 거절)
@app.get("/dev/summary")
def dev_summary(request: Request, user: User) -> dict:
    local = request.client and request.client.host in {"127.0.0.1", "::1", "testclient"}
    if not (flag("AHRL_DEV_VIEW") and local):
        raise HTTPException(404, "찾을 수 없습니다")
    return research.dev_summary()
