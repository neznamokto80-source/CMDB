"""Тесты фильтра по полям: несколько условий сужают список."""
from __future__ import annotations


def make_computer(services, number: str, model: str, cpu: str) -> None:
    """Компьютер с моделью и процессором."""
    services.computers.create(
        {"inventory_no": number, "model": model, "cpu": cpu, "status": "active"},
        "tester",
    )


def keys(rows: list[dict]) -> list[str]:
    """Инвентарные номера строк в порядке выдачи."""
    return [str(row["inventory_no"]) for row in rows]


def test_one_field_narrows_list(services):
    """Одно условие оставляет только подходящие записи."""
    make_computer(services, "INV-1", "Dell OptiPlex", "Intel Core i5")
    make_computer(services, "INV-2", "Dell OptiPlex", "Intel Core i7")
    make_computer(services, "INV-3", "HP ProDesk", "Intel Core i5")

    rows = services.computers.list_current("", "", None, {"model": "Dell OptiPlex"})
    assert keys(rows) == ["INV-1", "INV-2"]


def test_two_fields_narrow_list_further(services):
    """Второе условие сужает выборку первого."""
    make_computer(services, "INV-1", "Dell OptiPlex", "Intel Core i5")
    make_computer(services, "INV-2", "Dell OptiPlex", "Intel Core i7")
    make_computer(services, "INV-3", "HP ProDesk", "Intel Core i5")

    rows = services.computers.list_current(
        "", "", None, {"model": "Dell OptiPlex", "cpu": "i7"}
    )
    assert keys(rows) == ["INV-2"]


def test_status_and_field_together(services):
    """Статус — такое же условие фильтра, как и остальные поля."""
    make_computer(services, "INV-1", "Dell OptiPlex", "Intel Core i5")
    services.computers.create(
        {"inventory_no": "INV-2", "model": "Dell OptiPlex", "status": "storage"},
        "tester",
    )

    rows = services.computers.list_current(
        "", "", None, {"model": "Dell OptiPlex", "status": "storage"}
    )
    assert keys(rows) == ["INV-2"]

    rows = services.computers.list_current(
        "", "", None, {"model": "Dell OptiPlex", "status": "repair"}
    )
    assert rows == []


def test_values_depend_on_other_fields(services):
    """Список значений поля строится по условиям других полей."""
    make_computer(services, "INV-1", "Dell OptiPlex", "Intel Core i5")
    make_computer(services, "INV-2", "Dell OptiPlex", "Intel Core i7")
    make_computer(services, "INV-3", "HP ProDesk", "AMD Ryzen 5")
    repo = services.computers.repo

    # Без условий — все процессоры.
    values = [item["value"] for item in repo.distinct_values("cpu")]
    assert len(values) == 3

    # Выбрали модель — в процессорах остались только её.
    values = [
        item["value"]
        for item in repo.distinct_values("cpu", 200, {"model": "Dell OptiPlex"})
    ]
    assert sorted(values) == ["Intel Core i5", "Intel Core i7"]

    # Выбрали два поля — третий список сузился.
    values = [
        item["value"]
        for item in repo.distinct_values(
            "inventory_no", 200, {"model": "Dell OptiPlex", "cpu": "Intel Core i7"}
        )
    ]
    assert values == ["INV-2"]

    # Своё собственное условие на список этого поля не влияет.
    values = [
        item["value"]
        for item in repo.distinct_values("model", 200, {"model": "Dell OptiPlex"})
    ]
    assert sorted(values) == ["Dell OptiPlex", "HP ProDesk"]


def test_unknown_field_is_ignored(services):
    """Поле не из описания сущности не ломает запрос и не сужает выборку."""
    make_computer(services, "INV-1", "Dell OptiPlex", "Intel Core i5")
    rows = services.computers.list_current("", "", None, {"secret": "x"})
    assert keys(rows) == ["INV-1"]
