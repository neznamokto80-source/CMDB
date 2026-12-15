"""Тесты сервисов: связи, удаление, поиск, согласованность."""
from __future__ import annotations

import pytest

from utils.errors import ValidationError


def make_user(services, login: str = "ivanov") -> None:
    """Создаёт пользователя справочника."""
    services.users.create(
        {"login": login, "fio": "Иванов Иван Иванович", "status": "active"},
        "tester",
    )


def make_workplace(services, code: str = "РМ-0101", login: str = "ivanov") -> None:
    """Создаёт рабочее место с ответственным пользователем."""
    if services.users.get_current(login) is None:
        make_user(services, login)
    services.workplaces.create(
        {"code": code, "location": "Каб. 101", "user_login": login,
         "status": "active"},
        "tester",
    )


def make_pc(services, number: str = "INV-PC-0001") -> None:
    """Создаёт компьютер для теста."""
    services.computers.create(
        {"inventory_no": number, "model": "Dell OptiPlex", "ram_gb": 16,
         "status": "active"},
        "tester",
    )


def test_attach_and_detach_keep_history(services):
    """Привязка создаёт связь, отвязка закрывает её, история остаётся."""
    make_workplace(services)
    make_pc(services)

    row_id = services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")
    assert row_id > 0
    assert services.links.get_active("РМ-0101", "pc")["equipment_no"] == "INV-PC-0001"

    assert services.links.detach("РМ-0101", "pc", user="tester") is True
    assert services.links.get_active("РМ-0101", "pc") is None

    history = services.links.list_history("РМ-0101", "pc")
    assert len(history) == 1
    assert history[0]["valid_to"] is not None


def test_two_pcs_on_one_workplace_allowed(services):
    """На одном РМ может быть несколько устройств одного типа."""
    make_workplace(services)
    make_pc(services, "INV-PC-0001")
    make_pc(services, "INV-PC-0002")
    services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")
    services.links.attach("РМ-0101", "pc", "INV-PC-0002", "", "tester")

    assert len(services.workplaces.devices("РМ-0101")) == 2
    assert services.links.count_active() == 2


def test_same_pair_is_not_duplicated(services):
    """Повторная привязка той же пары отклоняется."""
    make_workplace(services)
    make_pc(services)
    services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")

    with pytest.raises(ValidationError):
        services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")


def test_pc_cannot_be_attached_to_two_workplaces(services):
    """Устройство стоит на одном рабочем месте."""
    make_workplace(services, "РМ-0101")
    make_workplace(services, "РМ-0102", login="petrov")
    make_pc(services)
    services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")

    with pytest.raises(ValidationError):
        services.links.attach("РМ-0102", "pc", "INV-PC-0001", "", "tester")


def test_attach_missing_equipment_refused(services):
    """Нельзя привязать несуществующее устройство."""
    make_workplace(services)
    with pytest.raises(ValidationError):
        services.links.attach("РМ-0101", "pc", "INV-PC-9999", "", "tester")


def test_delete_computer_closes_links(services):
    """Soft-delete ПК сначала закрывает связи с РМ."""
    make_workplace(services)
    make_pc(services)
    services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")

    services.computers.soft_delete("INV-PC-0001", "tester")

    assert services.links.get_active("РМ-0101", "pc") is None
    assert services.computers.get_current("INV-PC-0001") is None


def test_delete_workplace_closes_links(services):
    """Soft-delete РМ закрывает все её связи."""
    make_workplace(services)
    make_pc(services)
    services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")

    services.workplaces.soft_delete("РМ-0101", "tester")

    assert services.links.count_active() == 0
    assert services.workplaces.get_current("РМ-0101") is None


def test_workplace_card_contains_devices(services):
    """Карточка РМ отдаёт список всей размещённой техники."""
    make_workplace(services)
    make_pc(services)
    services.links.attach("РМ-0101", "pc", "INV-PC-0001", "основной", "tester")

    card = services.workplaces.card("РМ-0101")
    assert card["code"] == "РМ-0101"
    assert card["user"]["login"] == "ivanov"
    assert [item["equipment_no"] for item in card["devices"]] == ["INV-PC-0001"]


def test_search_finds_workplace_by_equipment_number(services):
    """Поиск по номеру ПК находит и ПК, и его рабочее место."""
    make_workplace(services)
    make_pc(services)
    services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")

    results = services.search.search("INV-PC-0001")
    entities = {(row["entity"], row["key"]) for row in results}
    assert ("computers", "INV-PC-0001") in entities
    assert ("workplaces", "РМ-0101") in entities


def test_search_finds_user_by_fio(services):
    """Поиск находит пользователя по ФИО."""
    make_user(services, "sidorov")
    results = services.search.search("Иванов")
    assert any(row["entity"] == "users" and row["key"] == "sidorov" for row in results)


def test_search_requires_query(services):
    """Пустой запрос не возвращает данных."""
    assert services.search.search("  ") == []


def test_broken_control_characters_are_rejected(services):
    """Нуль-байт и другие управляющие символы не попадают в поля записи."""
    with pytest.raises(ValidationError):
        services.computers.create({
            "inventory_no": "INV-CTRL-1",
            "model": "Bad\x00Model",
            "status": "active",
        }, "tester")
    assert services.computers.get_current("INV-CTRL-1") is None


def test_consistency_report_is_clean_after_attach(services):
    """После корректной привязки нарушений нет."""
    make_workplace(services)
    make_pc(services)
    services.links.attach("РМ-0101", "pc", "INV-PC-0001", "", "tester")

    assert services.consistency.check() == []


def test_consistency_finds_orphan_link(services, database):
    """Проверка находит связь на несуществующее устройство."""
    make_workplace(services)
    workplace = database.scalar(
        "SELECT w.workplace_id FROM workplaces_data w"
        " JOIN attr_workplace_code v ON v.id = w.code_attr_id"
        " WHERE v.value_text = 'РМ-0101' AND w.valid_to IS NULL"
    )
    database.execute(
        "INSERT INTO workplace_equipment_data(workplace_id, device_id,"
        " valid_from, valid_to, created_by)"
        " VALUES (?, 99999, '2026-01-01T00:00:00.000000Z', NULL, 'tester')",
        (workplace,),
    )

    problems = services.consistency.check()
    assert any("отсутствующее устройство" in item["problem"] for item in problems)
