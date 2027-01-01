"""Правка заявки (P1, 3.26.1): права заявителя и поддержки.

Временные базы из фикстур, рабочая база не используется.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from utils.errors import AccessDeniedError, ConflictError  # noqa: E402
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
    """Создаёт заявку через портал и возвращает её номер."""
    _login(client, login, password)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item = next(x for x in catalog if x["code"] == "request")
    response = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]), "title": title,
        "description": "Исходное описание",
    })
    assert response.status_code == 201, response.text
    number = response.json()["interaction"]["ticket_number"]
    client.post("/logout")
    return number


@pytest.fixture()
def env(client, services):
    _admin(client)
    services.auth.add("editor1", ENG_PASSWORD, "editor", full_name="Инженер")
    _make_requester(services, "req1", "user001")
    _make_requester(services, "req2", "user002")
    client.post("/logout")
    return services


def test_requester_edits_own_new_ticket(client, services, env):
    own = _create_ticket(client, services, "req1", REQUESTER_PASSWORD, "Старая тема")
    other = _create_ticket(client, services, "req2", REQUESTER_PASSWORD, "Чужая тема")

    _login(client, "req1", REQUESTER_PASSWORD)
    response = client.post(f"/api/portal/tickets/{own}/edit", json={
        "title": "Новая тема", "description": "Новое описание",
        "priority": "high",
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["title"] == "Новая тема"
    assert payload["description"] == "Новое описание"
    assert payload["priority"] == "high"
    assert services.itsm.get_ticket(own)["title"] == "Новая тема"

    # HTML-форма: есть для своей новой заявки, сохранение работает.
    page = client.get(f"/portal/tickets/{own}")
    assert page.status_code == 200
    assert "Изменить заявку" in page.text
    saved = client.post(f"/portal/tickets/{own}/edit", data={
        "title": "Тема из формы", "description": "Описание из формы",
        "priority": "low",
    })
    assert saved.status_code == 303
    assert services.itsm.get_ticket(own)["title"] == "Тема из формы"
    assert services.itsm.get_ticket(own)["priority"] == "low"

    # Чужая заявка: 404 как несуществующая, на сервисном уровне — ошибка прав.
    foreign = client.post(f"/api/portal/tickets/{other}/edit", json={
        "title": "Взлом", "description": "Взлом", "priority": "critical",
    })
    assert foreign.status_code == 404
    foreign_form = client.post(f"/portal/tickets/{other}/edit", data={
        "title": "Взлом", "description": "Взлом", "priority": "critical",
    })
    assert foreign_form.status_code == 404
    assert services.itsm.get_ticket(other)["title"] == "Чужая тема"
    with pytest.raises(AccessDeniedError):
        services.itsm.update_ticket(other, {"title": "Взлом"}, user="req1")

    # Заявитель не может менять служебные поля.
    with pytest.raises(AccessDeniedError):
        services.itsm.update_ticket(own, {"assignment_group_id": 1}, user="req1")


def test_requester_cannot_edit_taken_or_closed_ticket(client, services, env):
    own = _create_ticket(client, services, "req1", REQUESTER_PASSWORD, "В работу")
    _login(client, "editor1", ENG_PASSWORD)
    taken = client.post(f"/api/tickets/{own}/take")
    assert taken.status_code == 200
    client.post("/logout")

    _login(client, "req1", REQUESTER_PASSWORD)
    # После взятия в работу правка заявителю недоступна.
    response = client.post(f"/api/portal/tickets/{own}/edit", json={
        "title": "Поздно", "description": "Поздно", "priority": "high",
    })
    assert response.status_code == 409
    assert services.itsm.get_ticket(own)["title"] == "В работу"
    page = client.get(f"/portal/tickets/{own}")
    assert "Изменить заявку" not in page.text
    form = client.post(f"/portal/tickets/{own}/edit", data={
        "title": "Поздно", "description": "Поздно", "priority": "high",
    })
    assert form.status_code == 303
    assert "error=" in form.headers.get("location", "")
    assert services.itsm.get_ticket(own)["title"] == "В работу"

    # Сервисный уровень: requester + не "new" — конфликт.
    with pytest.raises(ConflictError):
        services.itsm.update_ticket(own, {"title": "Поздно"}, user="req1")

    # Закрытая заявка тоже недоступна.
    services.itsm.change_status(own, "resolved", message="Готово")
    services.itsm.change_status(own, "closed")
    with pytest.raises(ConflictError):
        services.itsm.update_ticket(own, {"title": "Поздно"}, user="req1")


def test_support_edits_any_ticket(client, services, env):
    own = _create_ticket(client, services, "req1", REQUESTER_PASSWORD, "Заявка req1")
    other = _create_ticket(client, services, "req2", REQUESTER_PASSWORD, "Заявка req2")

    _login(client, "editor1", ENG_PASSWORD)
    for number in (own, other):
        response = client.post(f"/api/tickets/{number}/edit", json={
            "title": f"Правка редактора {number}",
            "description": "Обновлено поддержкой", "priority": "high",
        })
        assert response.status_code == 200, response.text
        assert response.json()["title"] == f"Правка редактора {number}"
        # Форма редактирования есть на странице поддержки.
        page = client.get(f"/tickets/{number}")
        assert page.status_code == 200
        assert "Редактировать заявку" in page.text
    saved = client.post(f"/tickets/{own}/edit", data={
        "title": "Форма поддержки", "description": "Через форму",
        "priority": "medium",
    })
    assert saved.status_code == 303
    assert services.itsm.get_ticket(own)["title"] == "Форма поддержки"
    client.post("/logout")

    _login(client, "admin", ADMIN_PASSWORD)
    response = client.post(f"/api/tickets/{other}/edit", json={
        "title": "Правка администратора", "priority": "critical",
    })
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "Правка администратора"
    assert services.itsm.get_ticket(other)["priority"] == "critical"
    client.post("/logout")

    # Даже если заявка уже в работе или закрыта, поддержка может править.
    services.itsm.change_status(own, "resolved", message="Готово")
    services.itsm.change_status(own, "closed")
    _login(client, "editor1", ENG_PASSWORD)
    response = client.post(f"/api/tickets/{own}/edit", json={
        "title": "Правка закрытой",
    })
    assert response.status_code == 200
    assert response.json()["title"] == "Правка закрытой"
