"""Регрессионные тесты CMDB 3.19.1: ответственный, техника РМ, веб-списки."""
from __future__ import annotations

import os
import secrets

import pytest

from services import AppServices
from utils.errors import ValidationError
from utils.validators import EQUIPMENT_LABELS

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from web.main import create_app  # noqa: E402

ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"


class CsrfClient(TestClient):
    def _csrf(self) -> str:
        try:
            rows = self.app.state.database.query(
                "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
                " ORDER BY created_at DESC LIMIT 1"
            )
        except Exception:  # noqa: BLE001
            return ""
        return str(rows[0][0]) if rows else ""

    def request(self, method, url, **kwargs):
        if str(method).upper() in ("POST", "PUT", "PATCH", "DELETE"):
            data = kwargs.get("data")
            if isinstance(data, dict):
                data = dict(data)
                data.setdefault("csrf_token", self._csrf())
                kwargs["data"] = data
        return super().request(method, url, **kwargs)


def _admin(client):
    response = client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    )
    assert response.status_code == 303
    if "/password" in response.headers.get("location", ""):
        response = client.post(
            "/password",
            data={"new_password": ADMIN_PASSWORD,
                  "repeat_password": ADMIN_PASSWORD},
        )
        assert response.status_code == 303


def _attach_all_devices(services: AppServices, workplace_code: str) -> None:
    """Привязывает к РМ по одному устройству каждого из пяти типов."""
    db = services.database
    mapping = (
        ("computers", "pc", "PC-1"),
        ("laptops", "laptop", "LT-1"),
        ("monitors", "monitor", "MON-1"),
        ("phones", "phone", "PH-1"),
        ("printers", "printer", "PRN-1"),
    )
    for entity, _kind, number in mapping:
        data = {"inventory_no": number, "status": "active"}
        if entity == "printers":
            data["model"] = "HP LaserJet"
        services.entity_service(entity).create(data, "tester")
    workplace = db.query(
        "SELECT row_id FROM workplaces WHERE code = ?"
        " AND valid_to IS NULL AND IFNULL(is_draft, 0) = 0",
        (workplace_code,),
    )[0]
    for _entity, kind, number in mapping:
        device = db.query(
            "SELECT device_id FROM devices WHERE inventory_no = ?"
            " AND valid_to IS NULL AND IFNULL(is_draft, 0) = 0",
            (number,),
        )[0]
        db.execute(
            "INSERT INTO workplace_equipment_data"
            " (workplace_id, device_id, valid_from, valid_to, created_by)"
            " VALUES (?, ?, ?, ?, ?)",
            (int(workplace["row_id"]), int(device["device_id"]),
             "2026-01-01", None, "tester"),
        )


# --- Пункт 5: ответственный ------------------------------------------------

def test_user_ensure_by_name_finds_and_creates(services):
    services.users.create(
        {"login": "ivanov", "fio": "Иванов Иван", "status": "active"},
        "tester",
    )
    assert services.users.find_by_name("Иванов Иван") == "ivanov"
    assert services.users.ensure_by_name("иванов иван") == "ivanov"
    assert services.users.ensure_by_name("IVANOV") == "ivanov"
    assert services.users.ensure_by_name("") == ""

    login = services.users.ensure_by_name("Петров Пётр")
    assert login and login != "ivanov"
    employee = services.users.get_current(login)
    assert employee is not None
    assert employee["fio"] == "Петров Пётр"
    assert employee["status"] == "active"
    # Повторное имя находит уже созданного сотрудника, а не плодит дубли.
    assert services.users.ensure_by_name("Петров Пётр") == login
    assert services.users.count_current() == 2


def test_user_ensure_by_name_rejects_bad_text(services):
    with pytest.raises(ValidationError):
        services.users.ensure_by_name("12345")


# --- Пункт 4: колонка «Техника» -------------------------------------------

def test_workplace_devices_show_all_types_with_labels(services):
    services.workplaces.create(
        {"code": "РМ-1", "location": "Каб. 1", "status": "active"},
        "tester",
    )
    _attach_all_devices(services, "РМ-1")
    for rows in (services.workplaces.list_current(),
                 services.workplaces.with_equipment(limit=10)):
        assert len(rows) == 1
        devices = rows[0]["devices"]
        for kind in ("pc", "laptop", "monitor", "phone", "printer"):
            label = EQUIPMENT_LABELS[kind]
            assert label in devices, (kind, devices)
        for number in ("PC-1", "LT-1", "MON-1", "PH-1", "PRN-1"):
            assert number in devices, devices


def test_web_workplaces_list_shows_all_equipment_and_responsible(
    tmp_path, services,
):
    app = create_app(str(tmp_path / "cmdb.db"))
    client = CsrfClient(app, base_url="https://testserver",
                        follow_redirects=False)
    web_services = AppServices(app.state.database, user="tester")
    web_services.users.create(
        {"login": "ivanov", "fio": "Иванов Иван", "status": "active"},
        "tester",
    )
    web_services.workplaces.create(
        {"code": "РМ-1", "location": "Каб. 1", "user_login": "ivanov",
         "status": "active"},
        "tester",
    )
    _attach_all_devices(web_services, "РМ-1")
    _admin(client)
    page = client.get("/entity/workplaces").text
    assert "Техника" in page
    assert "Ответственный" in page
    assert "Иванов Иван" in page
    for text in ("ПК PC-1", "Ноутбук LT-1", "Монитор MON-1",
                 "Телефон PH-1", "Принтер PRN-1"):
        assert text in page, text


def test_web_workplace_responsible_new_name_clear_and_find(
    tmp_path, services,
):
    app = create_app(str(tmp_path / "cmdb.db"))
    client = CsrfClient(app, base_url="https://testserver",
                        follow_redirects=False)
    web_services = AppServices(app.state.database, user="tester")
    web_services.users.create(
        {"login": "ivanov", "fio": "Иванов Иван", "status": "active"},
        "tester",
    )
    _admin(client)
    created = client.post(
        "/entity/workplaces",
        data={"code": "РМ-2", "location": "Каб. 2", "status": "active",
              "user_login": "Петров Пётр"},
    )
    assert created.status_code == 303
    workplace = web_services.workplaces.get_current("РМ-2")
    assert workplace is not None
    login = workplace["user_login"]
    assert login and login != "Петров Пётр"
    assert web_services.users.get_current(login)["fio"] == "Петров Пётр"
    assert web_services.users.count_current() == 2

    card = client.get("/entity/workplaces/РМ-2").text
    assert "Петров Пётр" in card
    # Подсказки формы содержат и ФИО сотрудника, и уже введённое значение.
    assert "Иванов Иван" in card
    new_form = client.get("/entity/workplaces/new/form").text
    assert "Петров Пётр" in new_form
    assert "Иванов Иван" in new_form

    # Выбор существующего ФИО повторно использует того же сотрудника.
    updated = client.post(
        "/entity/workplaces/РМ-2",
        data={"location": "Каб. 2", "status": "active",
              "user_login": "Петров Пётр"},
    )
    assert updated.status_code == 303
    assert web_services.workplaces.get_current("РМ-2")["user_login"] == login
    assert web_services.users.count_current() == 2

    # Пустое значение снимает ответственного.
    cleared = client.post(
        "/entity/workplaces/РМ-2",
        data={"location": "Каб. 2", "status": "active", "user_login": ""},
    )
    assert cleared.status_code == 303
    assert web_services.workplaces.get_current("РМ-2")["user_login"] is None
