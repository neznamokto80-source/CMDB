"""Матрица доступа: роль × объект × действие.

Проверки прав собраны в `web/access.py`. Роль «просмотр» не делает ни одного
POST. Чужая запись выглядит как отсутствующая: ответ 404, а не 403.
"""
from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from services.auth_service import AuthService  # noqa: E402
from web import access  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = "test-secret-key-0123456789"
PASSWORD = "Chief-Pass-2026!"


def test_matrix():
    """Таблица ролей и действий."""
    assert access.allowed({"role": "admin"}, "read")
    assert access.allowed({"role": "admin"}, "write")
    assert access.allowed({"role": "admin"}, "admin")
    assert access.allowed({"role": "editor"}, "read")
    assert access.allowed({"role": "editor"}, "write")
    assert access.denied({"role": "editor"}, "admin")
    assert access.allowed({"role": "viewer"}, "read")
    assert access.denied({"role": "viewer"}, "write")
    assert access.denied({"role": "viewer"}, "admin")
    assert access.denied(None, "read")
    assert access.post_denied({"role": "viewer"}, "POST") is True
    assert access.post_denied({"role": "viewer"}, "GET") is False


def _client(tmp_path) -> TestClient:
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url="https://testserver",
                      follow_redirects=False)


def _csrf(client: TestClient) -> str:
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )
    return str(rows[0][0]) if rows else ""


def _login(client: TestClient, login: str, password: str) -> None:
    assert client.post("/login", data={"login": login, "password": password}
                       ).status_code == 303


def test_viewer_has_no_post(tmp_path):
    """Роль «просмотр»: любой POST — 403."""
    client = _client(tmp_path)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add("guest", "View-Pass-2026", "viewer")
    _login(client, "guest", "View-Pass-2026")
    token = _csrf(client)
    endpoints = (
        "/entity/computers",
        "/entity/computers/INV-1",
        "/entity/computers/INV-1/delete",
        "/entity/computers/INV-1/attach",
        "/entity/computers/INV-1/restore",
        "/inventory/start",
        "/software",
        "/licenses",
        "/accounts",
    )
    for url in endpoints:
        response = client.post(url, data={"csrf_token": token})
        assert response.status_code == 403, url


def test_editor_cannot_open_admin_pages(tmp_path):
    client = _client(tmp_path)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add("boss", "Editor-Pass-2026", "editor")
    _login(client, "boss", "Editor-Pass-2026")
    for url in ("/accounts", "/server"):
        assert client.get(url).status_code == 403, url


def test_foreign_department_is_404(tmp_path):
    """Чужая запись не раскрывается: 404 вместо 403."""
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    auth.add("buh", "Finance-Pass-2026", "editor", department="Бухгалтерия")
    auth.add("it", "System-Pass-2026", "editor", department="ИТ")
    services = AppServices(database, user="setup")
    services.users.create({"login": "ivan", "fio": "Иванов Иван",
                           "department": "Бухгалтерия"})
    services.computers.create({"inventory_no": "INV-BUH-1",
                               "owner": "Иванов Иван"})

    _login(client, "it", "System-Pass-2026")
    assert client.get("/entity/computers/INV-BUH-1").status_code == 404
    assert client.get("/entity/computers/INV-BUH-1/history").status_code == 404

    _login(client, "buh", "Finance-Pass-2026")
    assert client.get("/entity/computers/INV-BUH-1").status_code == 200


def test_admin_sees_all_departments(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    services = AppServices(database, user="setup")
    services.users.create({"login": "ivan", "fio": "Иванов Иван",
                           "department": "Бухгалтерия"})
    services.computers.create({"inventory_no": "INV-ADM-1",
                               "owner": "Иванов Иван"})
    assert client.post("/login", data={"login": "admin", "password": ""}
                       ).status_code == 303
    token = _csrf(client)
    assert client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": token,
    }).status_code == 303
    assert client.get("/entity/computers/INV-ADM-1").status_code == 200


def test_requester_only_portal(tmp_path):
    """Роль requester видит только портал, остальное — 403."""
    client = _client(tmp_path)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add("requester", "Chief-Pass-2026!", "requester")
    _login(client, "requester", "Chief-Pass-2026!")
    for url in ("/overview", "/accounts", "/server", "/entity/computers",
                "/tickets", "/api/overview"):
        assert client.get(url).status_code == 403, url
    assert client.get("/portal").status_code == 200
