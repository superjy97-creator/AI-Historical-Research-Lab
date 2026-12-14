"""[관리자용 · Windows] Layerbase 앱 계정의 비밀번호를 바꿀 때 쓰는 도우미.

실행(사용자가 직접): .venv\\Scripts\\python.exe -m scripts.cloud_pw
- 팀마다 32자리 무작위 비밀번호를 만들고, DBeaver에서 실행할 ALTER USER 문(해시 방식)과
  .env 에 넣을 비밀번호를 버튼으로 복사한다. DB에는 접속하지 않는다.
- 값은 화면·터미널·파일에 쓰지 않는다. 클립보드 기록(Win+V)·클라우드 동기화 제외를 표시해 복사한다.
- 창을 닫으면 값은 사라진다. .env 입력까지 끝낼 때까지 닫지 않는다.
"""

# [흐름] 무작위 값 생성 -> (버튼) 해시 SQL 또는 비밀번호를 클립보드에 복사 -> 창을 닫을 때 클립보드 비우기
# [이유] SQL 에는 원문 대신 해시를 넣어 DB 도구의 기록에 비밀번호가 남지 않게 한다
import ctypes
import hashlib
import secrets
import string
import tkinter
from ctypes import wintypes

LENGTH = 32
ACCOUNTS = (
    ("개발팀", "ahrl_dev_user", "CLOUD_DEV_DB_PASSWORD"),
    ("연구팀", "ahrl_research_user", "CLOUD_RESEARCH_DB_PASSWORD"),
)
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
# Windows 가 정한 이름의 표시. 붙어 있으면 클립보드 기록·클라우드 동기화·감시 프로그램이 내용을 다루지 않는다
EXCLUDE_FORMATS = (
    "ExcludeClipboardContentFromMonitorProcessing",
    "CanIncludeInClipboardHistory",
    "CanUploadToCloudClipboard",
)


def make_password() -> str:
    """영문·숫자 32자리. 따옴표·# 같은 글자가 없어 SQL과 .env 에서 그대로 해석된다."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(LENGTH))


def native_hash(password: str) -> str:
    """mysql_native_password 해시(MariaDB PASSWORD() 결과와 같은 형식)."""
    # SHA1 은 이 인증 방식이 정한 알고리즘이라 다른 것으로 바꿀 수 없다
    inner = hashlib.sha1(password.encode()).digest()  # noqa: S324
    return "*" + hashlib.sha1(inner).hexdigest().upper()  # noqa: S324


def alter_sql(user: str, password: str) -> str:
    """비밀번호만 바꾸고 인증 방식과 TLS 필수 조건을 다시 적는다. 권한은 바뀌지 않는다."""
    return (
        f"ALTER USER '{user}'@'%' IDENTIFIED VIA mysql_native_password "
        f"USING '{native_hash(password)}' REQUIRE SSL;"
    )


# tkinter 의 복사는 기록 제외 표시를 붙일 수 없어 Windows API 를 직접 부른다
def set_clipboard(hwnd: int, text: str) -> None:
    """클립보드를 비우고, text 가 있으면 기록 제외 표시와 함께 넣는다."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    def put(fmt: int, data: bytes) -> None:
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        pointer = kernel32.GlobalLock(handle) if handle else None
        if pointer:
            ctypes.memmove(pointer, data, len(data))
            kernel32.GlobalUnlock(handle)
            if user32.SetClipboardData(fmt, handle):
                return  # 성공하면 메모리는 Windows 소유가 된다
        # 넘기지 못한 메모리는 직접 해제한다(비밀값이 메모리에 남지 않게)
        if handle:
            kernel32.GlobalFree(handle)
        raise OSError("클립보드에 넣지 못했습니다")

    if not user32.OpenClipboard(hwnd):
        raise OSError("다른 프로그램이 클립보드를 쓰는 중입니다. 잠시 뒤 다시 누르세요")
    try:
        if not user32.EmptyClipboard():
            raise OSError("클립보드를 비우지 못했습니다. 다시 누르세요")
        if text:
            # 제외 표시를 먼저 넣어, 표시 없이 비밀값만 올라가는 순간을 만들지 않는다
            for name in EXCLUDE_FORMATS:
                fmt = user32.RegisterClipboardFormatW(name)
                if not fmt:
                    raise OSError("클립보드 제외 표시를 만들지 못했습니다")
                put(fmt, bytes(4))
            put(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))
    finally:
        user32.CloseClipboard()


def main() -> None:
    window = tkinter.Tk()
    window.title("클라우드 새 비밀번호 (값은 표시하지 않음)")
    window.attributes("-topmost", True)
    window.update()  # 클립보드 소유 창 번호가 생긴 뒤에 쓴다
    status = tkinter.StringVar(
        value="DBeaver에서 SQL 실행 → .env 에 비밀번호 붙여넣기까지 끝낸 뒤 닫으세요."
    )

    def copy(text: str, what: str) -> bool:
        try:
            set_clipboard(window.winfo_id(), text)
        except OSError as error:  # 메시지에는 비밀값이 없다
            status.set(str(error))
            return False
        status.set(f"복사됨: {what}")
        return True

    for row, (team, user, env_name) in enumerate(ACCOUNTS):
        password = make_password()
        tkinter.Label(window, text=team).grid(row=row, column=0, padx=8, pady=8)
        tkinter.Button(
            window,
            text="DBeaver용 SQL 복사",
            command=lambda u=user, p=password, t=team: copy(
                alter_sql(u, p), t + " SQL"
            ),
        ).grid(row=row, column=1, padx=4)
        tkinter.Button(
            window,
            text=f".env용 비밀번호 복사 ({env_name})",
            command=lambda p=password, n=env_name: copy(p, n),
        ).grid(row=row, column=2, padx=8)

    def close() -> None:
        # 비우지 못하면 비밀값이 클립보드에 남으므로 창을 닫지 않고 다시 누르게 한다
        if copy("", "클립보드 비움"):
            window.destroy()

    tkinter.Label(window, textvariable=status).grid(row=2, column=0, columnspan=3)
    tkinter.Button(window, text="모두 끝남(클립보드 비우고 닫기)", command=close).grid(
        row=3, column=0, columnspan=3, pady=8
    )
    window.protocol("WM_DELETE_WINDOW", close)
    window.mainloop()


if __name__ == "__main__":
    main()
