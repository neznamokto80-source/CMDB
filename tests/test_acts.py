"""Тесты Этапа 1: таблицы актов, генерация номеров и чтение."""
from __future__ import annotations

import re

import pytest

from db.connection import Database, ensure_database


def _device_id(services) -> int:
    services.computers.create(
        {"inventory_no": "INV-ACT-001", "status": "active"}, services.user
    )
    current = services.computers.get_current("INV-ACT-001")
    return int(current["device_id"])


def test_tables_exist(database):
    tables = {
        str(row[0])
        for row in database.query(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert "device_acts" in tables
    assert "act_sequence" in tables


def test_schema_version_33(database):
    from db.migrations import SCHEMA_VERSION

    assert database.schema_version() == SCHEMA_VERSION


def test_act_number_format(services):
    device_id = _device_id(services)
    act = services.acts.save_act(device_id, "issue")
    assert re.match(r"^АКТ-\d{4}-\d{2,}$", act["act_no"])


def test_sequential_numbers_are_unique(services):
    device_id = _device_id(services)
    first = services.acts.save_act(device_id, "issue")
    second = services.acts.save_act(device_id, "return")
    assert first["act_no"] != second["act_no"]


def test_numbers_independent_by_year(services):
    device_id = _device_id(services)
    a = services.acts.save_act(device_id, "issue", act_date="2025-01-10")
    b = services.acts.save_act(device_id, "issue", act_date="2026-02-10")
    assert a["act_no"].startswith("АКТ-2025-")
    assert b["act_no"].startswith("АКТ-2026-")
    # Каждый год начинается с 01.
    assert a["act_no"].endswith("-01")
    assert b["act_no"].endswith("-01")


def test_last_act_none_when_missing(services):
    device_id = _device_id(services)
    assert services.acts.last_act(device_id, "issue") is None
    assert services.acts.last_act(device_id, "return") is None


def test_last_act_returns_latest(services):
    device_id = _device_id(services)
    services.acts.save_act(device_id, "issue", act_date="2026-01-01")
    second = services.acts.save_act(device_id, "issue", act_date="2026-02-02")
    last = services.acts.last_act(device_id, "issue")
    assert last is not None
    assert last["act_no"] == second["act_no"]


def test_number_persists_after_reopen(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    from services import AppServices

    services = AppServices(db, user="tester")
    services.computers.create(
        {"inventory_no": "INV-ACT-002", "status": "active"}, services.user
    )
    device_id = int(services.computers.get_current("INV-ACT-002")["device_id"])
    # Дата явная: счётчик ведётся по году составления акта.
    services.acts.save_act(device_id, "issue", act_date="2026-03-03")
    db.close()

    db2 = Database(path)
    services2 = AppServices(db2, user="tester")
    # Счётчик продолжает серию того же года, а не начинает с 01.
    next_no = services2.acts.next_act_no("2026-03-03")
    assert next_no == "АКТ-2026-02"
    db2.close()


def test_invalid_act_type_raises(services):
    device_id = _device_id(services)
    with pytest.raises(ValueError):
        services.acts.save_act(device_id, "foo")
    with pytest.raises(ValueError):
        services.acts.last_act(device_id, "bar")
