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
    """Вставляет актуальную запись техники напрямую: текст → номера значений."""
    from db.attrs import FIELD_ATTRS, resolve_value

    conn = database.connection()
    mapping = FIELD_ATTRS["computers"]
    row = {
        "device_id": int(
            database.scalar("SELECT COALESCE(MAX(device_id), 0) + 1 FROM devices_data")
        ),
        "device_type": "pc",
        "inventory_no_attr_id": resolve_value(
            conn, "inv_no", inventory_no, "pc", "tester", "2026-01-01"
        ),
        "valid_from": "2026-01-01",
        "created_by": "tester",
    }
    for field, value in values.items():
        code = mapping.get(field)
        if code:
            row[f"{field}_attr_id"] = resolve_value(
                conn, code, str(value), "pc", "tester", "2026-01-01"
            )
        else:
            row[field] = value
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    database.execute(
        f"INSERT INTO devices_data({names}) VALUES ({marks})", tuple(row.values())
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
        "INSERT INTO devices_data(device_id, device_type, inventory_no_attr_id,"
        " model_attr_id, valid_from, created_by)"
        " VALUES (999, 'laptop', (SELECT id FROM attr_inv_no WHERE value_text='LT-0001'),"
        " (SELECT id FROM attr_model WHERE value_text='Dell 7010'),"
        " '2026-01-01', 'tester')"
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


def test_save_writes_each_attribute_to_own_table(services):
    """Сохранение записи пишет каждый атрибут в свою таблицу attr_<код>."""
    services.computers.create(
        {"inventory_no": "PC-0001", "model": "Dell 7010",
         "serial_no": "SN1", "cabinet": "101", "ip": "10.0.0.5"},
        "tester",
    )
    conn = services.database.connection()
    assert values_for(conn, "model", "pc") == ["Dell 7010"]
    assert values_for(conn, "serial", "pc") == ["SN1"]
    assert values_for(conn, "room", "pc") == ["101"]
    assert values_for(conn, "ip", "pc") == ["10.0.0.5"]
    # В таблице записи значение тоже осталось: формы читают её.
    assert services.computers.get_current("PC-0001")["model"] == "Dell 7010"


def test_update_adds_new_attribute_value(services):
    """Новое значение при правке тоже попадает в таблицу атрибута."""
    services.computers.create({"inventory_no": "PC-0001", "model": "Dell 7010"}, "tester")
    services.computers.update("PC-0001", {"model": "HP 400"}, "tester")
    conn = services.database.connection()
    assert values_for(conn, "model", "pc") == ["Dell 7010", "HP 400"]


def test_no_tables_per_entity(database):
    """Таблиц dict_<сущность>_<поле> и старых справочников нет."""
    names = {
        str(row[0])
        for row in database.query(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert not [name for name in names if name.startswith("dict_")]
    assert "dictionaries" not in names
    assert "attribute_values" not in names
    assert {attr_table(code) for code in ATTRS} <= names


def test_one_table_for_all_types(services):
    """Модель ПК и модель принтера — значения одной таблицы attr_model."""
    services.computers.create({"inventory_no": "PC-0001", "model": "Dell 7010"}, "tester")
    services.printers.create({"inventory_no": "PRN-0001", "model": "Dell 7010"}, "tester")
    ensure_attribute_layer(services.database.connection())
    assert services.database.scalar(
        "SELECT COUNT(*) FROM attr_model WHERE value_text = 'Dell 7010'"
    ) == 1
    assert values_for(services.database.connection(), "model", "pc") == ["Dell 7010"]
    assert values_for(services.database.connection(), "model", "printer") == ["Dell 7010"]


def test_values_list_is_shared(services):
    """Раздел «Значения» показывает атрибут, а не раздел устройства."""
    services.computers.create({"inventory_no": "PC-0001", "model": "Dell 7010"}, "tester")
    ensure_attribute_layer(services.database.connection())
    items = [item for item in services.values_dict.items() if item["value"] == "Dell 7010"]
    assert len(items) == 1
    assert items[0]["code"] == "model"
    assert items[0]["title"] == "Модель"
    assert items[0]["total"] == 1
    assert "ПК" in items[0]["applies_text"]


def test_rename_updates_all_entities(services):
    """Переименование общего значения меняет записи всех типов."""
    services.computers.create({"inventory_no": "PC-0001", "cabinet": "101"}, "tester")
    services.printers.create({"inventory_no": "PRN-0001", "cabinet": "101"}, "tester")
    ensure_attribute_layer(services.database.connection())
    updated = services.values_dict.rename_code("room", "101", "101а")
    assert updated == 2
    assert services.computers.get_current("PC-0001")["cabinet"] == "101а"
    assert services.printers.get_current("PRN-0001")["cabinet"] == "101а"
    assert "101а" in values_for(services.database.connection(), "room", "pc")
    assert "101" not in values_for(services.database.connection(), "room", "pc")
