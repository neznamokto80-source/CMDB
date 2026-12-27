"""TOTP (RFC 6238) для двухфакторной аутентификации.

Без внешних зависимостей: только стандартная библиотека.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time

#: Шаг и длина кода по RFC 6238.
STEP = 30
DIGITS = 6
WINDOW = 1


def generate_secret(num_bytes: int = 20) -> str:
    """Случайный секрет в base32 (без паддинга)."""
    return base64.b32encode(secrets.token_bytes(num_bytes)).decode("ascii").rstrip("=")


def _key(secret: str) -> bytes:
    text = str(secret or "").strip().replace(" ", "").upper()
    # Дополняем до кратности 8.
    padding = "=" * ((8 - len(text) % 8) % 8)
    return base64.b32decode(text + padding)


def totp_code(secret: str, timestamp: int | None = None,
              step: int = STEP, digits: int = DIGITS) -> str:
    """Возвращает код TOTP для момента времени."""
    if timestamp is None:
        timestamp = int(time.time())
    counter = int(timestamp // step)
    key = _key(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).rjust(digits, "0")


def verify_totp(secret: str, code: str, timestamp: int | None = None,
                window: int = WINDOW, step: int = STEP,
                digits: int = DIGITS) -> bool:
    """Проверяет код с окном ±window шагов."""
    text = str(code or "").strip()
    if not text.isdigit() or len(text) != digits:
        return False
    if timestamp is None:
        timestamp = int(time.time())
    for delta in range(-window, window + 1):
        if hmac.compare_digest(
            totp_code(secret, timestamp + delta * step, step, digits), text
        ):
            return True
    return False


def otpauth_url(secret: str, login: str, issuer: str = "CMDB") -> str:
    """URL для QR-кода."""
    from urllib.parse import quote

    label = quote(f"{issuer}:{login}", safe="")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}"
        f"&period={STEP}"
    )


__all__ = ["STEP", "DIGITS", "WINDOW", "generate_secret", "totp_code",
           "verify_totp", "otpauth_url"]
