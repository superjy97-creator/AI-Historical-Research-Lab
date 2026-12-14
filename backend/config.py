"""서버 설정 읽기와 DB 작업 묶음.

[흐름] 이름 -> 프로세스 환경 -> .env 순으로 값을 찾고, DB 는 한 묶음(트랜잭션) 단위로 연다.
[이유] .env 를 환경에 올리지 않아야 SDK 가 서버 키를 자동으로 집어 가지 않는다(설계 v1.2 §7.1).
"""

import os
from contextlib import contextmanager

from backend import db


def setting(name: str, default: str = "") -> str:
    if name in os.environ:
        return os.environ[name].strip()
    if db._load_dotenv_disabled():
        return default
    values = db.DotEnv(
        db.ROOT / ".env", encoding="utf-8", interpolate=True, override=False
    ).dict()
    return (values.get(name) or default).strip()


def flag(name: str) -> bool:
    return setting(name).lower() == "true"


def team_name(team: str) -> str:
    """AHRL_DB_TARGET=cloud 이면 내 PC의 서버가 Layerbase(CLOUD_*)를 쓴다. 배포 서버는 비워 둔다."""
    return f"cloud_{team}" if setting("AHRL_DB_TARGET").lower() == "cloud" else team


@contextmanager
def transaction(team: str = "research"):
    """성공하면 확정(commit), 중간에 실패하면 전부 취소(rollback)한다."""
    connection = db.connect(team_name(team))
    try:
        with connection.cursor() as cursor:
            yield cursor
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()
