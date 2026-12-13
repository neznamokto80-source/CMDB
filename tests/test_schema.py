"""Тесты схемы: создание объектов БД и идемпотентность."""
from __future__ import annotations

from db.connection import (
    REQUIRED_OBJECTS,
    Database,
    ensure_database,
    file_state,
    schema_objects,
    verify_schema,
)
from db.migrations import SCHEMA_VERSION


def test_schema_creates_all_objects(database):
    """Все таблицы, индексы и представления на месте."""
    objects = schema_objects(database.connection())
    missing = [name for name in REQUIRED_OBJECTS if name not in objects]
    assert missing == []


def test_schema_version_recorded(database):
    """Версия схемы записана в schema_version."""
    assert database.schema_version() == SCHEMA_VERSION


def test_old_statuses_table_is_upgraded(tmp_path):
    """База со старым справочником статусов обновляется без ошибки.

    Раньше схема вставляла служебный статус с колонкой is_system, а на старой
    базе такой колонки ещё нет — открытие БД падало.
    """
    path = tmp_path / "old.db"
    ensure_database(path)
    db = Database(path)
    conn = db.connection()
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("DELETE FROM statuses WHERE code = 'deleted'")
    conn.execute("ALTER TABLE statuses DROP COLUMN is_system")
    conn.execute("ALTER TABLE statuses DROP COLUMN deleted")
    for kind, name in conn.execute(
        "SELECT type, name FROM sqlite_master WHERE type IN ('view','trigger')"
    ):
        conn.execute(f'DROP {kind.upper()} IF EXISTS "{name}"')
    conn.execute("UPDATE schema_version SET version = 5")
    db.close()

    assert ensure_database(path) is False
    db = Database(path)
    try:
        assert db.schema_version() == SCHEMA_VERSION
        row = db.query_one("SELECT is_system FROM statuses WHERE code = 'deleted'")
        assert int(row["is_system"]) == 1
    finally:
        db.close()


def test_ensure_database_is_idempotent(tmp_path):
    """Повторный вызов не ломает схему и не пересоздаёт данные."""
    path = tmp_path / "cmdb.db"
    assert ensure_database(path) is True

    db = Database(path)
    try:
        db.execute(
            "INSERT INTO attr_workplace_code(value_text, valid_from)"
            " VALUES ('РМ-0001', '2026-01-01T00:00:00.000000Z')"
        )
        code_id = db.scalar(
            "SELECT id FROM attr_workplace_code WHERE value_text = 'РМ-0001'"
        )
        db.execute(
            "INSERT INTO workplaces_data(workplace_id, code_attr_id, status,"
            " valid_from, valid_to, created_by) VALUES (1,?, 'active',"
            " '2026-01-01T00:00:00.000000Z', NULL, 'tester')",
            (code_id,),
        )
    finally:
        db.close()

    assert ensure_database(path) is False
    assert verify_schema(Database(path).connection()) == []

    check = Database(path)
    try:
        assert check.scalar("SELECT COUNT(*) FROM workplaces") == 1
    finally:
        check.close()


def test_file_state_detects_missing_and_valid(database, tmp_path):
    """Определение состояния файла БД."""
    assert file_state(tmp_path / "нет-файла.db") == "missing"
    assert file_state(database.path) == "ok"

    broken = tmp_path / "broken.db"
    broken.write_bytes("это не база sqlite".encode("utf-8"))
    assert file_state(broken) == "corrupt"


def test_views_are_empty_in_new_database(database):
    """Представления читаются на пустой БД."""
    assert database.scalar("SELECT COUNT(*) FROM v_workplaces_current") == 0
    assert database.scalar("SELECT COUNT(*) FROM v_workplace_devices") == 0
    assert database.scalar("SELECT COUNT(*) FROM v_user_equipment_active") == 0
    assert database.scalar("SELECT COUNT(*) FROM v_workplaces_history") == 0
