"""Паритет веба и GUI: импорт, массовые операции, передача дел, Excel."""
from __future__ import annotations

import io
import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from utils.importer import template_headers  # noqa: E402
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


@pytest.fixture()
def app(tmp_path):
    return create_app(str(tmp_path / "cmdb.db"))


@pytest.fixture()
def client(app):
    return CsrfClient(app, base_url="https://testserver",
                      follow_redirects=False)


@pytest.fixture()
def services(app):
    return AppServices(app.state.database, user="setup")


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


def test_list_has_gui_buttons(client, services):
    services.computers.create({"inventory_no": "PC-1", "model": "Dell"})
    services.users.create({"login": "user1", "fio": "Иванов Иван"})
    _admin(client)
    page = client.get("/entity/computers").text
    for label in ("Импорт", "Массовые", "Экспорт Excel", "Экспорт CSV",
                  "Состояние на дату", "Печать наклеек"):
        assert label in page, label
    assert "Передать дела" not in page
    users_page = client.get("/entity/users").text
    assert "Передать дела" in users_page


def test_overview_matches_gui_design(client, services):
    services.computers.create({"inventory_no": "PC-0001", "model": "Dell"})
    services.users.create({"login": "user1", "fio": "Иванов Иван"})
    _admin(client)
    page = client.get("/overview").text
    for text in ("Обзор", "Сводка по оборудованию, рабочим местам и пользователям",
                 "Всего оборудования", "В эксплуатации", "На складе",
                 "В ремонте", "Рабочие места", "Пользователи",
                 "Распределение оборудования по статусам",
                 "Последние изменения", "Последние действия пользователей",
                 "Быстрые действия", "Добавить компьютер"):
        assert text in page, text


def test_export_excel_returns_workbook(client, services):
    services.computers.create({"inventory_no": "PC-0001", "model": "HP"})
    _admin(client)
    response = client.get("/entity/computers/export.xlsx")
    assert response.status_code == 200
    assert "spreadsheetml" in response.headers["content-type"]
    openpyxl = pytest.importorskip("openpyxl")
    workbook = openpyxl.load_workbook(io.BytesIO(response.content))
    rows = list(workbook.active.iter_rows(values_only=True))
    assert rows[0][0] == "Ключ"
    assert any("PC-0001" in [str(cell) for cell in row] for row in rows[1:])


def test_import_csv_adds_record(client, services):
    headers = template_headers("computers")
    lines = [";".join(headers)]
    values = {name: "" for name in headers}
    values["Инвентарный №"] = "PC-IMP-1"
    values["Модель"] = "Lenovo"
    lines.append(";".join(values[name] for name in headers))
    payload = ("\n".join(lines) + "\n").encode("utf-8-sig")
    _admin(client)
    page = client.get("/entity/computers/import")
    assert page.status_code == 200 and "Загрузить" in page.text
    response = client.post(
        "/entity/computers/import",
        data={"csrf_token": client._csrf()},
        files={"file": ("computers.csv", payload, "text/csv")},
    )
    assert response.status_code == 200
    assert "Создано: 1" in response.text
    assert services.computers.get_current("PC-IMP-1") is not None


def test_bulk_edit_changes_selected_records(client, services):
    services.computers.create({"inventory_no": "PC-B1", "model": "Dell"})
    services.computers.create({"inventory_no": "PC-B2", "model": "HP"})
    _admin(client)
    assert client.get("/entity/computers/bulk").status_code == 200
    response = client.post(
        "/entity/computers/bulk",
        data={"key": ["PC-B1", "PC-B2"], "operation": "edit",
              "field": "model", "value": "Lenovo"},
    )
    assert response.status_code == 200
    assert "Выполнено: 2" in response.text
    assert services.computers.get_current("PC-B1")["model"] == "Lenovo"
    assert services.computers.get_current("PC-B2")["model"] == "Lenovo"


def test_transfer_user_status(client, services):
    services.users.create({"login": "user1", "fio": "Иванов Иван",
                           "status": "active"})
    services.users.create({"login": "user2", "fio": "Петров Пётр",
                           "status": "active"})
    _admin(client)
    page = client.get("/entity/users/transfer")
    assert page.status_code == 200 and "Передать дела" in page.text
    response = client.post(
        "/entity/users/transfer",
        data={"user": "user1", "mode": "status", "status": "fired"},
    )
    assert response.status_code == 200
    assert "Статус: Уволен" in response.text
    assert services.users.get_current("user1")["status"] == "fired"
