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


def test_schema_creates_all_objects(database):
    """Все таблицы, индексы и представления на месте."""
    objects = schema_objects(database.connection())
    missing = [name for name in REQUIRED_OBJECTS if name not in objects]
    assert missing == []


def test_schema_version_recorded(database):
    """Версия схемы записана в schema_version."""
    assert database.schema_version() == 2


def test_ensure_database_is_idempotent(tmp_path):
    """Повторный вызов не ломает схему и не пересоздаёт данные."""
    path = tmp_path / "cmdb.db"
    assert ensure_database(path) is True

    db = Database(path)
    try:
        db.execute(
            "INSERT INTO workplaces(code, location, user_login, status,"
            " valid_from, valid_to, created_by) VALUES (?,?,?,?,?,NULL,?)",
            ("РМ-0001", "Каб. 101", "ivanov", "active",
             "2026-01-01T00:00:00.000000Z", "tester"),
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
