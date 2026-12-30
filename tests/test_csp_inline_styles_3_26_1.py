"""CSP и встроенные стили (3.26.1): разметка без атрибута style.

Заголовок style-src пропускает только стили с номером страницы.
Атрибут style в разметке браузер отбрасывает: поля формы правки
перестают занимать всю ширину, кнопки ломают сетку. Проверяем, что
страницы не содержат style=, а нужные классы есть в разметке.
"""
from __future__ import annotations

import os
import re
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from web.main import create_app  # noqa: E402

ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
REQUESTER_PASSWORD = "Portal-" + secrets.token_hex(8) + "!aA1"


class ApiClient(TestClient):
    def _csrf(self) -> str:
        try:
            rows = self.app.state.database.query(
                "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
                " ORDER BY created_at DESC LIMIT 1"
            )
        except Exception:
            return ""
        return str(rows[0][0]) if rows else ""

    def request(self, method, url, **kwargs):
        if str(method).upper() in ("POST", "PUT", "PATCH", "DELETE"):
            token = self._csrf()
            headers = dict(kwargs.get("headers") or {})
            headers.setdefault("x-csrf-token", token)
            kwargs["headers"] = headers
            data = kwargs.get("data")
            if isinstance(data, dict):
                data = dict(data)
                data.setdefault("csrf_token", token)
                kwargs["data"] = data
        return super().request(method, url, **kwargs)


@pytest.fixture()
def app(tmp_path):
    return create_app(str(tmp_path / "cmdb.db"))


@pytest.fixture()
def client(app):
    return ApiClient(app, base_url="https://testserver",
                     follow_redirects=False)


@pytest.fixture()
def services(app):
    return AppServices(app.state.database, user="setup")


def _admin(client: TestClient) -> None:
    response = client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    )
    if response.status_code == 401:
        # Пароль уже сменён при первом входе в этом тесте.
        response = client.post(
            "/login",
            data={"login": "admin", "password": ADMIN_PASSWORD},
        )
    assert response.status_code == 303
    if "/password" in response.headers.get("location", ""):
        response = client.post(
            "/password",
            data={"new_password": ADMIN_PASSWORD,
                  "repeat_password": ADMIN_PASSWORD},
        )
        assert response.status_code == 303


def _make_requester(services, login, user_login):
    services.users.create({"login": user_login, "fio": "Тестовый Пользователь"})
    services.auth.add(login, REQUESTER_PASSWORD, "requester",
                      full_name="Тестовый Пользователь")
    app_user = services.database.query_one(
        "SELECT id FROM app_users WHERE login = ?", (login,)
    )
    cmdb_user = services.database.query_one(
        "SELECT user_id FROM users WHERE login = ? AND valid_to IS NULL",
        (user_login,),
    )
    services.auth.link_user(int(app_user["id"]), int(cmdb_user["user_id"]),
                            actor="admin")


def _no_inline_style(response, url: str) -> None:
    assert response.status_code == 200, url
    # Атрибут style= не должен попадать в разметку: CSP его отбрасывает.
    assert not re.search(r"\sstyle\s*=", response.text), url
    policy = response.headers.get("Content-Security-Policy", "")
    assert "style-src" in policy
    assert "unsafe-inline" not in policy


def test_admin_pages_have_no_inline_styles(client, services):
    _admin(client)
    for url in ("/settings", "/tickets", "/org", "/accounts",
                "/entity/computers/import", "/entity/computers"):
        _no_inline_style(client.get(url), url)
    assert "class='span-all'" in client.get("/tickets").text
    assert "class='check-label'" in client.get("/settings").text


def test_portal_pages_have_no_inline_styles(client, services):
    _admin(client)
    _make_requester(services, "req1", "user001")
    client.post("/logout")
    assert client.post("/login", data={
        "login": "req1", "password": REQUESTER_PASSWORD,
    }).status_code == 303
    catalog = client.get("/api/portal/catalog").json()["items"]
    item = next(x for x in catalog if x["code"] == "request")
    created = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]), "title": "Тема",
        "description": "Описание",
    })
    assert created.status_code == 201, created.text
    number = created.json()["interaction"]["ticket_number"]

    new_page = client.get(f"/portal/tickets/{number}")
    _no_inline_style(new_page, f"/portal/tickets/{number}")
    assert new_page.text.count("class='span-all'") >= 2
    _no_inline_style(client.get("/portal/new"), "/portal/new")
    _no_inline_style(client.get("/portal/tickets"), "/portal/tickets")
    _no_inline_style(client.get("/portal"), "/portal")

    # Решённая заявка: кнопки решения стоят в одной строке.
    services.itsm.change_status(number, "resolved", message="Готово")
    resolved = client.get(f"/portal/tickets/{number}")
    _no_inline_style(resolved, f"/portal/tickets/{number}")
    assert "class='inline-form'" in resolved.text
    assert "class='inline-actions'" in resolved.text

    # Страница поддержки: форма возврата и кнопки действий.
    client.post("/logout")
    _admin(client)
    support = client.get(f"/tickets/{number}")
    _no_inline_style(support, f"/tickets/{number}")
    assert "class='inline-form'" in support.text
    assert "class='inline-actions'" in support.text
