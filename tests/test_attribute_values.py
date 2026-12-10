"""Тесты справочника значений атрибутов: кнопка «…» в форме."""
from __future__ import annotations

import pytest

from utils.errors import ValidationError


def test_remembered_value_appears_in_list(services):
    """Добавленное значение видно в списке, хотя записей с ним ещё нет."""
    services.computers.create(
        {"inventory_no": "INV-10", "model": "Dell OptiPlex 7010"}, "tester"
    )
    repo = services.computers.repo

    values = {item["value"]: item["total"] for item in repo.known_values("model")}
    assert values == {"Dell OptiPlex 7010": 1}

    assert repo.remember_value("model", "HP ProDesk 400", "tester") is True
    values = {item["value"]: item["total"] for item in repo.known_values("model")}
    assert values["HP ProDesk 400"] == 0

    # Повторное добавление того же значения ничего не создаёт.
    assert repo.remember_value("model", "HP ProDesk 400", "tester") is False


def test_unknown_field_is_rejected(services):
    """Поле не из описания сущности в справочник не попадает."""
    with pytest.raises(ValidationError):
        services.computers.repo.remember_value("secret", "x", "tester")


def test_value_added_by_one_entity_is_not_shown_in_other(services):
    """Справочник значений разделён по сущностям и полям."""
    services.computers.repo.remember_value("model", "Dell OptiPlex 7010", "tester")
    printers = [
        item["value"] for item in services.printers.repo.known_values("model")
    ]
    assert "Dell OptiPlex 7010" not in printers
