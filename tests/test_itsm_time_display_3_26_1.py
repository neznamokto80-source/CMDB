"""Время в ITSM и портале (3.26.1): местное время без ISO-хвоста.

Срок SLA и время сообщений показываются как «ДД.ММ.ГГГГ, ЧЧ:ММ»,
как в остальном веб-интерфейсе, а не строкой UTC с микросекундами.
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
ISO_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
LOCAL_STAMP = re.compile(r"\d{2}\.\d{2}\.\d{4}, \d{2}:\d{2}")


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


def test_itsm_and_portal_show_local_time(client, services):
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

    page = client.get(f"/portal/tickets/{number}")
    assert page.status_code == 200
    assert not ISO_STAMP.search(page.text)

    list_page = client.get("/portal/tickets")
    assert list_page.status_code == 200
    assert not ISO_STAMP.search(list_page.text)
    assert LOCAL_STAMP.search(list_page.text)

    services.itsm.change_status(number, "resolved", message="Готово")
    comment = client.post(f"/api/portal/tickets/{number}/comments",
                          json={"message": "Комментарий"})
    assert comment.status_code == 201, comment.text
    resolved = client.get(f"/portal/tickets/{number}")
    assert resolved.status_code == 200
    assert not ISO_STAMP.search(resolved.text)
    assert LOCAL_STAMP.search(resolved.text)

    client.post("/logout")
    _admin(client)
    support = client.get(f"/tickets/{number}")
    assert support.status_code == 200
    assert not ISO_STAMP.search(support.text)
    assert LOCAL_STAMP.search(support.text)
