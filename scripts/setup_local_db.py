"""[관리자용 · 로컬 전용] 전용 DB 2개, 계정 2개, 테이블, 최소 권한을 만든다.

실행(사용자가 직접): .venv\\Scripts\\python.exe -m scripts.setup_local_db
- 관리자(root) 비밀번호와 새 계정 비밀번호 2개를 글자를 가린 입력창으로 받는다. 어디에도 저장·출력하지 않는다.
- 새 계정 비밀번호는 사용자가 .env 의 DEV_DB_PASSWORD, RESEARCH_DB_PASSWORD 에 같은 값으로 직접 입력한다.
- 수업용 DB와 기존 계정은 건드리지 않는다. 이 컴퓨터(127.0.0.1:3307)에만 접속한다.
"""

# [흐름] 비밀번호 입력 -> 관리자 접속 -> DB 생성 -> 계정 생성 -> 테이블 생성 -> 권한 부여
# [이유] 비밀번호를 파일이나 명령에 적지 않으려고 글자를 가린 입력창으로 받는다
import getpass
import string
import sys
import tkinter
from pathlib import Path

import pymysql

# SQL 파일이 있는 폴더와 로컬 DB 주소
DB_DIR = Path(__file__).resolve().parents[1] / "db"
HOST, PORT = "127.0.0.1", 3307
ACCOUNT_HOST = "127.0.0.1"
# 팀마다 (표시 이름, DB, 계정, 테이블 SQL)
TEAMS = (
    ("개발팀", "역사연구실_개발", "ahrl_dev_user", "100_ahrl_dev.sql"),
    ("연구팀", "역사연구실_연구", "ahrl_research_user", "110_ahrl_research.sql"),
)
MIN_LENGTH = 12
PIN_LENGTH = 4
# .env 파일과 DB에서 똑같이 해석되는 글자만 새 비밀번호에 허용한다(공백, #, 따옴표, $, 역슬래시 제외)
ALLOWED = set(string.ascii_letters + string.digits + "-_!@%^*+=.,?")


# 이 컴퓨터 안에서만 접속하는 계정(127.0.0.1)이라 사용자 결정에 따라 숫자 4자리도 허용한다.
# 4자리는 1만 가지뿐이라 쉽게 맞힐 수 있으므로 클라우드 DB에는 같은 방식을 쓰지 않는다.
def is_pin(value: str) -> bool:
    return len(value) == PIN_LENGTH and set(value) <= set(string.digits)


# DB 드라이버는 한 번에 한 문장씩 실행하므로 파일을 문장 단위로 자른다
def statements(filename: str) -> list[str]:
    """주석 줄을 빼고 세미콜론 기준으로 문장을 나눈다(이 폴더의 SQL은 문자열 안에 세미콜론이 없다)."""
    text = (DB_DIR / filename).read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.strip().startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


# 터미널은 숫자 키패드나 한글 입력 상태에 따라 글자가 다르게 들어올 수 있어 별도 입력창을 쓴다.
# 입력한 글자는 가려지고 글자 수만 보인다. 취소하면 None 을 돌려준다.
def dialog_secret(title: str) -> str | None:
    window = tkinter.Tk()
    window.title("비밀번호 입력")
    window.attributes("-topmost", True)
    result: list[str] = []
    text = tkinter.StringVar()
    count = tkinter.StringVar(value="입력한 글자 수: 0")
    text.trace_add("write", lambda *_: count.set(f"입력한 글자 수: {len(text.get())}"))

    def accept(*_):
        result.append(text.get())
        window.destroy()

    tkinter.Label(window, text=title).pack(padx=20, pady=(15, 5))
    entry = tkinter.Entry(window, show="●", width=36, textvariable=text)
    entry.pack(padx=20)
    tkinter.Label(window, textvariable=count).pack(pady=5)
    tkinter.Button(window, text="확인", width=12, command=accept).pack(pady=(0, 15))
    window.bind("<Return>", accept)
    window.bind("<Escape>", lambda *_: window.destroy())
    entry.focus_force()
    window.mainloop()
    return result[0] if result else None


# 입력창을 쓸 수 없을 때나 --console 을 준 경우에만 터미널 숨김 입력을 쓴다.
def ask_secret(title: str) -> str:
    if "--console" not in sys.argv:
        try:
            value = dialog_secret(title)
        except tkinter.TclError as error:  # 화면을 만들 수 없는 환경
            print(
                f"입력창을 열 수 없어 터미널 입력을 사용합니다({type(error).__name__})."
            )
        else:
            if value is None:
                raise KeyboardInterrupt
            return value
    return getpass.getpass(f"{title}: ")


# 길이, 허용 글자, 계정 간 중복, 두 번 입력 일치를 확인할 때까지 다시 묻는다.
def ask_new_password(label: str, taken: list[str]) -> str:
    while True:
        first = ask_secret(
            f"{label} 계정의 새 비밀번호(숫자 {PIN_LENGTH}자리 또는 {MIN_LENGTH}자 이상)"
        )
        if not is_pin(first) and len(first) < MIN_LENGTH:
            print(
                f"  {label}: 숫자 {PIN_LENGTH}자리 또는 {MIN_LENGTH}자 이상이어야 합니다."
            )
        elif not set(first) <= ALLOWED:
            print(
                f"  {label}: 영문, 숫자, - _ ! @ % ^ * + = . , ? 만 쓸 수 있습니다(한/영 키 확인)."
            )
        elif first in taken:
            print(f"  {label}: 두 계정의 비밀번호는 서로 달라야 합니다.")
        elif first != ask_secret(f"{label} 계정 비밀번호를 한 번 더"):
            print(f"  {label}: 두 입력이 다릅니다.")
        else:
            return first


# [이유] 공용 PC라 무엇이든 바꾸기 전에 읽기만 하여 충돌을 확인한다(삼자 합의 2번, 12/12 진단 합의)
# - 역할(is_role='Y', 예: PUBLIC)은 로그인할 수 없으므로 계정 판정에서 뺀다(권한은 시험 전 점검에서 따로 본다)
# - 호스트가 서버 이름(@@hostname)과 대소문자만 무시하고 똑같은 계정은 "자기 호스트명 계정"으로 따로 본다
#   이름 역조회가 꺼져 있다고(skip_name_resolve=1) 확인될 때만 안내 후 통과하고, 켜져 있거나 알 수 없으면 사용자 확인 1회를 받는다
# - %, 빈 호스트의 일반 계정, 다른 호스트·IP 계정이 있으면 중단한다
# - 프로젝트 DB·계정이 이미 있으면 중단한다. 중간 실패 뒤 다시 실행할 때(--resume)만 허용하되,
#   프로젝트 계정이 127.0.0.1 외의 호스트에 있거나 역할을 받았으면 재개해도 중단한다
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


# 계정 목록을 역할·로컬·자기 호스트명·원격으로 나눈다. DB 없이 시험할 수 있게 순수 함수로 둔다
def classify_accounts(accounts, server_hostname: str) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {"role": [], "local": [], "self": [], "remote": []}
    for user, host, is_role in accounts:
        name = f"{user}@{host}"
        if is_role == "Y":
            groups["role"].append(name)
        elif host.lower() in LOCAL_HOSTS:
            groups["local"].append(name)
        elif server_hostname and host.lower() == server_hostname.lower():
            # 줄인 이름·별칭은 인정하지 않는다(전체 문자열 일치만)
            groups["self"].append(name)
        else:
            groups["remote"].append(name)  # %, 빈 호스트, 다른 이름·IP
    return {key: sorted(value) for key, value in groups.items()}


# 계정마다 서버 전체(전역) 권한과 받은 역할을 요약한다. 비밀번호 해시가 섞이는 SHOW GRANTS 는 쓰지 않는다
def privilege_summary(cursor, names: list[str]) -> dict[str, str]:
    cursor.execute(
        "SELECT grantee, privilege_type FROM information_schema.user_privileges"
    )
    privileges: dict[str, list[str]] = {}
    for grantee, privilege in cursor.fetchall():
        user, _, host = grantee.partition("@")
        privileges.setdefault(
            f"{user.strip(chr(39))}@{host.strip(chr(39))}", []
        ).append(privilege)
    cursor.execute("SELECT user, host, role FROM mysql.roles_mapping")
    roles: dict[str, list[str]] = {}
    for user, host, role in cursor.fetchall():
        roles.setdefault(f"{user}@{host}", []).append(role)
    summary = {}
    for name in names:
        granted = [p for p in privileges.get(name, []) if p != "USAGE"]
        text = f"전역 권한 {len(granted)}개" + (
            " (SUPER 포함)" if "SUPER" in granted else ""
        )
        if roles.get(name):
            text += f", 받은 역할: {', '.join(sorted(roles[name]))}"
        summary[name] = text
    return summary


# 자기 호스트명 계정을 보여 주고 사용자가 직접 "진행"을 입력해야 계속한다
def confirm_self_host(names: list[str], summary: dict[str, str]) -> bool:
    print(
        "확인 필요: 이 PC 이름으로 된 계정이 있습니다(기존 계정이며 바꾸지 않습니다)."
    )
    for name in names:
        print(
            f"  - {name} ({summary.get(name, '권한 확인 안 됨')}; DB별 권한은 표시하지 않음)"
        )
    print(
        "  이 계정은 접속한 IP를 이름으로 바꿔 이 PC 이름과 맞을 때만 쓰입니다. 이름 확인은 장비 인증이 아니라서"
        " 같은 네트워크에서 이름을 위조하면 이 계정으로 접속될 위험이 남습니다."
        " 외부에서 실제로 접속되는지는 확인하지 않았습니다(배포 단계에서 확인)."
    )
    try:
        answer = input(
            "  이대로 진행하려면 '진행'을 입력하세요(그 밖의 입력은 중단): "
        ).strip()
    except EOFError:  # 입력을 받을 수 없는 실행(파이프 등)은 진행하지 않은 것으로 본다
        return False
    return answer == "진행"


# 문제 목록을 보여 주고 중단한다
def stop(title: str, items: list[str]) -> bool:
    print(f"중단: {title}(아무것도 바꾸지 않았습니다).")
    for item in items:
        print(f"  - {item}")
    print("이 목록을 Claude에게 알려 주세요.")
    return True


def conflicts(cursor) -> bool:
    # 비밀번호·인증 문자열 열은 읽지 않는다
    cursor.execute("SELECT user, host, is_role FROM mysql.user")
    rows = cursor.fetchall()
    cursor.execute("SELECT @@hostname, @@skip_name_resolve")
    server_hostname, skip_resolve = cursor.fetchone()
    groups = classify_accounts(rows, server_hostname)
    if groups["role"]:
        print(f"역할(로그인 불가)은 판정에서 제외: {', '.join(groups['role'])}")
    if groups["remote"]:
        return stop("다른 컴퓨터에서 접속할 수 있는 계정이 있습니다", groups["remote"])
    if groups["self"]:
        if str(skip_resolve).upper() in ("1", "ON"):  # 꺼짐이 확인된 경우만
            print(
                f"자기 호스트명 계정 {', '.join(groups['self'])}: 이름 역조회가 꺼져 있어 접속에 쓰이지 않습니다."
            )
        elif not confirm_self_host(
            groups["self"], privilege_summary(cursor, groups["self"])
        ):
            print(
                "중단: 사용자가 진행을 선택하지 않았습니다(아무것도 바꾸지 않았습니다)."
            )
            return True
    names = {user for _, _, user, _ in TEAMS}
    project = sorted((u, h) for u, h, r in rows if u in names and r != "Y")
    if "--resume" in sys.argv:
        # 재개해도 스크립트가 만들지 않은 형태의 프로젝트 계정은 그대로 두고 중단한다
        odd = [f"계정 {u}@{h}(127.0.0.1 아님)" for u, h in project if h != ACCOUNT_HOST]
        cursor.execute("SELECT user, host, role FROM mysql.roles_mapping")
        odd += [
            f"계정 {u}@{h}이 받은 역할 {r}"
            for u, h, r in cursor.fetchall()
            if u in names
        ]
        if odd:
            return stop("재개할 수 없는 프로젝트 계정 상태입니다", sorted(odd))
        return False
    databases = [database for _, database, _, _ in TEAMS]
    found = [f"계정 {u}@{h}" for u, h in project]
    cursor.execute(
        "SELECT schema_name FROM information_schema.schemata WHERE schema_name IN (%s, %s)",
        databases,
    )
    found += sorted(f"DB {row[0]}" for row in cursor.fetchall())
    if found:
        return stop("프로젝트 DB·계정이 이미 있습니다", found)
    print("충돌 확인: 원격 접속 계정 없음, 프로젝트 DB·계정 없음")
    return False


# [이유] 계정 비밀번호를 바꾸거나 무엇이든 만들기 전에(읽기만 하여) 테이블 상태를 확인한다
# 테이블·뷰가 하나도 없는 DB에만 스키마를 만든다. 무엇이라도 있으면 쓰기 전에 중단한다
# (재개 시 기존 테이블을 설계와 같다고 믿고 건너뛰려면 FK 대상 열·CHECK 식까지 대조해야 하는데,
#  이름 대조로는 충분하지 않아 12/12 교차 검증 합의에 따라 자동 재개는 테이블이 없을 때로 한정한다)
def schema_plan(cursor) -> set[str] | None:
    found = []
    for label, database, _, _ in TEAMS:
        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = %s",
            (database,),
        )
        count = cursor.fetchone()[0]
        if count:
            found.append(f"{label} DB {database}: 테이블·뷰 {count}개")
    if found:
        stop("이미 테이블이 있어 자동으로 이어서 만들지 않습니다", found)
        return None
    return {database for _, database, _, _ in TEAMS}


# 중간에 실패하면(테이블을 만들기 전까지만) --resume 으로 이미 있는 DB·계정을 맞춰 다시 실행할 수 있다
def main() -> int:
    print(
        "로컬 MariaDB(127.0.0.1:3307)에 전용 DB·계정을 만듭니다. 수업용 DB는 건드리지 않습니다."
    )
    root_password = ask_secret("로컬 MariaDB 관리자(root) 비밀번호")

    try:
        connection = pymysql.connect(
            host=HOST,
            port=PORT,
            user="root",
            password=root_password,
            ssl_disabled=True,  # 이 컴퓨터 안의 접속이라 TLS를 자동 시도하지 않는다(db.py 와 같은 방식)
            charset="utf8mb4",
            connect_timeout=10,
        )
        with connection, connection.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            version = cursor.fetchone()[0]
            print(f"서버: {version}")
            if "MariaDB" not in version:
                print("중단: MariaDB가 아닙니다. 포트 3307이 맞는지 확인하세요.")
                return 1

            if conflicts(cursor):
                return 1
            if schema_plan(cursor) is None:
                return 1

            # 확인을 모두 통과한 뒤에만 새 비밀번호를 받는다(중단될 때 헛입력을 하지 않게)
            passwords: list[str] = []
            for label, *_ in TEAMS:
                passwords.append(ask_new_password(label, passwords))

            for statement in statements("000_local_create.sql"):
                cursor.execute(statement)
            print("DB 확인·생성: 역사연구실_개발, 역사연구실_연구")

            for (label, database, user, schema_file), password in zip(TEAMS, passwords):
                cursor.execute(
                    "CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s",
                    (user, ACCOUNT_HOST, password),
                )
                cursor.execute(  # 이미 있던 계정이어도 방금 입력한 비밀번호로 맞춘다
                    "ALTER USER %s@%s IDENTIFIED BY %s", (user, ACCOUNT_HOST, password)
                )
                print(f"{label} 계정 준비: {user}")

                cursor.execute(f"USE `{database}`")
                for statement in statements(schema_file):
                    cursor.execute(statement)
                print(f"{label} 테이블 생성 완료")

            for statement in statements("900_local_grants.sql"):
                cursor.execute(statement)
            print("최소 권한 부여 완료")
    except (pymysql.MySQLError, OSError) as error:
        # 오류 원문에 계정·주소가 담길 수 있어 종류와 번호만 출력한다.
        code = error.args[0] if error.args and isinstance(error.args[0], int) else "-"
        print(f"실패: {type(error).__name__} (코드 {code})")
        return 1

    print(
        "성공. 다음: .env 에 두 비밀번호를 입력한 뒤 python -m scripts.check_db 를 실행하세요."
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n중단했습니다.")
        sys.exit(1)
