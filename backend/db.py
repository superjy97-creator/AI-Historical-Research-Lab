"""두 팀(dev, research)의 MariaDB 접속. 로컬과 Layerbase Cloud에서 같은 코드를 쓴다.

접속 정보는 .env(또는 서버 환경 변수)의 접두사로 구분한다: DEV_DB_*, RESEARCH_DB_*.
로컬 PC에서 Layerbase 를 함께 쓸 때는 별도 묶음 CLOUD_DEV_DB_*, CLOUD_RESEARCH_DB_* 를 쓴다(TLS 필수).
TLS_MODE=required(기본)이면 인증서와 호스트 이름을 검증하고, disabled는 이 컴퓨터(루프백)에서만 허용한다.
"""

# [흐름] .env 읽기 -> 값 검사 -> TLS 방식 결정 -> 접속. 화면·API·점검 도구가 모두 이 파일로 접속한다
# [이유] 접속 방법을 한 곳에 두면 로컬에서 클라우드로 옮길 때 .env 값만 바꾸면 된다
import ipaddress
import os
from pathlib import Path

import certifi
import pymysql
from dotenv.main import DotEnv, _load_dotenv_disabled

# 프로젝트 최상위 폴더. 어느 위치에서 실행해도 .env 를 찾기 위해 파일 위치로 계산한다
ROOT = Path(__file__).resolve().parents[1]
# 서비스가 쓰는 팀(상태 점검 /health/db 도 이 목록만 확인한다). Render 에서는 이 이름에 Layerbase 값을 넣는다
TEAMS = {"dev": "DEV_DB", "research": "RESEARCH_DB"}
# 로컬 PC에서 로컬 DB와 Layerbase 를 동시에 쓰기 위한 별도 묶음(이중 저장·연동 점검용). 명시해서 부를 때만 쓴다
# [이유] 같은 이름을 PowerShell 환경에 덮어쓰면 비밀번호가 명령 기록에 남을 수 있어 이름 자체를 나눈다
CLOUD_TEAMS = {"cloud_dev": "CLOUD_DEV_DB", "cloud_research": "CLOUD_RESEARCH_DB"}
ALL_TEAMS = {**TEAMS, **CLOUD_TEAMS}
LOOPBACK_NAMES = {"localhost"}


# 설정 실수와 DB 오류를 구분해 사용자에게 알맞은 안내를 하기 위한 전용 오류
class DbConfigError(Exception):
    """접속 설정 오류. 메시지에는 비밀값을 넣지 않는다."""


# 루프백(자기 자신)은 통신이 컴퓨터 밖으로 나가지 않는 주소다
def _is_loopback(host: str) -> bool:
    if host.lower() in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# 팀 이름(dev, research)에 맞는 설정을 읽고 잘못된 값은 접속 전에 알려 준다
# credentials=False 는 접속 대상(HOST·PORT·NAME)과 TLS 설정만 읽는다. 앱 계정을 만들기 전에 관리자가
# 같은 대상에 접속해야 하는 클라우드 스키마 적용(scripts/setup_cloud_schema.py) 전용이다(USER·PASSWORD 미포함)
def load_settings(team: str, credentials: bool = True) -> dict:
    if team not in ALL_TEAMS:
        raise DbConfigError(f"알 수 없는 팀: {team}")
    # [이유] .env 를 프로세스 환경에 올리지 않고 읽기만 한다. load_dotenv 는 .env 의 모든 항목(API 키 포함)을
    # 환경에 등록해, 서버가 SDK 자동 인식을 막으려고 지운 키를 DB 접속 때마다 되살릴 수 있었다(설계 v1.2 §7.1)
    # 예전 load_dotenv(override=False)와 같은 파서·보간 규칙(${이름}은 프로세스 환경 우선)으로 값만 계산한다.
    # dotenv_values 는 보간 우선순위가 반대(.env 우선)라서 쓰지 않는다(python-dotenv 1.2.4 설치 소스 확인)
    # PYTHON_DOTENV_DISABLED 가 켜져 있으면 예전 load_dotenv 처럼 .env 를 아예 읽지 않는다(배포 환경 설정만 사용)
    file_values = (
        {}
        if _load_dotenv_disabled()
        else DotEnv(
            ROOT / ".env", encoding="utf-8", interpolate=True, override=False
        ).dict()
    )
    prefix = ALL_TEAMS[team]

    # 이미 설정된 환경 변수(서버 설정)가 우선하고, 없을 때만 .env 값을 쓴다(빈 값이라도 환경에 있으면 그 값)
    def raw(name: str) -> str:
        if name in os.environ:
            return os.environ[name]
        return file_values.get(name) or ""

    def value(key: str) -> str:
        return raw(f"{prefix}_{key}").strip()

    # 비밀번호는 앞뒤 공백도 그대로 둔다
    password = raw(f"{prefix}_PASSWORD")
    # 빠진 항목의 이름만 모은다. 값은 오류 메시지에 절대 넣지 않는다
    keys = ("HOST", "PORT", "NAME", "USER") if credentials else ("HOST", "PORT", "NAME")
    missing = [f"{prefix}_{key}" for key in keys if not value(key)]
    if credentials and not password:
        missing.append(f"{prefix}_PASSWORD")
    if missing:
        raise DbConfigError("설정 항목이 비어 있습니다: " + ", ".join(missing))
    if not value("PORT").isdigit() or not 1 <= int(value("PORT")) <= 65535:
        raise DbConfigError(f"{prefix}_PORT 는 1~65535 사이의 숫자여야 합니다")
    # TLS 는 통신 암호화와 서버 신원 확인이다. 적지 않으면 안전한 쪽(required)을 택한다
    mode = (value("TLS_MODE") or "required").lower()
    if mode not in {"required", "disabled"}:
        raise DbConfigError(f"{prefix}_TLS_MODE 는 required 또는 disabled 여야 합니다")
    # 클라우드 묶음은 인터넷을 지나므로 TLS 를 끌 수 없다(적지 않으면 위에서 required 가 된다)
    if team in CLOUD_TEAMS and mode != "required":
        raise DbConfigError(f"{prefix}_TLS_MODE 는 required 여야 합니다(클라우드)")
    host = value("HOST")
    if mode == "disabled" and not _is_loopback(host):
        raise DbConfigError("TLS 없이 접속하는 것은 이 컴퓨터(루프백)에서만 허용됩니다")
    # 클라우드(required)는 인터넷에 열려 있다. 로컬용 4자리 번호를 실수로 옮겨 쓰면 접속 전에 막는다
    if credentials and mode == "required" and len(password) < 12:
        raise DbConfigError(
            f"{prefix}_PASSWORD 가 짧습니다. 클라우드에는 긴 비밀번호를 사용하세요"
        )
    ssl_ca = value("SSL_CA") or certifi.where()
    if mode == "required" and not Path(ssl_ca).is_file():
        raise DbConfigError(f"{prefix}_SSL_CA 파일을 찾을 수 없습니다")
    settings = {
        "team": team,
        "host": host,
        "port": int(value("PORT")),
        "database": value("NAME"),
        "tls_mode": mode,
        "ssl_ca": ssl_ca,
    }
    if credentials:
        settings.update(user=value("USER"), password=password)
    return settings


# 자동 커밋을 끄면 commit 을 부르기 전까지 저장이 확정되지 않아, 여러 저장을 한 묶음(트랜잭션)으로 성공시키거나 취소할 수 있다
def connect(team: str) -> pymysql.connections.Connection:
    """자동 커밋을 끈 연결을 돌려준다. 세션 시간대는 UTC로 맞춘다."""
    return connect_settings(load_settings(team))


# 이미 읽고 검사한 설정으로 접속한다(검사한 값과 실제 접속 값이 어긋나지 않게 .env 를 다시 읽지 않는다)
def connect_settings(s: dict) -> pymysql.connections.Connection:
    """load_settings 가 돌려준 설정 그대로 접속한다."""
    options = {
        "host": s["host"],
        "port": s["port"],
        "database": s["database"],
        "user": s["user"],
        "password": s["password"],
        "charset": "utf8mb4",
        "connect_timeout": 30,  # 클라우드 DB가 깨어나는 시간을 고려
        "read_timeout": 60,
        "write_timeout": 60,
        "autocommit": False,
        "init_command": "SET time_zone = '+00:00'",
    }
    # required 는 인증서(ssl_ca)와 서버 이름까지 확인해 가짜 서버에 비밀번호를 보내지 않는다
    if s["tls_mode"] == "disabled":
        options["ssl_disabled"] = True  # 지정하지 않으면 PyMySQL이 TLS를 자동 시도한다
    else:
        options.update(
            ssl_ca=s["ssl_ca"], ssl_verify_cert=True, ssl_verify_identity=True
        )
    return pymysql.connect(**options)
