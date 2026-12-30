"""Связка HD и инцидента при подтверждении закрытия (P2, 3.26.1).

Если связанный инцидент решён, он закрывается вместе с HD.
Если не решён — остаётся открытым, в историю поддержки пишется запись.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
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


@pytest.fixture()
def env(client, services):
    _admin(client)
    services.auth.add("editor1", ENG_PASSWORD, "editor", full_name="Инженер")
    _make_requester(services, "req1", "user001")
    client.post("/logout")
    return services


def _create_auto_ticket(client, services):
    """Создаёт обращение с автоэскалацией: возвращает (HD, INC)."""
    _login(client, "req1", REQUESTER_PASSWORD)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item = next(x for x in catalog
                if int(x.get("auto_escalate_to_incident") or 0))
    response = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]), "description": "Не работает техника",
    })
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["incident"] is not None
    client.post("/logout")
    return (payload["interaction"]["ticket_number"],
            payload["incident"]["ticket_number"])


def test_confirm_closes_resolved_incident(client, services, env):
    hd, inc = _create_auto_ticket(client, services)

    # Поддержка решает инцидент — HD синхронно становится resolved.
    _login(client, "editor1", ENG_PASSWORD)
    assert client.post(f"/api/tickets/{inc}/status",
                       json={"status": "in_progress"}).status_code == 200
    resolved = client.post(f"/api/tickets/{inc}/status", json={
        "status": "resolved", "message": "Заменена деталь",
    })
    assert resolved.status_code == 200, resolved.text
    assert services.itsm.get_ticket(hd)["status"] == "resolved"
    assert services.itsm.get_ticket(inc)["status"] == "resolved"
    client.post("/logout")

    # Заявитель подтверждает закрытие обращения.
    _login(client, "req1", REQUESTER_PASSWORD)
    confirmed = client.post(f"/api/portal/tickets/{hd}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "closed"
    assert services.itsm.get_ticket(inc)["status"] == "closed"
    acts = services.itsm.list_activities(inc)
    assert any(hd in str(a.get("message") or "")
               and "Закрыт вместе с обращением" in str(a.get("message") or "")
               for a in acts)
    # В истории инцидента запись видна только поддержке.
    hidden = [a for a in acts
              if "Закрыт вместе с обращением" in str(a.get("message") or "")]
    assert hidden and all(int(a.get("is_public") or 0) == 0 for a in hidden)


def test_confirm_keeps_unresolved_incident_open_with_note(client, services, env):
    hd, inc = _create_auto_ticket(client, services)

    # Инцидент взят в работу, но не решён. Обращение при этом решено
    # (например, поддержка решила обращение отдельно).
    _login(client, "editor1", ENG_PASSWORD)
    assert client.post(f"/api/tickets/{inc}/status",
                       json={"status": "in_progress"}).status_code == 200
    hd_resolved = client.post(f"/api/tickets/{hd}/status", json={
        "status": "resolved", "message": "Обращение решено",
    })
    assert hd_resolved.status_code == 200, hd_resolved.text
    assert services.itsm.get_ticket(inc)["status"] == "in_progress"
    client.post("/logout")

    # Заявитель подтверждает закрытие обращения.
    _login(client, "req1", REQUESTER_PASSWORD)
    confirmed = client.post(f"/api/portal/tickets/{hd}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "closed"

    # Инцидент не закрыт и остаётся в работе.
    incident = services.itsm.get_ticket(inc)
    assert incident["status"] == "in_progress"
    # В историю поддержки записано, что связанный HD закрыт заявителем.
    acts = services.itsm.list_activities(inc)
    notes = [a for a in acts
             if hd in str(a.get("message") or "")
             and "закрыто заявителем" in str(a.get("message") or "")]
    assert notes, acts
    assert "остаётся открытым" in str(notes[-1].get("message") or "")
    assert int(notes[-1].get("is_public") or 0) == 0
    # В публичной ленте портала этой служебной записи нет.
    public = client.get(f"/api/portal/tickets/{hd}").json()["activities"]
    assert all("остаётся открытым" not in str(a.get("message") or "")
               for a in public)
