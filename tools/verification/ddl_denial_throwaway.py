"""DDL 거절 시험을 폐기용 임시 MariaDB 서버에서 실행한다. 실제 DB 와 .env 는 쓰지 않는다.

[원리] 임시 폴더에 새 데이터 디렉터리를 만들고 127.0.0.1 의 빈 포트에만 서버를 띄운 뒤, 시험 DB 와
SELECT·INSERT 만 가진 계정을 만든다. 접속값은 환경변수로만 넘기며(환경변수가 .env 보다 우선) 끝나면 모두 지운다.
사용: .venv\\Scripts\\python.exe -m tools.verification.ddl_denial_throwaway
"""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[2]
TEST_DB = "zz_ddl_시험_1"
ACCOUNTS = {"DEV": "ahrl_dev_user", "RESEARCH": "ahrl_research_user"}


def binary(name: str) -> str:
    found = shutil.which(name)
    if not found:
        matches = sorted(Path("C:/Program Files").glob(f"MariaDB*/bin/{name}.exe"))
        found = str(matches[-1]) if matches else None
    if not found:
        raise SystemExit(f"{name} 실행 파일이 없습니다")
    return found


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def throwaway_server(**options):
    """임시 데이터 폴더의 일회용 서버. (root 연결, 포트)를 돌려주고 끝나면 서버와 폴더를 지운다."""
    with tempfile.TemporaryDirectory(prefix="ahrl_tmpdb_", ignore_cleanup_errors=True) as work:
        data = Path(work) / "data"
        subprocess.run([binary("mariadb-install-db"), f"--datadir={data}"], check=True, capture_output=True)  # noqa: S603
        port = free_port()
        server = subprocess.Popen(  # noqa: S603 - 고정된 로컬 실행 파일
            [binary("mariadbd"), "--no-defaults", f"--datadir={data}", f"--port={port}",
             "--bind-address=127.0.0.1", "--skip-name-resolve", "--console"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            admin = None
            for _ in range(60):
                try:
                    admin = pymysql.connect(host="127.0.0.1", port=port, user="root", charset="utf8mb4", **options)
                    break
                except pymysql.err.OperationalError:
                    time.sleep(0.5)
            if admin is None or server.poll() is not None:
                raise SystemExit("임시 서버가 시작되지 않았습니다")
            with admin.cursor() as cursor:
                cursor.execute("SELECT @@datadir")
                # 그 포트를 다른 서버가 차지했을 때 거기에 아무것도 만들지 않는다
                if Path(cursor.fetchone()[0]).resolve() != data.resolve():
                    raise SystemExit("임시 서버가 아닌 곳에 접속되어 중단합니다")
            yield admin, port
            admin.close()
        finally:
            server.terminate()
            server.wait(timeout=30)


def main() -> int:
    with throwaway_server() as (admin, port):
        env = {k: v for k, v in os.environ.items() if k != "AHRL_DB_TARGET"}
        env |= {"AHRL_DDL_TEST_DB": TEST_DB, "PYTHON_DOTENV_DISABLED": "true"}  # 자식은 .env 를 읽지 않는다
        with admin.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE `{TEST_DB}` CHARACTER SET utf8mb4")
            for team, user in ACCOUNTS.items():
                password = secrets.token_urlsafe(24)
                cursor.execute(f"CREATE USER '{user}'@'127.0.0.1' IDENTIFIED BY %s", (password,))
                cursor.execute(f"GRANT SELECT, INSERT ON `{TEST_DB}`.* TO '{user}'@'127.0.0.1'")
                env |= {
                    f"{team}_DB_HOST": "127.0.0.1", f"{team}_DB_PORT": str(port), f"{team}_DB_USER": user,
                    f"{team}_DB_PASSWORD": password, f"{team}_DB_NAME": TEST_DB,
                    f"{team}_DB_TLS_MODE": "disabled", f"{team}_DB_SSL_CA": "",
                }
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
             "tests/test_db_local.py", "-k", "DDL_거절_격리DB"],
            cwd=ROOT, env=env, check=False,
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
