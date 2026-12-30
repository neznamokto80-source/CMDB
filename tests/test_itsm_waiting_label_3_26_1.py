"""Подпись статуса waiting (P2, 3.26.1): заморожена, SLA на паузе.

Отдельный статус не вводится: пауза SLA остаётся через waiting
(sla_paused_at). Проверяем подпись и пояснение в веб-интерфейсе и
общую подпись для PyQt.
"""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from services.itsm_service import STATUS_LABELS  # noqa: E402
from web.main import create_app  # noqa: E402

ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
ENG_PASSWORD = "Ed-" + secrets.token_hex(8) + "!aA1"
REQUESTER_PASSWORD = "Portal-" + secrets.token_hex(8) + "!aA1"
WAITING_LABEL = "В ожидании (заморожена)"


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


def test_waiting_label_shared_with_pyqt():
    assert STATUS_LABELS["waiting"] == WAITING_LABEL
    pytest.importorskip("PyQt5")
    from ui.tabs.tickets_tab import STATUS_LABELS as TAB_LABELS
    from ui.dialogs.ticket_dialog import STATUS_LABELS as DIALOG_LABELS
    assert TAB_LABELS["waiting"] == WAITING_LABEL
    assert DIALOG_LABELS["waiting"] == WAITING_LABEL


def test_waiting_label_and_sla_hint_in_web(client, services, env):
    # Заявитель создаёт обращение.
    _login(client, "req1", REQUESTER_PASSWORD)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item = next(x for x in catalog if x["code"] == "request")
    created = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]), "title": "Заморозка",
        "description": "Ждём деталь",
    })
    assert created.status_code == 201, created.text
    number = created.json()["interaction"]["ticket_number"]
    client.post("/logout")

    # Поддержка ставит заявку в ожидание.
    _login(client, "editor1", ENG_PASSWORD)
    waiting = client.post(f"/api/tickets/{number}/status",
                          json={"status": "waiting"})
    assert waiting.status_code == 200, waiting.text
    ticket = services.itsm.get_ticket(number)
    assert ticket["status"] == "waiting"
    assert ticket["sla_paused_at"]

    # Список заявок поддержки: новая подпись статуса.
    support_list = client.get("/tickets")
    assert support_list.status_code == 200
    assert WAITING_LABEL in support_list.text
    # Карточка поддержки: подпись и пояснение про паузу SLA.
    support_page = client.get(f"/tickets/{number}")
    assert support_page.status_code == 200
    assert WAITING_LABEL in support_page.text
    assert "SLA на паузе" in support_page.text
    client.post("/logout")

    # Портал заявителя: список и карточка с пояснением.
    _login(client, "req1", REQUESTER_PASSWORD)
    portal_list = client.get("/portal/tickets")
    assert portal_list.status_code == 200
    assert WAITING_LABEL in portal_list.text
    portal_page = client.get(f"/portal/tickets/{number}")
    assert portal_page.status_code == 200
    assert WAITING_LABEL in portal_page.text
    assert "SLA на паузе" in portal_page.text
    client.post("/logout")

    # Поведение SLA не изменилось: пауза снимается, срок сдвигается.
    waiting_ticket = services.itsm.get_ticket(number)
    past_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    client.app.state.database.execute(
        "UPDATE tickets_data SET sla_paused_at = ?"
        " WHERE ticket_number = ? AND valid_to IS NULL",
        (past_ts, number),
    )
    _login(client, "editor1", ENG_PASSWORD)
    resumed = client.post(f"/api/tickets/{number}/status",
                          json={"status": "in_progress"})
    assert resumed.status_code == 200, resumed.text
    after = services.itsm.get_ticket(number)
    assert not after.get("sla_paused_at")
    assert after["sla_due_at"] > waiting_ticket["sla_due_at"]
