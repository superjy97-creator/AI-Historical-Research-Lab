"""scripts/cloud_pw.py 시험: 비밀번호 형식, 해시, SQL, 값을 남기는 코드가 없는지."""

import ast
import inspect
import string
from unittest.mock import MagicMock

import pytest

from scripts import cloud_pw


# 길이와 글자 종류가 SQL·.env 에서 그대로 해석되는 범위인지 본다
def test_비밀번호는_32자리_영문숫자이고_매번_다르다():
    values = {cloud_pw.make_password() for _ in range(20)}
    assert len(values) == 20
    allowed = set(string.ascii_letters + string.digits)
    assert all(len(v) == 32 and set(v) <= allowed for v in values)


# 널리 알려진 값으로 MariaDB PASSWORD() 형식과 같은지 확인한다
def test_해시는_mysql_native_password_형식이다():
    assert (
        cloud_pw.native_hash("password") == "*2470C0C06DEE42FD1618BB99005ADCA2EC9D1E19"
    )


def test_SQL에는_원문_대신_해시가_들어가고_TLS_필수를_유지한다():
    password = cloud_pw.make_password()
    sql = cloud_pw.alter_sql("ahrl_dev_user", password)
    assert password not in sql
    assert cloud_pw.native_hash(password) in sql
    assert "IDENTIFIED VIA mysql_native_password" in sql
    assert sql.endswith("REQUIRE SSL;")
    assert "GRANT" not in sql and "REVOKE" not in sql


# 파일 저장·출력·기록·외부 실행에 쓰이는 호출과 모듈이 없어야 값이 남지 않는다
def test_값을_남기는_코드가_없다():
    tree = ast.parse(inspect.getsource(cloud_pw))
    modules = {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    modules |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert modules == {"ctypes", "hashlib", "secrets", "string", "tkinter"}
    names = {
        n.func.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert not names & {"open", "print", "exec", "eval"}


# Windows 호출을 가짜로 바꿔 실패했을 때 메모리 해제와 클립보드 닫기를 확인한다
@pytest.mark.parametrize("failing", ["SetClipboardData", "EmptyClipboard"])
def test_클립보드_실패는_오류를_내고_정리한다(monkeypatch, failing):
    dll = MagicMock()
    getattr(dll, failing).return_value = 0
    monkeypatch.setattr(cloud_pw.ctypes, "WinDLL", lambda *a, **k: dll, raising=False)
    monkeypatch.setattr(cloud_pw.ctypes, "memmove", lambda *a: None)
    with pytest.raises(OSError):
        cloud_pw.set_clipboard(1, "dummy")
    dll.CloseClipboard.assert_called_once()
    if failing == "SetClipboardData":
        dll.GlobalFree.assert_called_once()
    else:
        dll.SetClipboardData.assert_not_called()
