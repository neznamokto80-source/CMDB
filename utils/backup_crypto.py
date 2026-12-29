"""
Переносимое шифрование копий базы: AES-256-GCM с ключом из файла или окружения.

DPAPI привязан к учётной записи Windows: копию нельзя расшифровать на другой
машине или в контейнере. Поэтому по умолчанию копия шифруется AES-256-GCM
ключом из файла рядом с базой (или из переменной `CMDB_BACKUP_KEY`).

Формат файла: `CMDBBAK1` + 12 байт nonce + шифротекст с тегом GCM.
Ключ: 32 байта в base64 или hex. Строка другой длины превращается в ключ
через SHA-256 — так можно задать парольную фразу в переменной окружения.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger(__name__)

#: Метка формата: отличает наш файл от обычного zip.
MAGIC = b"CMDBBAK1"
#: Длина ключа AES-256.
KEY_BYTES = 32
#: Длина nonce для GCM.
NONCE_BYTES = 12
#: Переменная окружения с ключом.
KEY_ENV = "CMDB_BACKUP_KEY"
#: Имя файла ключа по умолчанию рядом с базой.
KEY_FILE = "backup.key"


class BackupCryptoError(RuntimeError):
    """Шифрование или расшифровка копии не удались."""


def _decode_key(text: str) -> bytes:
    """Ключ из base64, hex или парольной фразы."""
    value = str(text or "").strip()
    if not value:
        raise BackupCryptoError("Пустой ключ шифрования копий")
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            raw = decoder(value + "=" * (-len(value) % 4))
        except (ValueError, TypeError):
            continue
        if len(raw) == KEY_BYTES:
            return raw
    try:
        raw = bytes.fromhex(value)
    except ValueError:
        raw = b""
    if len(raw) == KEY_BYTES:
        return raw
    # Парольная фраза: ключ детерминированный, но не короче 32 байт.
    return hashlib.sha256(value.encode("utf-8")).digest()


def load_key(path: Path | None = None, environ: dict | None = None) -> bytes:
    """Ключ из окружения или файла. Файла нет — ключ создаётся с правами 600."""
    env = os.environ if environ is None else environ
    from_env = str(env.get(KEY_ENV) or "").strip()
    if from_env:
        return _decode_key(from_env)
    target = Path(path) if path else Path(KEY_FILE)
    try:
        saved = target.read_text(encoding="utf-8").strip()
    except OSError:
        saved = ""
    if saved:
        logger.warning(
            "Переменная CMDB_BACKUP_KEY не задана: ключ копий прочитан из "
            "файла %s. Задайте ключ в окружении.",
            target,
        )
        return _decode_key(saved)
    key = secrets.token_bytes(KEY_BYTES)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(base64.b64encode(key).decode("ascii") + "\n",
                      encoding="utf-8")
    logger.warning(
        "Переменная CMDB_BACKUP_KEY не задана: создан новый ключ копий "
        "в файле %s.",
        target,
    )
    try:
        os.chmod(target, 0o600)
    except OSError:  # pragma: no cover - Windows: права задаёт папка
        pass
    return key


def encrypt(data: bytes, key: bytes) -> bytes:
    """Шифрует данные AES-256-GCM."""
    nonce = secrets.token_bytes(NONCE_BYTES)
    return MAGIC + nonce + AESGCM(bytes(key)).encrypt(nonce, bytes(data), MAGIC)


def decrypt(data: bytes, key: bytes) -> bytes:
    """Расшифровывает данные, зашифрованные `encrypt`."""
    raw = bytes(data or b"")
    if not raw.startswith(MAGIC):
        raise BackupCryptoError("Файл не является зашифрованной копией CMDB")
    nonce = raw[len(MAGIC):len(MAGIC) + NONCE_BYTES]
    body = raw[len(MAGIC) + NONCE_BYTES:]
    try:
        return AESGCM(bytes(key)).decrypt(nonce, body, MAGIC)
    except Exception as exc:  # noqa: BLE001 - причина важнее типа
        raise BackupCryptoError(
            "Копия не расшифрована: неверный ключ или файл повреждён"
        ) from exc


def is_encrypted(data: bytes) -> bool:
    """Похож ли файл на нашу зашифрованную копию."""
    return bytes(data or b"").startswith(MAGIC)


__all__ = [
    "BackupCryptoError",
    "KEY_BYTES",
    "KEY_ENV",
    "KEY_FILE",
    "MAGIC",
    "decrypt",
    "encrypt",
    "is_encrypted",
    "load_key",
]
