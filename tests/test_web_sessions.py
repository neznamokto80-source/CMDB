"""Сеансы веб-версии: серверный сеанс, сроки, отзыв и ключ подписи.

Сеанс лежит в таблице web_sessions. Выход отзывает его на сервере, а не
только чистит cookie. Бездействие — 20 минут (администратор — 15), общий
срок — 8 часов. Без ключа подписи служба не запускается.
"""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services.web_sessions import WebSessionService  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import (  # noqa: E402
    PLACEHOLDER_SECRET,
    SecurityConfigError,
    WebSettings,
    load_settings,
)

SECRET = secrets.token_urlsafe(32)
PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"


def _settings(**kwargs) -> WebSettings:
    base = {"secret": SECRET, "password_iterations": 1000}
    base.update(kwargs)
    return WebSettings(**base)


def _client(tmp_path) -> TestClient:
    app = create_app(str(tmp_path / "cmdb.db"), settings=_settings())
    return TestClient(app, base_url="https://testserver",
                      follow_redirects=False)


def _login(client: TestClient, password: str | None = None) -> None:
    if password is None:
        password = os.environ["CMDB_ADMIN_PASSWORD"]
    response = client.post("/login", data={"login": "admin", "password": password})
    assert response.status_code == 303


def _csrf(app) -> str:
    rows = app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )
    return str(rows[0][0]) if rows else ""


def _post(client: TestClient, url: str, data: dict | None = None):
    payload = dict(data or {})
    payload.setdefault("csrf_token", _csrf(client.app))
    return client.post(url, data=payload)


def test_session_is_stored_on_server(tmp_path):
    client = _client(tmp_path)
    _login(client)
    rows = client.app.state.database.query("SELECT login, csrf_token FROM web_sessions")
    assert rows and rows[0]["login"] == "admin"
    assert rows[0]["csrf_token"]


def test_logout_revokes_session(tmp_path):
    client = _client(tmp_path)
    _login(client)
    assert client.get("/search").status_code == 303  # нужна смена пароля
    _post(client, "/password", {"new_password": PASSWORD,
                                "repeat_password": PASSWORD})
    assert client.get("/search").status_code == 200
    assert _post(client, "/logout").status_code == 303
    assert client.get("/search").status_code == 303
    rows = client.app.state.database.query(
        "SELECT revoked FROM web_sessions ORDER BY created_at DESC LIMIT 1"
    )
    assert int(rows[0]["revoked"]) == 1


def test_idle_session_expires(tmp_path):
    client = _client(tmp_path)
    _login(client)
    _post(client, "/password", {"new_password": PASSWORD,
                                "repeat_password": PASSWORD})
    assert client.get("/search").status_code == 200
    past = (datetime.now(timezone.utc) - timedelta(minutes=40)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    client.app.state.database.execute(
        "UPDATE web_sessions SET last_seen = ?", (past,)
    )
    assert client.get("/search").status_code == 303


def test_admin_idle_limit_is_shorter(tmp_path):
    service = WebSessionService(
        create_app(str(tmp_path / "cmdb.db"), settings=_settings()).state.database,
        SECRET, idle_minutes=20, admin_idle_minutes=15,
    )
    assert service.idle_limit("admin") == 15 * 60
    assert service.idle_limit("editor") == 20 * 60


def test_absolute_lifetime_ends_session(tmp_path):
    client = _client(tmp_path)
    _login(client)
    _post(client, "/password", {"new_password": PASSWORD,
                                "repeat_password": PASSWORD})
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    client.app.state.database.execute(
        "UPDATE web_sessions SET expires_at = ?", (past,)
    )
    assert client.get("/search").status_code == 303


def test_revoke_login_closes_all_sessions(database):
    service = WebSessionService(database, SECRET)
    first, _ = service.create("ivan", role="editor")
    second, _ = service.create("ivan", role="editor")
    assert service.get(first) is not None and service.get(second) is not None
    assert service.revoke_login("ivan") == 2
    assert service.get(first) is None and service.get(second) is None


def test_forged_token_is_rejected(database):
    service = WebSessionService(database, SECRET)
    token, _ = service.create("ivan", role="editor")
    session_id = token.split(".")[0]
    assert service.get(f"{session_id}.deadbeef") is None
    assert service.get("no-dot-token") is None


def test_startup_without_key_is_refused():
    with pytest.raises(SecurityConfigError):
        load_settings(environ={})
    with pytest.raises(SecurityConfigError):
        load_settings(environ={"CMDB_WEB_SECRET": PLACEHOLDER_SECRET})
    with pytest.raises(SecurityConfigError):
        load_settings(environ={"CMDB_WEB_SECRET": "short"})
    settings = load_settings(environ={"CMDB_WEB_SECRET": SECRET})
    assert settings.secret == SECRET
    assert settings.idle_minutes == 20
    assert settings.admin_idle_minutes == 15
    assert settings.absolute_hours == 8
