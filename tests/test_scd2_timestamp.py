"""Регрессия SCD2: valid_to и valid_from в справочнике атрибутов.

На Windows два вызова now_utc() подряд иногда дают одну микросекунду.
Тогда valid_to совпадает с valid_from и CHECK-ограничение падает.
Защита: valid_to = max(now, valid_from + 1 микросекунда).
"""
from __future__ import annotations

import re

import pytest

from utils.timeutil import ISO_FORMAT, parse_iso

ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def _shift(moment: str, microseconds: int) -> str:
    """Сдвигает строку времени хранения на заданное число микросекунд."""
    from datetime import timedelta

    return (parse_iso(moment) + timedelta(microseconds=microseconds)).strftime(
        ISO_FORMAT
    )


def _rows(services, value: str) -> list[dict]:
    """Все версии значения attr_model с этим текстом."""
    return services.database.query(
        "SELECT id, value_text, valid_from, valid_to FROM attr_model"
        " WHERE value_text = ? ORDER BY valid_from, id",
        (value,),
    )


def _active_row(services, value: str) -> dict:
    rows = [row for row in _rows(services, value) if row["valid_to"] is None]
    assert len(rows) == 1
    return rows[0]


def _linked_model_id(services, inventory_no: str) -> int:
    rows = services.database.query(
        "SELECT d.model_attr_id AS model_attr_id FROM devices_data d"
        " JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id"
        " WHERE inv.value_text = ? AND d.valid_to IS NULL",
        (inventory_no,),
    )
    assert len(rows) == 1
    return int(rows[0]["model_attr_id"])


@pytest.fixture()
def model_dell(services):
    """Справочник с моделью Dell и ПК, который её использует."""
    attr_id, created = services.values_dict.add_code("model", "Dell", ["pc"])
    assert created is True
    services.computers.create(
        {"inventory_no": "PC-0001", "model": "Dell"}, "tester"
    )
    row = _active_row(services, "Dell")
    assert int(row["id"]) == attr_id
    assert _linked_model_id(services, "PC-0001") == attr_id
    return attr_id, str(row["valid_from"])


@pytest.mark.parametrize(
    "delta, expected_valid_to",
    [
        (0, "base_plus_one"),       # now == valid_from
        (5, "now"),                 # now > valid_from
        (-1, "base_plus_one"),      # now < valid_from (часы отстают)
    ],
)
def test_update_code_keeps_valid_to_greater(
    services, model_dell, monkeypatch, delta, expected_valid_to
):
    """Переименование закрывает старую версию и создаёт новую без CHECK."""
    attr_id, base = model_dell
    now = _shift(base, delta)
    monkeypatch.setattr("repositories.attributes.now_utc", lambda: now)

    assert services.values_dict.update_code("model", attr_id, "Dell-2") is True

    old_row = services.database.query_one(
        "SELECT valid_from, valid_to FROM attr_model WHERE id = ?", (attr_id,)
    )
    assert old_row is not None
    assert old_row["valid_from"] == base
    expected = now if expected_valid_to == "now" else _shift(base, 1)
    assert old_row["valid_to"] == expected
    assert ISO_RE.match(str(old_row["valid_to"]))
    assert old_row["valid_to"] > old_row["valid_from"]

    new_row = _active_row(services, "Dell-2")
    new_id = int(new_row["id"])
    assert new_id != attr_id
    assert new_row["valid_from"] == now
    assert ISO_RE.match(str(new_row["valid_from"]))
    assert new_row["valid_to"] is None

    # Цепочка версий: старая закрыта, новая открыта.
    all_rows = _rows(services, "Dell")
    assert len(all_rows) == 1 and all_rows[0]["valid_to"] is not None
    assert services.values_dict.values("model") == ["Dell-2"]

    # Связи переведены на новую версию, применимость сохранена.
    assert _linked_model_id(services, "PC-0001") == new_id
    assert services.computers.get_current("PC-0001")["model"] == "Dell-2"
    assert services.database.query(
        "SELECT attr_id FROM attr_applies"
        " WHERE attr_table = 'attr_model' AND attr_id = ?"
        " AND entity_type = 'pc'",
        (new_id,),
    )


@pytest.mark.parametrize(
    "delta, expected_valid_to",
    [
        (0, "base_plus_one"),       # now == valid_from
        (5, "now"),                 # now > valid_from
        (-1, "base_plus_one"),      # now < valid_from (часы отстают)
    ],
)
def test_delete_code_by_id_keeps_valid_to_greater(
    services, model_dell, monkeypatch, delta, expected_valid_to
):
    """Мягкое удаление закрывает версию без равенства valid_to и valid_from."""
    attr_id, base = model_dell
    now = _shift(base, delta)
    monkeypatch.setattr("repositories.attributes.now_utc", lambda: now)

    assert services.values_dict.delete_code_by_id("model", attr_id) is True

    old_row = services.database.query_one(
        "SELECT valid_from, valid_to FROM attr_model WHERE id = ?", (attr_id,)
    )
    assert old_row is not None
    assert old_row["valid_from"] == base
    expected = now if expected_valid_to == "now" else _shift(base, 1)
    assert old_row["valid_to"] == expected
    assert ISO_RE.match(str(old_row["valid_to"]))
    assert old_row["valid_to"] > old_row["valid_from"]
    assert _rows(services, "Dell")[0]["valid_to"] is not None

    # Активной версии нет, но старая запись ПК по-прежнему ссылается на неё.
    assert "Dell" not in services.values_dict.values("model")
    assert services.computers.get_current("PC-0001")["model"] == "Dell"
    assert _linked_model_id(services, "PC-0001") == attr_id
