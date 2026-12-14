"""
Шифрование данных ключом Windows (DPAPI).

Копии базы содержат персональные данные, поэтому архив шифруется. Отдельный
ключ не нужен: Windows хранит его в профиле пользователя. Библиотек нет —
только `ctypes` и системный вызов `CryptProtectData`.

Ограничение: расшифровать архив может тот же пользователь на том же
компьютере. Для переноса копии на другой компьютер её надо расшифровать
здесь и зашифровать заново.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

#: Дополнительная случайность в ключе: один и тот же файл шифруется по-разному.
CRYPTPROTECT_UI_FORBIDDEN = 0x1


class DpapiError(RuntimeError):
    """Шифрование или расшифровка не удались."""


class _Blob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def available() -> bool:
    """Есть ли DPAPI: только Windows."""
    return sys.platform == "win32"


def _blob(data: bytes) -> _Blob:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def _call(function, data: bytes) -> bytes:
    source = _blob(data)
    target = _Blob()
    ok = function(
        ctypes.byref(source), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(target),
    )
    if not ok:
        raise DpapiError(
            f"Системный вызов Windows не выполнен (код {ctypes.get_last_error()})"
        )
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(target.pbData)


def protect(data: bytes) -> bytes:
    """Шифрует данные ключом текущего пользователя Windows."""
    if not available():
        raise DpapiError("Шифрование DPAPI доступно только в Windows")
    return _call(ctypes.windll.crypt32.CryptProtectData, bytes(data))


def unprotect(data: bytes) -> bytes:
    """Расшифровывает данные, зашифрованные `protect`."""
    if not available():
        raise DpapiError("Расшифровка DPAPI доступна только в Windows")
    return _call(ctypes.windll.crypt32.CryptUnprotectData, bytes(data))


__all__ = ["DpapiError", "available", "protect", "unprotect"]
