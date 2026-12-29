"""Windows標準の暗号機能（CNG, bcrypt.dll）による AES-CBC の復号

らじる★らじるのライブ配信のセグメント（AES-128）を復号する。このためだけに
依存ライブラリを増やさないよう、OSの機能を呼び出す。
"""

import ctypes
from ctypes import wintypes

_BLOCK_SIZE = 16
_BCRYPT_BLOCK_PADDING = 0x00000001


def _load_bcrypt():
    bcrypt = ctypes.WinDLL("bcrypt")
    handle = ctypes.c_void_p
    ulong = wintypes.ULONG
    signatures = {
        "BCryptOpenAlgorithmProvider": [ctypes.POINTER(handle), wintypes.LPCWSTR, wintypes.LPCWSTR, ulong],
        "BCryptSetProperty": [handle, wintypes.LPCWSTR, ctypes.c_void_p, ulong, ulong],
        "BCryptGenerateSymmetricKey": [
            handle, ctypes.POINTER(handle), ctypes.c_void_p, ulong, ctypes.c_char_p, ulong, ulong],
        "BCryptDecrypt": [
            handle, ctypes.c_char_p, ulong, ctypes.c_void_p, ctypes.c_void_p, ulong,
            ctypes.c_void_p, ulong, ctypes.POINTER(ulong), ulong],
        "BCryptDestroyKey": [handle],
        "BCryptCloseAlgorithmProvider": [handle, ulong],
    }
    for name, argtypes in signatures.items():
        function = getattr(bcrypt, name)
        function.argtypes = argtypes
        function.restype = ctypes.c_long
    return bcrypt


def _check(status):
    if status != 0:
        raise ValueError(f"復号に失敗しました (0x{status & 0xffffffff:08x})")


def decrypt(key, iv, data):
    """AES-CBC（PKCS7パディング）で暗号化された data を復号する

    Raises:
        ValueError: 鍵・IV・データの長さが正しくない、またはパディングが壊れている（鍵違い等）
    """
    if len(key) not in (16, 24, 32) or len(iv) != _BLOCK_SIZE or not data or len(data) % _BLOCK_SIZE:
        raise ValueError("復号する鍵・IV・データの長さが正しくありません")

    bcrypt = _load_bcrypt()
    algorithm = ctypes.c_void_p()
    key_handle = ctypes.c_void_p()
    _check(bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(algorithm), "AES", None, 0))
    try:
        mode = ctypes.create_unicode_buffer("ChainingModeCBC")
        _check(bcrypt.BCryptSetProperty(algorithm, "ChainingMode", mode, ctypes.sizeof(mode), 0))
        _check(bcrypt.BCryptGenerateSymmetricKey(
            algorithm, ctypes.byref(key_handle), None, 0, key, len(key), 0))
        try:
            iv_buffer = ctypes.create_string_buffer(iv, _BLOCK_SIZE)  # 呼び出しで書き換えられる
            output = ctypes.create_string_buffer(len(data))
            written = wintypes.ULONG()
            _check(bcrypt.BCryptDecrypt(
                key_handle, data, len(data), None, iv_buffer, _BLOCK_SIZE,
                output, len(data), ctypes.byref(written), _BCRYPT_BLOCK_PADDING))
            return output.raw[:written.value]
        finally:
            bcrypt.BCryptDestroyKey(key_handle)
    finally:
        bcrypt.BCryptCloseAlgorithmProvider(algorithm, 0)
