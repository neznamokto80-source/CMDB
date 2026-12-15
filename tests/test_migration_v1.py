"""Тест миграции старой базы версии 1 на схему версии 2.

Старая база не содержит колонки workplaces.user_login и таблиц users,
laptops, phones, user_equipment. Приложение обязано обновить её, а не
упасть при старте.
"""
from __future__ import annotations

import sqlite3

from db.connection import Database, ensure_database, verify_schema
from db.migrations import SCHEMA_VERSION

OLD_SCHEMA = """
CREATE TABLE workplaces (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL,
    location TEXT,
    employee_fio TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    created_by TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX ux_workplaces_current ON workplaces(code) WHERE valid_to IS NULL;

CREATE TABLE computers (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_no TEXT NOT NULL,
    model TEXT, cpu TEXT, ram_gb INTEGER, disk_gb INTEGER, os TEXT, ip TEXT, mac TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    valid_from TEXT NOT NULL, valid_to TEXT, created_by TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE TABLE printers (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_no TEXT NOT NULL, model TEXT, ip TEXT, cartridge_model TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    valid_from TEXT NOT NULL, valid_to TEXT, created_by TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE TABLE monitors (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_no TEXT NOT NULL, model TEXT, diagonal REAL, serial_no TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    valid_from TEXT NOT NULL, valid_to TEXT, created_by TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE TABLE workplace_equipment (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    workplace_code TEXT NOT NULL,
    equipment_type TEXT NOT NULL
        CHECK (equipment_type IN ('pc','printer','monitor')),
    equipment_no TEXT NOT NULL,
    valid_from TEXT NOT NULL, valid_to TEXT, comment TEXT, created_by TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX ux_wp_equipment_active
    ON workplace_equipment(workplace_code, equipment_type) WHERE valid_to IS NULL;

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name TEXT NOT NULL, business_key TEXT NOT NULL, action TEXT NOT NULL,
    changed_at TEXT NOT NULL, changed_by TEXT NOT NULL, details TEXT
);
CREATE TABLE schema_version (version INTEGER NOT NULL);
INSERT INTO schema_version(version) VALUES (1);

-- Старое представление версии 1: ссылается на пересобираемую таблицу.
CREATE VIEW v_workplace_full AS
    SELECT w.code, w.employee_fio, e.equipment_type, e.equipment_no
    FROM workplaces w
    LEFT JOIN workplace_equipment e ON e.workplace_code = w.code
    WHERE w.valid_to IS NULL;
"""


def _make_old_db(path) -> None:
    """Создаёт минимальную базу версии 1 с одной записью."""
    conn = sqlite3.connect(path)
    conn.executescript(OLD_SCHEMA)
    conn.execute(
        "INSERT INTO workplaces(code, location, employee_fio, status,"
        " valid_from, valid_to, created_by) VALUES (?,?,?,?,?,NULL,?)",
        ("РМ-0001", "Каб. 101", "Иванов Иван", "active",
         "2026-01-01T00:00:00.000000Z", "tester"),
    )
    conn.execute(
        "INSERT INTO computers(inventory_no, model, status, valid_from,"
        " valid_to, created_by) VALUES (?,?,?,?,NULL,?)",
        ("INV-PC-0001", "Dell", "active", "2026-01-01T00:00:00.000000Z", "tester"),
    )
    conn.execute(
        "INSERT INTO printers(inventory_no, model, ip, cartridge_model,"
        " status, valid_from, valid_to, created_by)"
        " VALUES (?,?,?,?,?,?,NULL,?)",
        ("INV-PR-0001", "HP LaserJet", "10.0.0.5", "HP 106A", "active",
         "2026-01-01T00:00:00.000000Z", "tester"),
    )
    conn.execute(
        "INSERT INTO workplace_equipment(workplace_code, equipment_type,"
        " equipment_no, valid_from, valid_to, created_by)"
        " VALUES (?,?,?,?,NULL,?)",
        ("РМ-0001", "pc", "INV-PC-0001", "2026-01-01T00:00:00.000000Z", "tester"),
    )
    conn.commit()
    conn.close()


def test_old_database_is_upgraded_to_v2(tmp_path):
    """Миграция добавляет user_login, новые таблицы и представления."""
    path = tmp_path / "old.db"
    _make_old_db(path)

    ensure_database(path)

    database = Database(path)
    try:
        assert database.schema_version() == SCHEMA_VERSION
        assert verify_schema(database.connection()) == []

        columns = [row[1] for row in database.query("PRAGMA table_info(workplaces_data)")]
        assert "user_id" in columns
        assert "code_attr_id" in columns
        # Прежние данные сохранились: код и место лежат в attr-таблицах.
        assert database.scalar(
            "SELECT v.value_text FROM workplaces_data w"
            " JOIN attr_workplace_code v ON v.id = w.code_attr_id"
            " WHERE w.valid_to IS NULL"
        ) == "РМ-0001"
        # Связь переведена на номера: в представлении видны прежние номера.
        assert database.scalar(
            "SELECT equipment_no FROM workplace_equipment WHERE valid_to IS NULL"
        ) == "INV-PC-0001"
        assert database.scalar(
            "SELECT COUNT(*) FROM workplace_equipment_data"
        ) == 1
        # Все реквизиты старой базы сохранены: модель ПК и картридж принтера.
        assert database.scalar(
            "SELECT model FROM computers WHERE valid_to IS NULL"
        ) == "Dell"
        assert database.scalar(
            "SELECT cartridge_model FROM printers WHERE valid_to IS NULL"
        ) == "HP 106A"
        assert database.scalar(
            "SELECT COUNT(*) FROM devices_data"
            " WHERE device_type = 'printer' AND cartridge_id IS NOT NULL"
        ) == 1
        assert database.scalar(
            "SELECT COUNT(*) FROM sqlite_master"
            " WHERE name = 'attr_cartridge_model'"
        ) == 0
    finally:
        database.close()


def test_old_view_does_not_block_migration(tmp_path):
    """Старое представление удаляется до пересборки таблицы."""
    path = tmp_path / "old.db"
    _make_old_db(path)

    ensure_database(path)

    database = Database(path)
    try:
        views = {
            row[0]
            for row in database.query(
                "SELECT name FROM sqlite_master WHERE type='view'"
            )
        }
        assert "v_workplace_full" not in views
        assert "v_workplace_devices" in views
        assert database.scalar("SELECT COUNT(*) FROM workplace_equipment") == 1
    finally:
        database.close()


def test_partial_migration_is_repaired(tmp_path):
    """Таблица workplace_equipment_new возвращается на место без потерь."""
    path = tmp_path / "broken.db"
    _make_old_db(path)

    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE workplace_equipment RENAME TO workplace_equipment_new")
    conn.commit()
    conn.close()

    ensure_database(path)

    database = Database(path)
    try:
        assert database.schema_version() == SCHEMA_VERSION
        assert verify_schema(database.connection()) == []
        assert database.scalar("SELECT COUNT(*) FROM workplace_equipment") == 1
        assert database.scalar(
            "SELECT COUNT(*) FROM sqlite_master"
            " WHERE type='table' AND name='workplace_equipment_new'"
        ) == 0
    finally:
        database.close()


def test_second_run_is_idempotent(tmp_path):
    """Повторный запуск на уже обновлённой базе ничего не ломает."""
    path = tmp_path / "old.db"
    _make_old_db(path)
    ensure_database(path)
    ensure_database(path)

    database = Database(path)
    try:
        assert database.schema_version() == SCHEMA_VERSION
        assert verify_schema(database.connection()) == []
    finally:
        database.close()
