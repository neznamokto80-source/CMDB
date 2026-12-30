"""Возврат заявки в работу (P1, 3.26.1): только из resolved.

Заявитель возвращает свою заявку, поддержка (editor/admin) — любую.
Из closed возврат запрещён. Временные базы из фикстур.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from utils.errors import (  # noqa: E402
    AccessDeniedError, ConflictError,
)
from web.main import create_app  # noqa: E402

ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
ENG_PASSWORD = "Ed-" + secrets.token_hex(8) + "!aA1"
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
    return ApiClient(app, base_url="https://testserver", follow_redirects=False)


@pytest.fixture()
def services(app):
    return AppServices(app.state.database, user="setup")


def _admin(client: TestClient) -> None:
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


def _login(client, login, password):
    response = client.post("/login", data={"login": login, "password": password})
    assert response.status_code == 303
    return response


def _create_ticket(client, services, login, password, title):
    _login(client, login, password)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item = next(x for x in catalog if x["code"] == "request")
    response = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]), "title": title,
        "description": "Описание",
    })
    assert response.status_code == 201, response.text
    number = response.json()["interaction"]["ticket_number"]
    client.post("/logout")
    return number


def _resolve(client, services, number):
    _login(client, "editor1", ENG_PASSWORD)
    response = client.post(f"/api/tickets/{number}/status", json={
        "status": "in_progress",
    })
    if response.status_code == 409:
        pass
    response = client.post(f"/api/tickets/{number}/status", json={
        "status": "resolved", "message": "Готово",
    })
    assert response.status_code == 200, response.text
    client.post("/logout")


@pytest.fixture()
def env(client, services):
    _admin(client)
    services.auth.add("editor1", ENG_PASSWORD, "editor", full_name="Инженер")
    _make_requester(services, "req1", "user001")
    _make_requester(services, "req2", "user002")
    client.post("/logout")
    return services


def test_requester_return_own_resolved_and_closed(client, services, env):
    own = _create_ticket(client, services, "req1", REQUESTER_PASSWORD, "Моя")
    other = _create_ticket(client, services, "req2", REQUESTER_PASSWORD, "Чужая")
    _resolve(client, services, own)
    _resolve(client, services, other)

    # Своя решённая заявка: возврат через API портала и HTML-форму.
    _login(client, "req1", REQUESTER_PASSWORD)
    returned = client.post(f"/api/portal/tickets/{own}/return",
                           json={"message": "Не помогло"})
    assert returned.status_code == 200, returned.text
    assert returned.json()["status"] == "in_progress"
    assert any("Не помогло" in str(a.get("message") or "")
               for a in services.itsm.list_activities(own))

    # Заявителю закрыт раздел /api/tickets (только портал) — 403.
    assert client.post(f"/api/tickets/{own}/return", json={}).status_code == 403

    # Чужая решённая: портал — 404 (скрыта), сервис — 403.
    foreign_portal = client.post(f"/api/portal/tickets/{other}/return",
                                 json={"message": "x"})
    assert foreign_portal.status_code == 404
    with pytest.raises(AccessDeniedError):
        services.itsm.return_to_work(other, user="req1")
    assert services.itsm.get_ticket(other)["status"] == "resolved"

    # Своя решённая через HTML-форму.
    _resolve(client, services, own)
    _login(client, "req1", REQUESTER_PASSWORD)
    form = client.post(f"/portal/tickets/{own}/return",
                       data={"message": "Из формы"})
    assert form.status_code == 303
    assert services.itsm.get_ticket(own)["status"] == "in_progress"

    # Закрытая заявка: возврат запрещён (409), на сервисе — ConflictError.
    _resolve(client, services, own)
    _login(client, "req1", REQUESTER_PASSWORD)
    confirmed = client.post(f"/api/portal/tickets/{own}/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "closed"
    closed = client.post(f"/api/portal/tickets/{own}/return",
                         json={"message": "x"})
    assert closed.status_code == 409, closed.text
    closed_form = client.post(f"/portal/tickets/{own}/return",
                              data={"message": "x"})
    assert closed_form.status_code == 303
    assert "error=" in closed_form.headers.get("location", "")
    assert services.itsm.get_ticket(own)["status"] == "closed"
    with pytest.raises(ConflictError):
        services.itsm.return_to_work(own, user="req1")
    with pytest.raises(ConflictError):
        services.itsm.return_to_work(own, user="req1", role="requester")


def test_support_return_any_resolved_not_closed(client, services, env):
    first = _create_ticket(client, services, "req1", REQUESTER_PASSWORD, "Первая")
    second = _create_ticket(client, services, "req2", REQUESTER_PASSWORD, "Вторая")
    _resolve(client, services, first)
    _resolve(client, services, second)

    # Редактор возвращает чужую решённую заявку через API и HTML.
    _login(client, "editor1", ENG_PASSWORD)
    page = client.get(f"/tickets/{first}")
    assert page.status_code == 200
    assert "Вернуть в работу" in page.text
    returned = client.post(f"/api/tickets/{first}/return",
                           json={"message": "Нужно доработать"})
    assert returned.status_code == 200, returned.text
    assert returned.json()["status"] == "in_progress"
    _resolve(client, services, first)
    _login(client, "editor1", ENG_PASSWORD)
    form = client.post(f"/tickets/{first}/return", data={"message": "Форма"})
    assert form.status_code == 303
    assert services.itsm.get_ticket(first)["status"] == "in_progress"
    client.post("/logout")

    # Администратор возвращает любую решённую заявку.
    _login(client, "admin", ADMIN_PASSWORD)
    admin_return = client.post(f"/api/tickets/{second}/return", json={})
    assert admin_return.status_code == 200, admin_return.text
    assert admin_return.json()["status"] == "in_progress"

    # Закрытая заявка: поддержке возврат тоже запрещён.
    _resolve(client, services, second)
    _login(client, "editor1", ENG_PASSWORD)
    confirmed = client.post(f"/api/tickets/{second}/status",
                            json={"status": "closed"})
    assert confirmed.status_code == 200, confirmed.text
    closed = client.post(f"/api/tickets/{second}/return", json={})
    assert closed.status_code == 409
    closed_form = client.post(f"/tickets/{second}/return", data={})
    assert closed_form.status_code == 303
    assert "error=" in closed_form.headers.get("location", "")
    assert services.itsm.get_ticket(second)["status"] == "closed"
    with pytest.raises(ConflictError):
        services.itsm.return_to_work(second, user="editor1", role="editor")
    with pytest.raises(ConflictError):
        services.itsm.return_to_work(second, user="admin", role="admin")

    # Не решённая (в работе) заявка не возвращается и поддержкой.
    fresh = _create_ticket(client, services, "req1", REQUESTER_PASSWORD, "Новая")
    _login(client, "editor1", ENG_PASSWORD)
    early = client.post(f"/api/tickets/{fresh}/return", json={})
    assert early.status_code == 409
    with pytest.raises(ConflictError):
        services.itsm.return_to_work(fresh, user="editor1", role="editor")
