"""Защита форм от подделки: номер сеанса и проверка Origin/Referer.

Форма без номера, форма с чужим номером и форма с чужим Origin получают
403, а событие попадает в журнал. Вход и выход проверять не нужно.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = secrets.token_urlsafe(32)
PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url="https://testserver",
                      follow_redirects=False)


def _token(client: TestClient) -> str:
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )
    return str(rows[0][0]) if rows else ""


def _login(client: TestClient) -> None:
    assert client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    ).status_code == 303
    assert client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": _token(client),
    }).status_code == 303


def _events(client: TestClient) -> list[str]:
    rows = client.app.state.database.query(
        "SELECT event_type FROM auth_events ORDER BY event_id DESC LIMIT 20"
    )
    return [str(row["event_type"]) for row in rows]


def test_form_without_token_is_rejected(client):
    _login(client)
    response = client.post("/entity/computers", data={"inventory_no": "INV-1"})
    assert response.status_code == 403
    assert "request_blocked" in _events(client)


def test_form_with_foreign_token_is_rejected(client):
    _login(client)
    response = client.post("/entity/computers",
                           data={"inventory_no": "INV-1",
                                 "csrf_token": "foreign-token"})
    assert response.status_code == 403


def test_form_with_foreign_origin_is_rejected(client):
    _login(client)
    response = client.post(
        "/entity/computers",
        data={"inventory_no": "INV-1", "csrf_token": _token(client)},
        headers={"Origin": "http://evil.example"},
    )
    assert response.status_code == 403


def test_form_with_own_origin_and_token_is_accepted(client):
    _login(client)
    newbie_password = "Fresh-" + secrets.token_hex(8) + "!aA1"
    response = client.post(
        "/accounts",
        data={"login": "newbie", "password": newbie_password,
              "role": "viewer", "csrf_token": _token(client)},
        headers={"Origin": "https://testserver"},
    )
    assert response.status_code == 303, response.text[:400]


def test_forms_on_page_carry_token(client):
    _login(client)
    page = client.get("/accounts").text
    assert "name='csrf_token'" in page
    assert _token(client) in page


def test_login_with_foreign_origin_is_rejected(client):
    """Источник проверяется и у входа: чужой сайт не подставит форму."""
    response = client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
        headers={"Origin": "http://evil.example"},
    )
    assert response.status_code == 403


def test_login_and_logout_need_no_token(client):
    """Вход — без номера формы; выход — только с номером формы."""
    assert client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    ).status_code == 303
    assert client.post("/logout").status_code == 403
    assert client.post("/logout",
                       data={"csrf_token": _token(client)}).status_code == 303
