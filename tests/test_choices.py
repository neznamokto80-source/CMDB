"""Тесты выпадающих списков: ответственный, кабинет, справочники."""
from __future__ import annotations

from ui.widgets.field_options import field_values
from utils.fields import field_map


def test_owner_field_lists_users(services):
    """«Кто отвечает за технику» — список ФИО пользователей."""
    services.users.create({"login": "ivanov", "fio": "Иванов Иван"})
    services.users.create({"login": "petrov", "fio": "Петров Пётр"})
    for entity in ("computers", "laptops", "monitors"):
        field = field_map(entity)["owner"]
        assert field.source == "users"
        assert field_values(services, entity, field) == [
            "Иванов Иван",
            "Петров Пётр",
        ]


def test_owner_list_has_no_duplicates(services):
    """Одинаковые ФИО попадают в список один раз."""
    services.users.create({"login": "ivanov", "fio": "Иванов Иван"})
    services.users.create({"login": "ivanov2", "fio": "иванов иван"})
    field = field_map("computers")["owner"]
    assert len(field_values(services, "computers", field)) == 1


def test_cabinet_field_lists_rooms(services):
    """Кабинет — список помещений из общей таблицы attr_room."""
    repo = services.values_dict.repo
    repo.add("computers", "cabinet", "Кабинет 101")
    # Помещение РМ попадает в тот же список: таблица attr_room общая.
    repo.add("workplaces", "location", "Корпус 2, кабинет 305")
    field = field_map("computers")["cabinet"]
    assert field.source == "rooms"
    rooms = field_values(services, "computers", field)
    assert "Кабинет 101" in rooms
    assert "Корпус 2, кабинет 305" in rooms


def test_empty_dictionary_gives_empty_list(services):
    """Пустой справочник — пустой список, а не ошибка."""
    field = field_map("computers")["cabinet"]
    assert field_values(services, "computers", field) == []


def test_text_field_lists_attribute_values(services):
    """Обычное поле берёт значения из своего справочника."""
    services.computers.create({"inventory_no": "PC-0001", "model": "Dell 7010"})
    field = field_map("computers")["model"]
    assert field_values(services, "computers", field) == ["Dell 7010"]
