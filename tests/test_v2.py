"""Тесты версии 2: справочник пользователей, ноутбуки, телефоны, выдача."""
from __future__ import annotations

import pytest

from utils import validators
from utils.errors import ValidationError


def make_user(services, login: str = "ivanov") -> None:
    """Пользователь справочника."""
    services.users.create(
        {"login": login, "fio": "Иванов Иван", "department": "Отдел ИТ",
         "status": "active"},
        "tester",
    )


def test_login_is_lowercase_and_unique(services):
    """Логин приводится к нижнему регистру и не повторяется."""
    services.users.create({"login": " Ivanov ", "fio": "Иванов Иван"}, "tester")
    current = services.users.get_current("IVANOV")
    assert current is not None
    assert current["login"] == "ivanov"

    with pytest.raises(ValidationError):
        services.users.create({"login": "ivanov", "fio": "Другой"}, "tester")


def test_workplace_requires_existing_user(services):
    """Ответственный должен существовать в справочнике."""
    with pytest.raises(ValidationError):
        services.workplaces.create(
            {"code": "РМ-0200", "user_login": "нет-такого"}, "tester"
        )

    make_user(services)
    services.workplaces.create(
        {"code": "РМ-0200", "user_login": "ivanov"}, "tester"
    )
    assert services.workplaces.get_current("РМ-0200")["user_login"] == "ivanov"


def test_workplace_clear_responsible(services):
    """Ответственного можно снять, версия сохраняется в истории."""
    make_user(services)
    services.workplaces.create(
        {"code": "РМ-0201", "user_login": "ivanov"}, "tester"
    )
    _row_id, changed = services.workplaces.update(
        "РМ-0201", {"user_login": None}, "tester"
    )
    assert changed is True
    assert services.workplaces.get_current("РМ-0201")["user_login"] is None
    assert len(services.workplaces.get_history("РМ-0201")) == 2


def test_laptops_and_phones_are_versioned(services):
    """Ноутбуки и телефоны используют тот же механизм версий."""
    services.laptops.create(
        {"inventory_no": "INV-LT-0001", "model": "ThinkPad", "serial_no": "SN1"},
        "tester",
    )
    services.laptops.update("INV-LT-0001", {"ram_gb": 32}, "tester")
    assert len(services.laptops.get_history("INV-LT-0001")) == 2
    assert services.laptops.get_current("INV-LT-0001")["ram_gb"] == 32

    services.phones.create(
        {"inventory_no": "INV-PH-0001", "phone_number": "+7 (495) 000-00-01",
         "imei": "350000000000001"},
        "tester",
    )
    assert services.phones.get_current("INV-PH-0001")["phone_number"]
    with pytest.raises(ValidationError):
        services.phones.create(
            {"inventory_no": "INV-PH-0002", "imei": "123"}, "tester"
        )


def test_one_user_many_devices_of_same_type(services):
    """У пользователя может быть несколько устройств одного типа."""
    make_user(services)
    services.computers.create({"inventory_no": "INV-PC-0001"}, "tester")
    services.computers.create({"inventory_no": "INV-PC-0002"}, "tester")

    services.assignments.attach("ivanov", "pc", "INV-PC-0001")
    services.assignments.attach("ivanov", "pc", "INV-PC-0002")

    devices = services.assignments.devices_of_user("ivanov")
    assert {item["equipment_no"] for item in devices} == {"INV-PC-0001", "INV-PC-0002"}


def test_one_device_many_users(services):
    """Сетевой принтер можно выдать нескольким пользователям."""
    make_user(services, "ivanov")
    make_user(services, "petrov")
    services.printers.create({"inventory_no": "INV-PR-0001"}, "tester")
    services.assignments.attach("ivanov", "printer", "INV-PR-0001", "shared")
    services.assignments.attach("petrov", "printer", "INV-PR-0001", "shared")

    users = services.assignments.users_of_device("printer", "INV-PR-0001")
    assert {item["user_login"] for item in users} == {"ivanov", "petrov"}


def test_same_assignment_is_not_duplicated(services):
    """Повторная выдача той же техники тому же человеку отклоняется."""
    make_user(services)
    services.computers.create({"inventory_no": "INV-PC-0001"}, "tester")
    services.assignments.attach("ivanov", "pc", "INV-PC-0001")

    with pytest.raises(ValidationError):
        services.assignments.attach("ivanov", "pc", "INV-PC-0001")


def test_delete_user_closes_assignments_and_workplaces(services):
    """Удаление пользователя закрывает выдачи и снимает его с РМ."""
    make_user(services)
    services.computers.create({"inventory_no": "INV-PC-0001"}, "tester")
    services.workplaces.create({"code": "РМ-0300", "user_login": "ivanov"}, "tester")
    services.assignments.attach("ivanov", "pc", "INV-PC-0001")

    services.users.soft_delete("ivanov", "tester")

    assert services.assignments.count_active() == 0
    assert services.workplaces.get_current("РМ-0300")["user_login"] is None
    assert services.users.get_current("ivanov") is None


def test_delete_equipment_closes_assignments(services):
    """Удаление техники закрывает и размещения, и выдачи."""
    make_user(services)
    services.workplaces.create({"code": "РМ-0301"}, "tester")
    services.computers.create({"inventory_no": "INV-PC-0001"}, "tester")
    services.links.attach("РМ-0301", "pc", "INV-PC-0001", "", "tester")
    services.assignments.attach("ivanov", "pc", "INV-PC-0001")

    services.computers.soft_delete("INV-PC-0001", "tester")

    assert services.links.count_active() == 0
    assert services.assignments.count_active() == 0


@pytest.mark.parametrize("bad", ["Иванов", "user name", "a"])
def test_login_validation_rejects_bad_values(bad):
    with pytest.raises(ValidationError):
        validators.validate_login(bad)


def test_phone_email_imei_validators():
    """Телефон, почта и IMEI проверяются по формату."""
    assert validators.validate_phone_number("+7 (900) 123-45-67")
    assert validators.validate_phone_number("") is None
    with pytest.raises(ValidationError):
        validators.validate_phone_number("12")

    assert validators.validate_email("user@example.ru")
    with pytest.raises(ValidationError):
        validators.validate_email("user@example")

    assert validators.validate_imei("350000000000001") == "350000000000001"
    with pytest.raises(ValidationError):
        validators.validate_imei("35000000")
