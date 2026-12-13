"""Тесты истории SCD Type 2: версии, интервалы, diff, удаление."""
from __future__ import annotations

import sqlite3

import pytest

from utils.errors import ValidationError
from utils.timeutil import now_utc

WORKPLACE = {
    "code": "РМ-0001",
    "location": "Каб. 101",
    "status": "active",
}


def test_create_creates_single_current_version(services):
    """Создание даёт ровно одну актуальную версию."""
    services.workplaces.create(WORKPLACE, "tester")
    history = services.workplaces.get_history("РМ-0001")
    assert len(history) == 1
    assert history[0]["valid_to"] is None
    assert history[0]["created_by"] == "tester"


def test_update_closes_old_version_and_inserts_new(services, database):
    """Изменение: старый интервал закрыт, новая версия актуальна."""
    services.workplaces.create(WORKPLACE, "tester")
    first = services.workplaces.get_current("РМ-0001")

    _row_id, changed = services.workplaces.update(
        "РМ-0001", {"location": "Каб. 202"}, "tester"
    )
    assert changed is True

    history = services.workplaces.get_history("РМ-0001")
    assert len(history) == 2

    current = services.workplaces.get_current("РМ-0001")
    assert current["location"] == "Каб. 202"
    assert current["valid_to"] is None

    old = next(row for row in history if row["row_id"] == first["row_id"])
    assert old["valid_to"] == current["valid_from"]

    active = database.scalar(
        "SELECT COUNT(*) FROM workplaces WHERE code = ? AND valid_to IS NULL",
        ("РМ-0001",),
    )
    assert active == 1


def test_update_without_changes_creates_no_version(services):
    """Пустой diff не создаёт новую версию."""
    services.workplaces.create(WORKPLACE, "tester")
    _row_id, changed = services.workplaces.update(
        "РМ-0001", {"location": "Каб. 101"}, "tester"
    )
    assert changed is False
    assert len(services.workplaces.get_history("РМ-0001")) == 1


def test_soft_delete_closes_version_and_keeps_history(services):
    """Удаление закрывает интервал, get_current → None."""
    services.workplaces.create(WORKPLACE, "tester")
    services.workplaces.soft_delete("РМ-0001", "tester")

    assert services.workplaces.get_current("РМ-0001") is None
    history = services.workplaces.get_history("РМ-0001")
    assert len(history) == 1
    assert history[0]["valid_to"] is not None


def test_get_at_returns_version_between_changes(services):
    """Состояние на дату: между правками действует старая версия."""
    services.workplaces.create(WORKPLACE, "tester")
    # Момент, когда действовала первая версия: её начало. Так тест не зависит
    # от точности часов: две правки могут попасть в одну микросекунду.
    moment_between = services.workplaces.get_current("РМ-0001")["valid_from"]
    services.workplaces.update("РМ-0001", {"location": "Каб. 303"}, "tester")

    between = services.workplaces.get_at("РМ-0001", moment_between)
    assert between is not None
    assert between["location"] == "Каб. 101"

    before_birth = services.workplaces.get_at(
        "РМ-0001", "2000-01-01T00:00:00.000000Z"
    )
    assert before_birth is None


def test_duplicate_current_version_is_rejected(services):
    """Второе создание того же кода — ошибка валидации, а не вторая версия."""
    services.workplaces.create(WORKPLACE, "tester")
    with pytest.raises(ValidationError):
        services.workplaces.create(WORKPLACE, "tester")
    assert services.workplaces.get_history("РМ-0001") != []
    assert services.workplaces.count_current() == 1


def test_database_index_blocks_second_current_row(database):
    """Частичный UNIQUE-индекс защищает и от прямых вставок в SQL."""
    database.execute(
        "INSERT INTO attr_workplace_code(value_text, valid_from)"
        " VALUES ('РМ-0009', '2026-01-01T00:00:00.000000Z')"
    )
    code_id = database.scalar(
        "SELECT id FROM attr_workplace_code WHERE value_text = 'РМ-0009'"
    )
    database.execute(
        "INSERT INTO workplaces_data(workplace_id, code_attr_id, status,"
        " valid_from, valid_to, created_by) VALUES (99,?, 'active',"
        " '2026-01-01T00:00:00.000000Z', NULL, 'tester')",
        (code_id,),
    )
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO workplaces_data(workplace_id, code_attr_id, status,"
            " valid_from, valid_to, created_by) VALUES (100,?, 'active',"
            " '2026-02-01T00:00:00.000000Z', NULL, 'tester')",
            (code_id,),
        )


def test_update_writes_diff_to_audit_log(services):
    """Журнал содержит только изменённые поля и их значения."""
    services.workplaces.create(WORKPLACE, "tester")
    services.workplaces.update("РМ-0001", {"location": "Каб. 505"}, "tester")

    rows = services.audit.list_recent(20, "workplaces", "РМ-0001")
    update_rows = [row for row in rows if row["action"] == "UPDATE"]
    assert update_rows, "запись об изменении не найдена"
    assert update_rows[0]["diff"] == {"location": ["Каб. 101", "Каб. 505"]}
    assert update_rows[0]["changed_by"] == "tester"


def test_computers_and_monitors_versioned(services):
    """SCD2 работает одинаково для техники, включая числовые поля."""
    services.computers.create(
        {"inventory_no": "INV-PC-0001", "model": "Dell", "ram_gb": 8,
         "status": "active"},
        "tester",
    )
    _row_id, changed = services.computers.update(
        "INV-PC-0001", {"ram_gb": 32}, "tester"
    )
    assert changed is True
    current = services.computers.get_current("INV-PC-0001")
    assert current["ram_gb"] == 32
    assert len(services.computers.get_history("INV-PC-0001")) == 2
