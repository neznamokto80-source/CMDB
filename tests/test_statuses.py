"""Тесты справочника статусов: области применения и правка из интерфейса."""
from __future__ import annotations

import pytest

from utils import validators
from utils.errors import ConflictError, ValidationError
from utils.fields import status_options


def test_default_catalog_has_scopes(services):
    """Начальный справочник заполнен и у каждого статуса есть область."""
    items = {row["code"]: row for row in services.statuses.list_items()}
    assert items["active"]["applies_to"] == "all"
    assert items["repair"]["applies_to"] == "equipment"
    assert items["storage"]["applies_to"] == "equipment"
    assert items["fired"]["applies_to"] == "user"


def test_status_must_match_entity_scope(services):
    """Чужой статус не сохраняется: «Уволен» — сотрудник, «В ремонте» — техника."""
    with pytest.raises(ValidationError):
        services.users.create({"login": "ivanov", "status": "repair"}, "tester")
    with pytest.raises(ValidationError):
        services.computers.create({"inventory_no": "INV-1", "status": "fired"}, "tester")

    services.users.create({"login": "ivanov", "status": "fired"}, "tester")
    services.computers.create({"inventory_no": "INV-1", "status": "repair"}, "tester")
    assert services.users.get_current("ivanov")["status"] == "fired"
    assert services.computers.get_current("INV-1")["status"] == "repair"


def test_new_status_is_available_in_its_scope(services):
    """Добавленный статус сразу доступен и сохраняется в записи."""
    services.statuses.create("rent", "В аренде", "equipment")

    assert ("rent", "В аренде") in services.statuses.choices("equipment")
    assert ("rent", "В аренде") not in services.statuses.choices("user")

    services.computers.create({"inventory_no": "INV-2", "status": "rent"}, "tester")
    assert services.computers.get_current("INV-2")["status"] == "rent"
    assert validators.status_label("rent") == "В аренде"


def test_status_used_by_record_cannot_be_deleted(services):
    """Занятый статус удалить нельзя, подпись меняется."""
    services.computers.create({"inventory_no": "INV-3", "status": "repair"}, "tester")
    item = next(
        row for row in services.statuses.list_items() if row["code"] == "repair"
    )
    assert item["usage"] == 1

    with pytest.raises(ConflictError):
        services.statuses.delete(int(item["status_id"]))

    services.statuses.update(int(item["status_id"]), "В ремонте (сервис)", "equipment")
    assert validators.status_label("repair") == "В ремонте (сервис)"
    services.statuses.update(int(item["status_id"]), "В ремонте", "equipment")


def test_scope_narrowing_reports_records(services):
    """Сужение области показывает записи с ставшим чужим статусом."""
    services.users.create({"login": "ivanov", "status": "active"}, "tester")
    # Старые данные: статус техники стоит у сотрудника до проверки областей.
    services.database.execute(
        "UPDATE users_data SET status = 'storage' WHERE user_id ="
        " (SELECT user_id FROM users WHERE login = 'ivanov')"
    )
    item = next(
        row for row in services.statuses.list_items() if row["code"] == "storage"
    )
    status_id = int(item["status_id"])

    # Пока статус годится для любого объекта, противоречий нет.
    services.statuses.update(status_id, "На складе", "all", force=True)
    assert services.statuses.conflicts(status_id, "all") == []

    # «На складе» оставляем только для техники — у сотрудника он чужой.
    conflicts = services.statuses.conflicts(status_id, "equipment")
    assert len(conflicts) == 1
    assert conflicts[0]["entity"] == "users"
    assert conflicts[0]["keys"] == ["ivanov"]
    assert conflicts[0]["total"] == 1

    # Без подтверждения изменение не проходит.
    with pytest.raises(ConflictError):
        services.statuses.update(status_id, "На складе", "equipment")
    # Подтверждение пользователя (force) сохраняет изменение.
    assert services.statuses.update(
        status_id, "На складе", "equipment", force=True
    ) is True


def test_status_comment_is_saved(services):
    """У статуса есть комментарий: он сохраняется и меняется."""
    status_id = services.statuses.create(
        "rent", "В аренде", "equipment", "Выдаётся по договору аренды"
    )
    item = services.statuses.repo.get(status_id)
    assert item["comment"] == "Выдаётся по договору аренды"

    services.statuses.update(
        status_id, "В аренде", "equipment", comment="Новый текст"
    )
    assert services.statuses.repo.get(status_id)["comment"] == "Новый текст"

    services.statuses.update(status_id, "В аренде", "equipment", comment="")
    assert services.statuses.repo.get(status_id)["comment"] is None


def test_record_comment_is_saved(services):
    """Комментарий есть у каждой записи: у пользователя и у техники."""
    services.users.create(
        {"login": "ivanov", "comment": "Кабинет 101"}, "tester"
    )
    services.computers.create(
        {"inventory_no": "INV-1", "comment": "Требует замены ОЗУ"}, "tester"
    )

    assert services.users.get_current("ivanov")["comment"] == "Кабинет 101"
    assert (
        services.computers.get_current("INV-1")["comment"] == "Требует замены ОЗУ"
    )

    services.computers.update("INV-1", {"comment": "ОЗУ заменена"}, "tester")
    assert services.computers.get_current("INV-1")["comment"] == "ОЗУ заменена"


def test_unused_status_is_deleted(services):
    """Свободный статус помечается удалённым, но строка остаётся в БД."""
    status_id = services.statuses.create("test_only", "Для проверки", "user")
    assert "test_only" in validators.STATUS_LABELS

    services.statuses.delete(status_id)
    assert "test_only" not in validators.STATUS_LABELS
    assert "test_only" not in [
        row["code"] for row in services.statuses.list_items()
    ]
    row = services.database.query_one(
        "SELECT deleted FROM statuses WHERE code = 'test_only'"
    )
    assert int(row["deleted"]) == 1

    # Повторное добавление возвращает ту же строку, а не создаёт новую.
    again = services.statuses.create("test_only", "Снова", "user")
    assert again == status_id
    assert "test_only" in [
        row["code"] for row in services.statuses.list_items()
    ]


def test_deleted_status_is_system_and_hidden(services):
    """Служебный статус «Удалён» есть в справочнике, но не в выборах."""
    items = {row["code"]: row for row in services.statuses.list_items()}
    assert items["deleted"]["is_system"] == 1
    assert items["deleted"]["scope_label"] == "Любой объект"

    codes = [code for code, _label in services.statuses.choices()]
    assert "deleted" not in codes
    # В формах его тоже нет, хотя подпись нужна для истории.
    assert "deleted" not in [code for code, _label in status_options()]
    assert validators.status_label("deleted") == "Удалён"


def test_delete_marks_status_and_hides_record(services):
    """Удаление ставит статус в БД, строка остаётся, в списках её нет."""
    services.computers.create(
        {"inventory_no": "INV-1", "model": "Dell", "comment": "в работе"},
        "tester",
    )
    services.computers.soft_delete("INV-1", "tester")

    assert services.computers.get_current("INV-1") is None
    assert [row["inventory_no"] for row in services.computers.list_current()] == []

    row = services.database.query_one(
        "SELECT status, valid_to, comment FROM computers"
        " WHERE inventory_no = 'INV-1'"
    )
    assert row is not None
    assert row["status"] == "deleted"
    assert row["valid_to"] is not None
    assert row["comment"] == "в работе"

    # Имя снова свободно, а история удалённой версии остаётся.
    services.computers.create({"inventory_no": "INV-1", "model": "HP"}, "tester")
    history = services.computers.get_history("INV-1")
    assert len(history) == 2
    assert any(row["status"] == "deleted" for row in history)
