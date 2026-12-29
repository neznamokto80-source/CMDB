"""
Хранилище веб-версии: тот же файл базы, что у приложения.

Веб-версия не заводит своих таблиц. Она открывает базу приложения
(`data/cmdb.db` из `config.json`) и работает с его таблицами: техника,
пользователи, рабочие места, история версий, журнал. Учёта два не будет:
это одна и та же база.

Другой файл задаётся переменной `CMDB_WEB_DB` (например, для проверки).
"""
from __future__ import annotations

import os
from pathlib import Path

from db.connection import Database, ensure_database
from services.auth_service import AuthService
from utils.config import load_config

#: Путь к базе по умолчанию: тот же, что у приложения.
DEFAULT_RELATIVE_PATH = Path("data") / "cmdb.db"

def database_path(path: str | Path | None = None) -> Path:
    """Путь к файлу базы приложения.

    Порядок: аргумент → `CMDB_WEB_DB` → путь из `config.json` → `data/cmdb.db`.
    Префикс `sqlite:///` принимается для совместимости.
    """
    if path is not None:
        return Path(path)
    raw = str(os.environ.get("CMDB_WEB_DB") or "").strip()
    if raw:
        if raw.startswith("sqlite:///"):
            raw = raw[len("sqlite:///"):]
        elif raw.startswith("sqlite://"):
            raw = raw[len("sqlite://"):]
        return Path(raw)
    try:
        return load_config().db_path
    except Exception:  # noqa: BLE001 - без конфига берём путь по умолчанию
        from utils.paths import data_dir

        return data_dir() / DEFAULT_RELATIVE_PATH


def open_database(path: str | Path | None = None) -> Database:
    """Готовит базу приложения и открывает её для веб-версии.

    Если схемы нет или она старая, её создаёт и обновляет тот же код, что и
    в приложении. Поэтому веб-версия видит те же данные и ту же историю.
    Движок берётся из config.json (database.engine): sqlite, postgresql,
    mssql или oracle. Явный путь или CMDB_WEB_DB всегда означают SQLite.
    """
    explicit = path is not None or bool(str(os.environ.get("CMDB_WEB_DB") or "").strip())
    if not explicit:
        try:
            cfg = load_config()
        except Exception:  # noqa: BLE001 - без конфига остаётся SQLite
            cfg = None
        if cfg is not None and cfg.db_is_external:
            ensure_database(
                cfg.db_path,
                timeout=cfg.timeout,
                engine=cfg.db_engine,
                settings=cfg.db_settings,
            )
            return Database(
                cfg.db_path,
                timeout=cfg.timeout,
                retries=5,
                engine=cfg.db_engine,
                settings=cfg.db_settings,
            )
    db_path = database_path(path)
    ensure_database(db_path)
    return Database(
        db_path,
        timeout=10.0,
        journal_mode="WAL",
        busy_timeout_ms=10_000,
        retries=5,
    )


def ensure_admin(database: Database) -> bool:
    """Создаёт первую учётную запись `admin`, если записей нет.

    Пароль берётся из переменной окружения CMDB_ADMIN_PASSWORD. Учётные
    записи общие с приложением: вход в браузере и в программе — один и тот
    же логин.
    """
    return AuthService(database).ensure_bootstrap()


__all__ = [
    "database_path",
    "open_database",
    "ensure_admin",
]
