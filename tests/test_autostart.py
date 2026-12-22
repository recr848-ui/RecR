"""ログイン時起動（スタートアップ登録）の登録・削除の判断"""

import sys

import pytest

from utils import autostart


@pytest.fixture
def registry(monkeypatch):
    """レジストリの代わりに辞書を使う。exeで動いている扱いにする"""
    store = {}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", r"C:\Apps\RecR\RecR.exe")
    monkeypatch.setattr(autostart, "read_registered", lambda: store.get("RecR"))
    monkeypatch.setattr(autostart, "register", lambda command: store.__setitem__("RecR", command))
    monkeypatch.setattr(autostart, "unregister", lambda: store.pop("RecR", None))
    return store


def test_enabling_registers_exe_with_tray_argument(registry):
    assert autostart.sync(True) is True
    assert registry["RecR"] == r'"C:\Apps\RecR\RecR.exe" --tray'
    # 同じ内容なら書き直さない
    assert autostart.sync(True) is False


def test_moved_exe_is_registered_again_at_new_place(registry, monkeypatch):
    registry["RecR"] = r'"C:\Old\RecR.exe" --tray'
    assert autostart.sync(True) is True
    assert registry["RecR"] == r'"C:\Apps\RecR\RecR.exe" --tray'


def test_disabling_removes_registration(registry):
    registry["RecR"] = r'"C:\Apps\RecR\RecR.exe" --tray'
    assert autostart.sync(False) is True
    assert "RecR" not in registry
    assert autostart.sync(False) is False


def test_python_run_never_touches_registry(registry, monkeypatch):
    monkeypatch.setattr(sys, "frozen", False)
    assert autostart.is_supported() is False
    assert autostart.sync(True) is False
    assert registry == {}
