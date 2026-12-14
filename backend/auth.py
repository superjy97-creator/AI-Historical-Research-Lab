"""사용자 토큰 발급·복구·인증(설계 v1.2 §6).

[원리] 토큰과 복구 코드는 무작위 값을 한 번만 보여 주고, DB 에는 서버 비밀값(pepper)으로 만든 지문(HMAC)만 둔다.
       DB 가 새어도 원래 값은 알 수 없다. 요청 본문의 사용자 번호는 믿지 않고 토큰으로 서버가 정한다.
"""

import hashlib
import hmac
import secrets
import time
import uuid
from collections import deque

from fastapi import Header, HTTPException, Request

from backend.config import setting, transaction

DAILY_ISSUE_LIMIT = 50  # 하루 발급 전역 상한(남용 방지)
ATTEMPTS_PER_MINUTE = 10
_attempts: deque[float] = deque()


def _digest(purpose: str, value: str) -> str:
    pepper = setting("AUTH_TOKEN_PEPPER")
    if len(pepper) < 32:
        raise HTTPException(503, "서버 인증 설정(AUTH_TOKEN_PEPPER)이 필요합니다")
    return hmac.new(pepper.encode(), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def guard(request: Request, access_code: str | None) -> None:
    """발급·복구 앞의 문지기: 속도 제한 + 접속 코드. 코드 설정이 없으면 이 컴퓨터에서만 허용한다."""
    now = time.monotonic()
    while _attempts and now - _attempts[0] > 60:
        _attempts.popleft()
    if len(_attempts) >= ATTEMPTS_PER_MINUTE:
        raise HTTPException(429, "요청이 많습니다. 1분 뒤 다시 시도해 주세요")
    _attempts.append(now)
    expected = setting("RESEARCH_ACCESS_CODE")
    if expected:
        if not hmac.compare_digest(expected.encode(), (access_code or "").encode()):
            raise HTTPException(403, "접속 코드가 맞지 않습니다")
    elif not (request.client and request.client.host in {"127.0.0.1", "::1", "testclient"}):
        raise HTTPException(403, "외부 접속에는 서버에 접속 코드 설정이 필요합니다")


def _new_pair() -> tuple[str, str]:
    return secrets.token_urlsafe(32), secrets.token_urlsafe(32)


def issue(display_name: str | None) -> dict:
    token, recovery = _new_pair()
    user_id = str(uuid.uuid4())
    hashes = _digest("token", token), _digest("recovery", recovery)
    with transaction() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM `연구_사용자` WHERE `생성시각` > UTC_TIMESTAMP(6) - INTERVAL 1 DAY"
        )
        if cursor.fetchone()[0] >= DAILY_ISSUE_LIMIT:
            raise HTTPException(429, "오늘 발급할 수 있는 수를 넘었습니다")
        cursor.execute(
            "INSERT INTO `연구_사용자` (`고유식별자`, `표시이름`, `토큰_해시`, `복구코드_해시`, `토큰_발급시각`) "
            "VALUES (%s,%s,%s,%s,UTC_TIMESTAMP(6))",
            (user_id, display_name, *hashes),
        )
    return {"user_id": user_id, "token": token, "recovery_code": recovery}


def recover(recovery_code: str) -> dict:
    token, recovery = _new_pair()
    old = _digest("recovery", recovery_code.strip())
    with transaction() as cursor:
        cursor.execute(
            "SELECT `고유식별자` FROM `연구_사용자` WHERE `복구코드_해시`=%s AND `상태`='active' FOR UPDATE",
            (old,),
        )
        row = cursor.fetchone()
        changed = 0
        if row:
            changed = cursor.execute(
                "UPDATE `연구_사용자` SET `토큰_해시`=%s, `복구코드_해시`=%s, `토큰_발급시각`=UTC_TIMESTAMP(6), "
                "`복구시각`=UTC_TIMESTAMP(6) WHERE `복구코드_해시`=%s AND `상태`='active' "
                "AND (`복구시각` IS NULL OR `복구시각` < UTC_TIMESTAMP(6) - INTERVAL 10 MINUTE)",
                (_digest("token", token), _digest("recovery", recovery), old),
            )
    if not changed:
        raise HTTPException(401, "복구할 수 없습니다. 코드를 확인하거나 10분 뒤 다시 시도해 주세요")
    return {"user_id": row[0], "token": token, "recovery_code": recovery}


def current_user(authorization: str = Header(default="")) -> dict:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "로그인이 필요합니다")
    hashed = _digest("token", token.strip())
    with transaction() as cursor:
        cursor.execute(
            "SELECT `번호`, `고유식별자`, `표시이름` FROM `연구_사용자` WHERE `토큰_해시`=%s AND `상태`='active'",
            (hashed,),
        )
        row = cursor.fetchone()
    if not row:
        raise HTTPException(401, "로그인이 필요합니다")
    return {"id": row[0], "user_id": row[1], "display_name": row[2]}
