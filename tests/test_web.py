"""Тесты веб-версии на базе приложения.

Веб-версия и программа работают с одним файлом SQLite и одними таблицами:
техника, пользователи, история версий, журнал. Здесь проверяется вход, права
по подразделениям, правка с проверкой версии и история.
"""
from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from web.main import create_app  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    """Приложение веб-версии на отдельном файле базы приложения."""
    return create_app(str(tmp_path / "cmdb.db"))


@pytest.fixture()
def client(app):
    return TestClient(app, follow_redirects=False)


@pytest.fixture()
def services(app):
    """Сервисы приложения на той же базе: данные общие."""
    return AppServices(app.state.database, user="setup")


def _login(client: TestClient, login: str, password: str = ""):
    return client.post("/login", data={"login": login, "password": password})


def _admin(client: TestClient):
    response = _login(client, "admin", "")
    assert response.status_code == 303


def test_uses_application_database(client, app, services):
    """Веб-версия открывает базу приложения: таблицы те же."""
    _admin(client)
    assert app.state.db_path.exists()
    names = {
        str(row[0])
        for row in app.state.database.query(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    for name in ("devices_data", "users_data", "workplaces_data",
                 "audit_log", "app_users"):
        assert name in names
    assert "web_devices" not in names


def test_login_is_required(client):
    """Без входа страницы не показываются."""
    response = client.get("/devices")
    assert response.status_code == 200
    assert "Вход" in response.text
    assert client.get("/api/devices").status_code == 401


def test_first_login_is_admin_without_password(client):
    """Первый вход: admin, поле пароля пустое."""
    assert _login(client, "admin", "").status_code == 303
    assert client.get("/devices").status_code == 200


def test_wrong_password_is_rejected(client):
    """Неверный пароль не пускает."""
    assert _login(client, "admin", "wrong-password").status_code == 401


def test_device_created_in_web_is_in_application(client, services):
    """Техника, добавленная в браузере, видна сервисам приложения."""
    services.users.create({"login": "user001", "fio": "Иванов Иван",
                           "department": "Бухгалтерия"})
    _admin(client)
    response = client.post(
        "/devices",
        data={
            "inventory_no": "INV-WEB-1",
            "device_type": "pc",
            "model": "Dell",
            "serial_no": "SN-1",
            "owner": "Иванов Иван",
            "cabinet": "101",
            "status": "active",
        },
    )
    assert response.status_code == 303
    current = services.computers.get_current("INV-WEB-1")
    assert current is not None
    assert current["model"] == "Dell"
    assert current["owner"] == "Иванов Иван"
    assert "INV-WEB-1" in client.get("/devices").text
    assert client.get("/api/devices").json()["count"] == 1


def test_device_from_application_is_visible(client, services):
    """Техника, добавленная в программе, видна в браузере."""
    services.computers.create({"inventory_no": "INV-APP-1", "model": "HP"})
    _admin(client)
    assert "INV-APP-1" in client.get("/devices").text


def test_update_uses_application_history(client, services):
    """Правка в браузере создаёт версию, история видна в обоих местах."""
    services.computers.create({"inventory_no": "INV-HIST-1", "model": "Dell"})
    current = services.computers.get_current("INV-HIST-1")
    _admin(client)
    response = client.post(
        "/devices/INV-HIST-1",
        data={
            "model": "HP",
            "status": "active",
            "version": str(current["valid_from"]),
        },
    )
    assert response.status_code == 303
    assert services.computers.get_current("INV-HIST-1")["model"] == "HP"
    history = services.computers.get_history("INV-HIST-1")
    assert len(history) >= 2

    page = client.get("/history/INV-HIST-1")
    assert page.status_code == 200
    assert "Dell" in page.text
    assert "HP" in page.text


def test_update_rejects_stale_version(client, services):
    """Сохранение из устаревшей формы не затирает чужую правку."""
    services.computers.create({"inventory_no": "INV-VER-1", "model": "Dell"})
    current = services.computers.get_current("INV-VER-1")
    version = str(current["valid_from"])
    _admin(client)
    data = {"model": "HP", "status": "active", "version": version}
    assert client.post("/devices/INV-VER-1", data=data).status_code == 303

    stale = client.post(
        "/devices/INV-VER-1",
        data={"model": "Lenovo", "status": "active", "version": version},
    )
    assert stale.status_code == 409
    assert services.computers.get_current("INV-VER-1")["model"] == "HP"


def test_editor_sees_only_own_department(client, services, app):
    """Редактор видит технику своего подразделения и без ответственного."""
    services.users.create({"login": "buh1", "fio": "Иванов Иван",
                           "department": "Бухгалтерия"})
    services.users.create({"login": "it1", "fio": "Петров Пётр",
                           "department": "ИТ"})
    services.computers.create({"inventory_no": "INV-BUH-1", "owner": "Иванов Иван"})
    services.computers.create({"inventory_no": "INV-IT-1", "owner": "Петров Пётр"})
    services.computers.create({"inventory_no": "INV-SHARED-1"})

    app.state.auth.add("buh", "secret1", "editor", department="Бухгалтерия")

    _login(client, "buh", "secret1")
    listing = client.get("/devices").text
    assert "INV-BUH-1" in listing
    assert "INV-SHARED-1" in listing
    assert "INV-IT-1" not in listing

    users = client.get("/users").text
    assert "it1" not in users
    assert "buh1" in users


def test_viewer_cannot_create(client, app):
    """Роль «просмотр» не добавляет технику."""
    app.state.auth.add("guest", "secret2", "viewer")
    _login(client, "guest", "secret2")
    response = client.post("/devices", data={"inventory_no": "INV-X"})
    assert response.status_code == 403


def test_accounts_page_is_admin_only(client, app):
    """Учётные записи видит только администратор."""
    app.state.auth.add("boss", "secret3", "editor")
    _login(client, "boss", "secret3")
    assert client.get("/accounts").status_code == 403


def test_shared_login_between_web_and_application(client, app, services):
    """Логин один: пароль, заданный в браузере, работает и для приложения."""
    account = next(
        item for item in app.state.auth.list_users() if item["login"] == "admin"
    )
    _admin(client)
    assert client.post(
        f"/accounts/{account['id']}/password", data={"password": "newpass1"}
    ).status_code == 303
    client.post("/logout")
    assert _login(client, "admin", "").status_code == 401
    assert _login(client, "admin", "newpass1").status_code == 303

    # Приложение проверяет тот же пароль той же функцией.
    assert services.auth.authenticate("admin", "newpass1") is not None
