"""Тесты тестовой базы: создание и наполнение демо-данными."""
from __future__ import annotations

from db.connection import Database, verify_schema
from db.migrations import SCHEMA_VERSION
from utils.testdb import create_test_database, ensure_test_database


def test_create_test_database_fills_data(tmp_path):
    """Тестовая БД создаётся по схеме v2 и содержит данные."""
    path = tmp_path / "data" / "cmdb_test.db"
    created = create_test_database(path, count=6)

    assert path.exists()
    assert created["users"] > 0
    assert created["workplaces"] == 6
    assert created["computers"] == 6
    assert created["assignments"] > 0

    database = Database(path)
    try:
        assert database.schema_version() == SCHEMA_VERSION
        assert verify_schema(database.connection()) == []
        assert database.scalar("SELECT COUNT(*) FROM users WHERE valid_to IS NULL") > 0
    finally:
        database.close()


def test_ensure_test_database_reuses_existing(tmp_path):
    """Повторный вызов не пересоздаёт существующую тестовую БД."""
    path = tmp_path / "cmdb_test.db"
    create_test_database(path, count=4)
    database = Database(path)
    try:
        before = database.scalar("SELECT COUNT(*) FROM audit_log")
    finally:
        database.close()

    same = ensure_test_database(path, count=50)

    assert same == path
    database = Database(path)
    try:
        assert database.scalar("SELECT COUNT(*) FROM audit_log") == before
    finally:
        database.close()
