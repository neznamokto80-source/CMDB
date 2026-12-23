from __future__ import annotations

import pytest

from db.connection import Database, ensure_database
from services import AppServices


@pytest.fixture()
def services(tmp_path):
    path = tmp_path / "t.db"
    ensure_database(path)
    db = Database(path)
    yield AppServices(db, user="tester", lenient_codes=False)
    db.close()


def test_responsible_new_name_is_saved(services):
    login = services.users.ensure_by_name("Петров Пётр", "tester")
    assert login
    assert services.users.get_current(login)["fio"] == "Петров Пётр"
    # Повторный ввод того же имени (другой регистр) не создаёт дубль.
    assert services.users.ensure_by_name("петров пётр", "tester") == login
    # Пустое значение снимает ответственного.
    assert services.users.ensure_by_name("", "tester") == ""


def test_department_rename_in_place_and_case_duplicate(services):
    aid, created = services.values_dict.add_code("department", "Отдел А", ["user"])
    assert created is True
    # Регистр не считается дублем той же записи.
    assert services.values_dict.update_code("department", aid, "ОТДЕЛ А", ["user"]) is True
    item = next(x for x in services.values_dict.items_by_code("department") if x["value_id"] == aid)
    assert item["value"] == "ОТДЕЛ А"

    aid2, _ = services.values_dict.add_code("department", "Отдел Б", ["user"])
    with pytest.raises(Exception):
        services.values_dict.update_code("department", aid, "отдел б", ["user"])


def test_serial_case_change_updates_and_duplicate_blocked(services):
    services.computers.create(
        {"inventory_no": "PC-1", "serial_no": "sn-abc", "status": "active"},
        "tester",
    )
    services.computers.update("PC-1", {"serial_no": "SN-ABC"}, "tester")
    assert services.computers.get_current("PC-1")["serial_no"] == "SN-ABC"

    services.computers.create(
        {"inventory_no": "PC-2", "serial_no": "other", "status": "active"},
        "tester",
    )
    with pytest.raises(Exception):
        services.computers.update("PC-2", {"serial_no": "SN-ABC"}, "tester")
