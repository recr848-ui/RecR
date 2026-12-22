"""Windowsのログイン時にRecRを起動する設定（スタートアップ登録）

「ログイン時に起動するアプリ」の一覧（HKCU の Run キー）に RecR.exe を登録・削除する。
管理者権限は不要で、登録したものは Windows の「設定 → アプリ → スタートアップ」にも出る。

- exe で動いているときだけ使える（Python で動かしているときは登録しない）
- ログイン時はウィンドウを出さずタスクトレイに入れておくため、TRAY_ARG を付けて登録する
- exe を移動しても動き続けるよう、起動のたびに今の exe の場所で登録し直す（sync）
"""

import logging
import sys

logger = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "RecR"
# この引数付きで起動したら、ウィンドウを出さずにタスクトレイに入れておく
TRAY_ARG = "--tray"


def is_supported():
    """ログイン時起動を設定できるか（Windows上のexeで動いているときだけ）"""
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def launch_command(executable=None):
    """Runキーに登録するコマンド（exeのパスを引用符で囲み、トレイ起動の引数を付ける）"""
    return f'"{executable or sys.executable}" {TRAY_ARG}'


def read_registered():
    """登録されているコマンド。無ければ None"""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return value
    except FileNotFoundError:
        return None


def register(command):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command)


def unregister():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
    except FileNotFoundError:
        pass


def sync(enabled):
    """設定に合わせて登録・削除する。変えたら True、変える必要がなければ False

    exeで動いていなければ何もしない（False）。レジストリの読み書きに失敗したら OSError
    """
    if not is_supported():
        return False
    current = read_registered()
    if enabled:
        command = launch_command()
        if current == command:
            return False
        register(command)
        logger.info(f"ログイン時に起動するよう登録しました: {command}")
        return True
    if current is None:
        return False
    unregister()
    logger.info("ログイン時の起動の登録を削除しました")
    return True
