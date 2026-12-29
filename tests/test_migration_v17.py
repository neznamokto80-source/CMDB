"""Миграция схемы до версии 17: сеансы, блокировка, журнал входов.

Проверяется обновление базы версии 16: таблицы и поля появляются, данные
остаются на месте, копия базы делается до миграции. Старые копии хранятся
в числе пяти.
"""
from __future__ import annotations

import secrets
import sqlite3

from db.connection import Database, backup_before_migration, ensure_database
from db.migrations import SCHEMA_VERSION
from services.auth_service import LEGACY_ITERATIONS, hash_password

NEW_TABLES = ("web_sessions", "login_attempts", "auth_events",
              "password_history")
NEW_COLUMNS = ("must_change_password", "password_changed_at", "failed_count",
               "locked_until", "password_algo", "password_iterations")
PASSWORD = "Str-" + secrets.token_hex(8) + "!aA1"


def _downgrade_to_v16(path) -> None:
    """Приводит базу к виду версии 16: без таблиц и полей безопасности."""
    conn = sqlite3.connect(path)
    for view in ("tickets", "ticket_devices"):
        conn.execute(f"DROP VIEW IF EXISTS {view}")
    for table in NEW_TABLES:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.executescript(
        """
        CREATE TABLE app_users_old AS
            SELECT id, login, full_name, department, role, password_hash,
                   password_salt, is_active, created_at, last_login
            FROM app_users;
        DROP TABLE app_users;
        ALTER TABLE app_users_old RENAME TO app_users;
        """
    )
    conn.execute("DELETE FROM schema_version WHERE version >= 17")
    conn.commit()
    conn.close()


def test_migration_from_v16_keeps_data(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    database = Database(path)
    digest, salt = hash_password(PASSWORD, iterations=LEGACY_ITERATIONS)
    database.execute(
        "INSERT INTO app_users(login, role, password_hash, password_salt,"
        " is_active, created_at) VALUES ('ivan','editor',?,?,1,?)",
        (digest, salt, "2026-01-01T00:00:00.000000Z"),
    )
    database.close()

    _downgrade_to_v16(path)
    ensure_database(path)

    database = Database(path)
    try:
        assert SCHEMA_VERSION >= 18
        assert database.schema_version() == SCHEMA_VERSION
        tables = {
            str(row[0]) for row in database.query(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        for name in NEW_TABLES:
            assert name in tables, name
        columns = {str(row[1]) for row in database.query(
            "PRAGMA table_info(app_users)"
        )}
        for name in NEW_COLUMNS:
            assert name in columns, name
        row = database.query_one("SELECT * FROM app_users WHERE login = 'ivan'")
        assert row is not None
        assert row["password_hash"] == digest, "пароль не потерян"
        assert row["password_changed_at"], "срок пароля отсчитывается"
        assert int(row["failed_count"]) == 0
        assert row["password_algo"] == "pbkdf2_sha256"
        # Версия 18: статус антивирусной проверки вложений.
        attach_columns = {str(item[1]) for item in database.query(
            "PRAGMA table_info(attachments)"
        )}
        for name in ("av_status", "av_checked_at", "av_details"):
            assert name in attach_columns, name
    finally:
        database.close()

    copies = list((tmp_path / "backup").glob("cmdb_before_v*_*.db"))
    assert copies, "копия базы перед миграцией обязательна"


def test_fresh_database_has_security_tables(tmp_path):
    path = tmp_path / "new.db"
    ensure_database(path)
    database = Database(path)
    try:
        assert database.schema_version() == SCHEMA_VERSION
        tables = {
            str(row[0]) for row in database.query(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        for name in NEW_TABLES:
            assert name in tables, name
    finally:
        database.close()


def test_five_backups_are_kept(tmp_path):
    """Старые копии перед миграцией хранятся в числе пяти."""
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    conn = sqlite3.connect(path)
    try:
        for _ in range(6):
            backup_before_migration(conn, path, 17, 18, keep=5)
    finally:
        conn.close()
    copies = list((tmp_path / "backup").glob("cmdb_before_v18_*.db"))
    assert len(copies) == 5
