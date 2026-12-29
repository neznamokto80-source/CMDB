"""Тесты разделения веба на ядро CMDB и модуль ITSM."""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from services.auth_service import AuthService
from web.main import create_app
from web.security import WebSettings


SECRET = secrets.token_urlsafe(32)
ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
PASSWORD = "Req-" + secrets.token_hex(8) + "!aA1"


def _client(tmp_path, portal_enabled, monkeypatch):
    if portal_enabled:
        monkeypatch.setenv("CMDB_PORTAL_ENABLED", "1")
    else:
        monkeypatch.setenv("CMDB_PORTAL_ENABLED", "0")
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def _csrf(client):
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0 "
        "ORDER BY created_at DESC LIMIT 1"
    )
    return str(rows[0][0]) if rows else ""


def _admin(client):
    response = client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    )
    assert response.status_code == 303
    if "/password" in response.headers.get("location", ""):
        token = _csrf(client)
        response = client.post(
            "/password",
            data={"new_password": ADMIN_PASSWORD,
                  "repeat_password": ADMIN_PASSWORD,
                  "csrf_token": token},
            headers={"x-csrf-token": token},
        )
        assert response.status_code == 303
    response = client.post("/login", data={"login": "admin",
                                         "password": ADMIN_PASSWORD})
    assert response.status_code == 303


def test_disabled_portal_hides_itsm_routes(tmp_path, monkeypatch):
    client = _client(tmp_path, False, monkeypatch)
    _admin(client)
    for url in ("/tickets", "/itsm/groups", "/portal", "/portal/new",
                "/portal/tickets"):
        assert client.get(url).status_code == 404, url
    # Ядро работает.
    for url in ("/overview", "/software", "/entity/computers", "/health"):
        assert client.get(url).status_code == 200, url
    # Пункт меню ITSM скрыт.
    page = client.get("/overview").text
    assert "Заявки и изменения" not in page
    assert "Рабочие группы и SLA" not in page


def test_enabled_portal_keeps_itsm_routes(tmp_path, monkeypatch):
    client = _client(tmp_path, True, monkeypatch)
    _admin(client)
    for url in ("/tickets", "/itsm/groups"):
        assert client.get(url).status_code == 200, url
    page = client.get("/overview").text
    assert "Заявки и изменения" in page
    assert "Рабочие группы и SLA" in page


def test_disabled_portal_requester_cannot_login(tmp_path, monkeypatch):
    client = _client(tmp_path, False, monkeypatch)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add("requester", PASSWORD, "requester")
    response = client.post("/login", data={"login": "requester",
                                          "password": PASSWORD})
    assert response.status_code == 403
    assert client.get("/portal").status_code == 404
