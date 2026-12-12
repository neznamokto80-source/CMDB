"""Тесты 2.8.0: слой атрибутов, применимость значений и статусов."""
from __future__ import annotations

import sqlite3

import pytest

from db.attrs import (
    ATTRS,
    ENTITY_TYPES,
    applies,
    attr_table,
    ensure_attribute_layer,
    resolve_value,
    values_for,
)


def _add_computer(database, inventory_no: str, **values) -> None:
    """Вставляет актуальную запись техники напрямую."""
    columns = {"inventory_no": inventory_no, "valid_from": "2026-01-01",
               "created_by": "tester"}
    columns.update(values)
    names = ", ".join(columns)
    marks = ", ".join("?" for _ in columns)
    database.execute(
        f"INSERT INTO computers({names}) VALUES ({marks})", tuple(columns.values())
    )


def test_layer_tables_and_types(database):
    """После запуска есть таблицы атрибутов, типы сущностей и реестр полей."""
    objects = {
        str(row[0])
        for row in database.query("SELECT name FROM sqlite_master WHERE type='table'")
    }
    for code in ATTRS:
        assert attr_table(code) in objects
    assert {"entity_types", "attr_applies", "status_applies", "attr_registry"} <= objects

    types = {str(row[0]) for row in database.query("SELECT code FROM entity_types")}
    assert types == {code for code, _title in ENTITY_TYPES}
    assert database.scalar("SELECT COUNT(*) FROM attr_registry") > 20


def test_values_migrated_with_applicability(database):
    """Значение из колонки попадает в справочник и применимо к своему типу."""
    _add_computer(database, "PC-0001", model="Dell 7010", cabinet="101")
    ensure_attribute_layer(database.connection())

    assert values_for(database.connection(), "model", "pc") == ["Dell 7010"]
    assert values_for(database.connection(), "model", "laptop") == []

    attr_id = int(database.scalar(
        "SELECT id FROM attr_model WHERE value_text = 'Dell 7010'"))
    assert applies(database.connection(), "model", attr_id, "pc")
    assert not applies(database.connection(), "model", attr_id, "user")

    # Кабинет — общий атрибут помещения для техники и рабочих мест.
    assert "101" in values_for(database.connection(), "room", "pc")


def test_same_value_for_two_types(database):
    """Одно значение может быть применимо к нескольким типам сущностей."""
    _add_computer(database, "PC-0001", model="Dell 7010")
    database.execute(
        "INSERT INTO laptops(inventory_no, model, valid_from, created_by)"
        " VALUES ('LT-0001', 'Dell 7010', '2026-01-01', 'tester')"
    )
    ensure_attribute_layer(database.connection())
    assert values_for(database.connection(), "model", "pc") == ["Dell 7010"]
    assert values_for(database.connection(), "model", "laptop") == ["Dell 7010"]
    assert database.scalar(
        "SELECT COUNT(*) FROM attr_model WHERE value_text = 'Dell 7010'") == 1


def test_status_applies_by_scope(database):
    """«В ремонте» — у техники, «Уволен» — у пользователя."""
    ensure_attribute_layer(database.connection())
    repair = database.scalar("SELECT status_id FROM statuses WHERE code='repair'")
    fired = database.scalar("SELECT status_id FROM statuses WHERE code='fired'")
    scopes = {
        (int(row[0]), str(row[1]))
        for row in database.query(
            "SELECT status_id, entity_type FROM status_applies")
    }
    assert (int(repair), "pc") in scopes
    assert (int(repair), "user") not in scopes
    assert (int(fired), "user") in scopes
    assert (int(fired), "pc") not in scopes
    # «Активен» применим ко всем типам.
    active = database.scalar("SELECT status_id FROM statuses WHERE code='active'")
    assert all((int(active), code) in scopes for code, _title in ENTITY_TYPES)


def test_layer_is_idempotent(database):
    """Повторный запуск не создаёт дублей значений."""
    _add_computer(database, "PC-0001", model="Dell 7010")
    ensure_attribute_layer(database.connection())
    first = database.scalar("SELECT COUNT(*) FROM attr_model")
    ensure_attribute_layer(database.connection())
    assert database.scalar("SELECT COUNT(*) FROM attr_model") == first


def test_barcode_unique_current_value(database):
    """У штрихкода одна актуальная версия значения."""
    conn = database.connection()
    first = resolve_value(conn, "barcode", "4600000000017", "pc", "tester")
    second = resolve_value(conn, "barcode", "4600000000017", "monitor", "tester")
    assert first == second
    assert database.scalar("SELECT COUNT(*) FROM attr_barcode") == 1
    assert values_for(conn, "barcode", "pc") == ["4600000000017"]
    assert values_for(conn, "barcode", "monitor") == ["4600000000017"]


def test_unknown_attribute_rejected():
    """Неизвестный код атрибута не превращается в имя таблицы."""
    with pytest.raises(ValueError):
        attr_table("; DROP TABLE computers")


def test_empty_value_rejected(database):
    """Пустое значение в справочник не пишется."""
    with pytest.raises(ValueError):
        resolve_value(database.connection(), "model", "   ", "pc")
