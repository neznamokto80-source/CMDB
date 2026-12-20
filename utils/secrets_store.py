"""
Защищённое хранение пароля внешней СУБД и очистка текста от секретов.

Где лежит пароль:
  * Windows — в `config.json` ссылка `dpapi:<base64>`; сам пароль зашифрован
    ключом пользователя Windows (utils/dpapi.py);
  * Linux — файл `~/.config/cmdb/db_password` с правами 600, ссылка `file:...`;
    если установлен и доступен keyring — по желанию `keyring:cmdb`;
  * переменная окружения `CMDB_DB_PASSWORD` — ссылка `env:CMDB_DB_PASSWORD`.

В `config.json` хранится только `database.password_ref`. Старый открытый
`database.password` ещё читается для совместимости, но при запуске программа
предупреждает о нём и предлагает перенести пароль в хранилище.

Пароль никогда не пишется в журнал и audit_log: для текста ошибок есть
`sanitize()`.
"""
from __future__ import annotations

import base64
import getpass
import importlib
import logging
import os
import re
import sys
from pathlib import Path
from typing import Mapping
from urllib.parse import quote, urlsplit, urlunsplit

from utils import dpapi

#: Переменная окружения с паролем (запасной вариант и приоритетный).
ENV_VAR = "CMDB_DB_PASSWORD"
#: Ссылка на переменную окружения для config.json.
REF_ENV = f"env:{ENV_VAR}"
#: Предупреждение об открытом пароле в config.json.
PLAINTEXT_WARNING = (
    "Пароль в config.json — небезопасно. "
    "Перенесите его в защищённое хранилище."
)
#: Имя службы keyring (необязательный вариант для Linux).
KEYRING_SERVICE = "cmdb"


class SecretStoreError(RuntimeError):
    """Не удалось сохранить или прочитать пароль."""


def default_password_file() -> Path:
    """Файл пароля на Linux: ~/.config/cmdb/db_password."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "cmdb" / "db_password"


def _write_private(path: Path, text: str) -> None:
    """Пишет файл с правами только для владельца (600)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(str(path), flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _keyring_module():
    """Модуль keyring или None, если он не установлен/недоступен."""
    try:
        module = importlib.import_module("keyring")
        backend = module.get_keyring()
        if backend is None:
            return None
        return module
    except Exception:  # noqa: BLE001 - keyring необязателен
        return None


def store_password(password: str, *, prefer: str | None = None) -> str:
    """Сохраняет пароль и возвращает ссылку для config.json."""
    value = str(password or "")
    if not value:
        raise SecretStoreError("Пустой пароль не сохраняется")
    if sys.platform == "win32" and dpapi.available():
        try:
            token = base64.b64encode(dpapi.protect(value.encode("utf-8"))).decode("ascii")
        except Exception as exc:  # noqa: BLE001 - ошибка DPAPI
            raise SecretStoreError(f"Не удалось защитить пароль: {exc}") from exc
        return f"dpapi:{token}"
    mode = str(prefer or os.environ.get("CMDB_DB_PASSWORD_STORE") or "").lower()
    if mode == "keyring" or prefer == "keyring":
        keyring = _keyring_module()
        if keyring is not None:
            try:
                keyring.set_password(KEYRING_SERVICE, getpass.getuser(), value)
                return f"keyring:{KEYRING_SERVICE}"
            except Exception:  # noqa: BLE001 - keyring не сработал, пишем файл
                pass
    path = default_password_file()
    try:
        _write_private(path, value)
    except OSError as exc:
        raise SecretStoreError(f"Не удалось сохранить файл пароля: {exc}") from exc
    return f"file:{path}"


def read_password_ref(ref: str, environ: Mapping | None = None) -> str:
    """Читает пароль по ссылке password_ref. Ошибка — пустая строка."""
    text = str(ref or "").strip()
    if not text:
        return ""
    env = os.environ if environ is None else environ
    kind, _, payload = text.partition(":")
    kind = kind.lower()
    if kind == "env":
        return str(env.get(payload or ENV_VAR) or "")
    if kind == "dpapi":
        if not payload or not dpapi.available():
            return ""
        try:
            raw = base64.b64decode(payload.encode("ascii"))
            return dpapi.unprotect(raw).decode("utf-8")
        except Exception:  # noqa: BLE001 - чужой ключ/повреждение
            return ""
    if kind == "file":
        path = Path(payload).expanduser()
        try:
            return path.read_text(encoding="utf-8").rstrip("\r\n")
        except OSError:
            return ""
    if kind == "keyring":
        keyring = _keyring_module()
        if keyring is None:
            return ""
        try:
            return keyring.get_password(payload or KEYRING_SERVICE,
                                        getpass.getuser()) or ""
        except Exception:  # noqa: BLE001
            return ""
    return ""


def resolve_password(section: Mapping | None = None,
                     environ: Mapping | None = None) -> str:
    """Пароль СУБД по приоритету: password_ref, env, старый открытый пароль."""
    data = dict(section or {})
    env = os.environ if environ is None else environ
    stored = read_password_ref(str(data.get("password_ref") or ""), env)
    if stored:
        return stored
    env_value = str(env.get(ENV_VAR) or "")
    if env_value:
        return env_value
    return str(data.get("password") or "")


def has_plaintext(section: Mapping | None) -> bool:
    """Есть ли в разделе database открытый пароль."""
    return bool(str(dict(section or {}).get("password") or ""))


def _database_section(config) -> Mapping:
    if hasattr(config, "section"):
        return config.section("database")
    if isinstance(config, Mapping):
        inner = config.get("database")
        if isinstance(inner, Mapping):
            return inner
        return config
    return {}


def move_plaintext_password(config, *, save: bool = True) -> str:
    """Переносит открытый пароль в хранилище и убирает из config.json."""
    section = _database_section(config)
    password = str(section.get("password") or "")
    if not password:
        return str(section.get("password_ref") or "")
    ref = store_password(password)
    config.set("database", "password_ref", ref)
    config.set("database", "password", "")
    if save:
        config.save()
    return ref


def log_plaintext_warning(config, logger: logging.Logger) -> bool:
    """Пишет предупреждение в журнал, если пароль лежит открытым текстом."""
    if not has_plaintext(_database_section(config)):
        return False
    logger.warning(
        "%s Кнопка/диалог переноса доступны при запуске и в настройках.",
        PLAINTEXT_WARNING,
    )
    return True


# --------------------------------------------------------------------------- #
#  Санитизация текста
# --------------------------------------------------------------------------- #
_URL_PASSWORD = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:)([^@\s/]+)(@)"
)
_USERINFO_PASSWORD = re.compile(r"(?<![\w:/])([A-Za-z0-9_.+-]+:)([^@\s/]+)(@)")
_KV_PASSWORD = re.compile(
    r"(?i)(\b(?:password|pwd|passwd)\s*=\s*)(\{?)([^;}\s\"']+)(\}?)"
)
_JSON_PASSWORD = re.compile(
    r"(?i)([\"']?(?:password|pwd|passwd)[\"']?\s*[:=]\s*[\"']?)([^\"';,\s}]+)"
)


def sanitize(text, secrets: list[str] | tuple[str, ...] = ()) -> str:
    """Заменяет пароли и строки подключения с паролем на ***."""
    value = "" if text is None else str(text)
    for secret in sorted(
        (str(item) for item in (secrets or ()) if str(item)),
        key=len,
        reverse=True,
    ):
        value = value.replace(secret, "***")
    value = _URL_PASSWORD.sub(r"\1***\3", value)
    value = _USERINFO_PASSWORD.sub(r"\1***\3", value)
    value = _KV_PASSWORD.sub(lambda m: m.group(1) + m.group(2) + "***" + m.group(4),
                             value)
    value = _JSON_PASSWORD.sub(lambda m: m.group(1) + "***", value)
    return value


def dsn_has_password(dsn: str, engine: str = "") -> bool:
    """Есть ли пароль внутри готовой строки подключения dsn."""
    text = str(dsn or "")
    if not text.strip():
        return False
    if re.search(r"(?i)(?:^|[;\s])(?:password|pwd)\s*=\s*\S+", text):
        return True
    if "://" in text:
        try:
            if urlsplit(text).password:
                return True
        except ValueError:
            pass
        if _URL_PASSWORD.search(text):
            return True
    if engine.lower() == "oracle" and re.match(r"^[^/@\s]+/[^/@\s]+@", text):
        return True
    return False


def apply_password_to_dsn(dsn: str, password: str, engine: str = "") -> str:
    """Подставляет пароль в dsn, если его там ещё нет.

    Пароль внутри dsn важнее переданного: строка с паролем не меняется.
    URI получает процентно-экранированный пароль, строка ключ=значение —
    экранированное значение. Если вставить пароль нельзя, возвращается
    исходная строка.
    """
    text = str(dsn or "")
    value = str(password or "")
    name = str(engine or "").lower()
    if not text.strip() or not value or dsn_has_password(text, name):
        return text
    if "://" in text:
        parts = urlsplit(text)
        if not parts.username or not parts.hostname:
            return text
        host = parts.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = f"{quote(parts.username, safe='')}:{quote(value, safe='')}@{host}"
        if parts.port:
            netloc += f":{parts.port}"
        return urlunsplit((parts.scheme, netloc, parts.path,
                           parts.query, parts.fragment))
    if name == "mssql":
        escaped = value.replace("}", "}}")
        sep = "" if text.rstrip().endswith(";") else ";"
        return f"{text}{sep}PWD={{{escaped}}}"
    if name == "postgresql":
        escaped = value.replace("\\", "\\\\").replace("'", "\\'")
        return f"{text} password='{escaped}'"
    return text


__all__ = [
    "ENV_VAR",
    "KEYRING_SERVICE",
    "PLAINTEXT_WARNING",
    "REF_ENV",
    "SecretStoreError",
    "apply_password_to_dsn",
    "default_password_file",
    "dsn_has_password",
    "has_plaintext",
    "log_plaintext_warning",
    "move_plaintext_password",
    "read_password_ref",
    "resolve_password",
    "sanitize",
    "store_password",
]
