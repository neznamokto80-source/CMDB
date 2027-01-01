"""Сценарии портала заявителя (ITSM) для проверки релиза 3.26.1.

Тесты используют временные базы из фикстур conftest.py и не трогают
рабочую базу C:\\cmdb_release\\data\\cmdb_test.db.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from services import AppServices
from utils.errors import (
    AccessDeniedError, ConflictError, NotFoundError, ValidationError,
)
from web.main import create_app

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


def _make_requester(services, client, login, user_login):
    """Создаёт учётную запись заявителя и привязывает к пользователю CMDB."""
    services.users.create({"login": user_login, "fio": f"Тестовый Пользователь"})
    services.auth.add(login, REQUESTER_PASSWORD, "requester", full_name="Тестовый Пользователь")
    app_user = services.database.query_one(
        "SELECT id FROM app_users WHERE login = ?", (login,)
    )
    cmdb_user = services.database.query_one(
        "SELECT user_id FROM users WHERE login = ? AND valid_to IS NULL",
        (user_login,),
    )
    services.auth.link_user(int(app_user["id"]), int(cmdb_user["user_id"]), actor="admin")


def _login(client, login, password):
    response = client.post("/login", data={"login": login, "password": password})
    assert response.status_code == 303
    return response


# --------------------------------------------------------------------------- #
#  Общая подготовка: admin + editor (поддержка) + 3 заявителя
# --------------------------------------------------------------------------- #
@pytest.fixture()
def env(client, services):
    _admin(client)
    # editor (ИТ-поддержка)
    services.auth.add("editor1", ENG_PASSWORD, "editor", full_name="Инженер")
    # 3 заявителя
    for i in range(1, 4):
        _make_requester(services, client, f"req{i}", f"user{i:03d}")
    return services


# =========================================================================== #
#  Сценарий 1. Создание заявок от трёх разных заявителей
# =========================================================================== #
def test_scenario1_create_three_requesters(client, services, env):
    # req1: обращение HD (шаблон "request")
    _login(client, "req1", REQUESTER_PASSWORD)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item_request = next(x for x in catalog if x["code"] == "request")
    r1 = client.post("/api/portal/requests", json={
        "item_id": int(item_request["item_id"]),
        "title": "HD от req1",
        "description": "Нужна справка",
        "priority": "low",
    })
    assert r1.status_code == 201, r1.text
    hd1 = r1.json()["interaction"]["ticket_number"]
    assert hd1.startswith("HD-")
    assert r1.json()["incident"] is None

    # req2: инцидент INC (автоэскалация)
    client.post("/logout")
    _login(client, "req2", REQUESTER_PASSWORD)
    item_inc = next(x for x in catalog if x["code"] == "hardware-failure")
    r2 = client.post("/api/portal/requests", json={
        "item_id": int(item_inc["item_id"]),
        "title": "INC от req2",
        "description": "Не работает техника",
    })
    assert r2.status_code == 201, r2.text
    inc2 = r2.json()["incident"]["ticket_number"]
    assert inc2.startswith("INC-")

    # req3: ещё одно обращение (для изменения CHG позже)
    client.post("/logout")
    _login(client, "req3", REQUESTER_PASSWORD)
    r3 = client.post("/api/portal/requests", json={
        "item_id": int(item_request["item_id"]),
        "title": "HD от req3",
        "description": "Нужно изменение",
    })
    assert r3.status_code == 201, r3.text
    hd3 = r3.json()["interaction"]["ticket_number"]

    # CHG создаётся поддержкой из инцидента req2
    client.post("/logout")
    _login(client, "editor1", ENG_PASSWORD)
    chg = client.post(f"/api/tickets/{inc2}/change", json={
        "change_risk": "low", "rollback_plan": "Вернуть как было",
        "title": "CHG от req2", "priority": "high",
    })
    assert chg.status_code == 201, chg.text
    assert chg.json()["ticket_number"].startswith("CHG-")

    # Проверяем, что заявители видят свои заявки
    client.post("/logout")
    _login(client, "req1", REQUESTER_PASSWORD)
    mine = client.get("/api/portal/tickets").json()
    assert any(t["ticket_number"] == hd1 for t in mine["items"])


# =========================================================================== #
#  Сценарий 2. Редактирование заявки: что разрешено и что запрещено
# =========================================================================== #
def test_scenario2_edit_permissions(client, services, env):
    _login(client, "req1", REQUESTER_PASSWORD)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item_request = next(x for x in catalog if x["code"] == "request")
    r = client.post("/api/portal/requests", json={
        "item_id": int(item_request["item_id"]),
        "title": "Тема req1", "description": "Описание req1",
    })
    assert r.status_code == 201
    own = r.json()["interaction"]["ticket_number"]

    # другой заявитель создаёт свою заявку
    client.post("/logout")
    _login(client, "req2", REQUESTER_PASSWORD)
    r2 = client.post("/api/portal/requests", json={
        "item_id": int(item_request["item_id"]),
        "title": "Тема req2", "description": "Описание req2",
    })
    assert r2.status_code == 201
    other = r2.json()["interaction"]["ticket_number"]

    # Заявитель может прочитать свою заявку
    client.post("/logout")
    _login(client, "req1", REQUESTER_PASSWORD)
    assert client.get(f"/api/portal/tickets/{own}").status_code == 200

    # Заявитель не видит чужую заявку (404, не 403)
    assert client.get(f"/api/portal/tickets/{other}").status_code == 404

    # Сервисный уровень: requester меняет свою новую заявку, но не чужую.
    svc = services
    updated = svc.itsm.update_ticket(own, {"title": "Новая тема", "description": "Новое описание",
                                          "priority": "high"}, user="req1")
    assert updated["title"] == "Новая тема"
    assert updated["priority"] == "high"

    # Чужая заявка заявителю запрещена (404, как несуществующая).
    with pytest.raises(AccessDeniedError):
        svc.itsm.update_ticket(other, {"title": "Взлом"}, user="req1")
    assert client.post(f"/api/portal/tickets/{other}/edit",
                       json={"title": "Взлом"}).status_code == 404

    # Web-уровень: маршрут правки своей новой заявки работает.
    edited = client.post(f"/api/portal/tickets/{own}/edit", json={
        "title": "Тема через портал", "description": "Описание",
        "priority": "medium",
    })
    assert edited.status_code == 200, edited.text
    assert edited.json()["title"] == "Тема через портал"

    # Поддержка (editor) меняет любую заявку
    client.post("/logout")
    _login(client, "editor1", ENG_PASSWORD)
    svc2 = AppServices(client.app.state.database, user="editor1", role="editor",
                       itsm_database=client.app.state.itsm_database)
    svc2.itsm.update_ticket(own, {"title": "Изменено поддержкой"}, user="editor1")
    assert svc2.itsm.get_ticket(own)["title"] == "Изменено поддержкой"
    support_edit = client.post(f"/api/tickets/{own}/edit",
                               json={"title": "Изменено поддержкой 2"})
    assert support_edit.status_code == 200, support_edit.text


# =========================================================================== #
#  Сценарий 3. Поддержка закрывает заявку; заявитель видит и подтверждает
# =========================================================================== #
def test_scenario3_support_closes_and_requester_confirms(client, services, env):
    _login(client, "req1", REQUESTER_PASSWORD)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item_request = next(x for x in catalog if x["code"] == "request")
    r = client.post("/api/portal/requests", json={
        "item_id": int(item_request["item_id"]),
        "title": "Закрыть меня", "description": "desc",
    })
    assert r.status_code == 201
    num = r.json()["interaction"]["ticket_number"]

    # Поддержка переводит в работу, решает
    client.post("/logout")
    _login(client, "editor1", ENG_PASSWORD)
    t = client.post(f"/api/tickets/{num}/take")
    assert t.status_code == 200
    assert t.json()["status"] == "in_progress"
    res = client.post(f"/api/tickets/{num}/status", json={"status": "resolved",
                                                          "message": "Готово"})
    assert res.status_code == 200
    assert res.json()["status"] == "resolved"

    # Заявитель видит результат и подтверждает закрытие
    client.post("/logout")
    _login(client, "req1", REQUESTER_PASSWORD)
    page = client.get(f"/api/portal/tickets/{num}")
    assert page.status_code == 200
    assert page.json()["status"] == "resolved"
    conf = client.post(f"/api/portal/tickets/{num}/confirm")
    assert conf.status_code == 200, conf.text
    assert conf.json()["status"] == "closed"

    # Повторное подтверждение запрещено (уже закрыто)
    conf2 = client.post(f"/api/portal/tickets/{num}/confirm")
    assert conf2.status_code == 409


# =========================================================================== #
#  Сценарий 4/5. Пауза SLA: статус waiting, sla_paused_at, сдвиг sla_due_at
# =========================================================================== #
def test_scenario4_5_waiting_pause_resume(client, services, env):
    # Заморозки как отдельной функции в коде нет: пауза SLA реализована
    # только через статус "waiting" (sla_paused_at). Отдельного поля freeze нет.
    _login(client, "editor1", ENG_PASSWORD)
    r = client.post("/api/tickets", json={
        "ticket_type": "incident", "title": "Pause test", "priority": "medium",
    })
    assert r.status_code == 201
    num = r.json()["ticket_number"]

    client.post(f"/api/tickets/{num}/status", json={"status": "in_progress"})
    before = client.get(f"/api/tickets/{num}").json()
    assert before["sla_due_at"]
    assert not before.get("sla_paused_at")

    # Поставить в ожидание
    w = client.post(f"/api/tickets/{num}/status", json={"status": "waiting"})
    assert w.status_code == 200
    waiting = client.get(f"/api/tickets/{num}").json()
    assert waiting["status"] == "waiting"
    assert waiting["sla_paused_at"]

    # Сдвинуть паузу в прошлое и вернуть в работу
    past = (services.itsm.db if False else None)
    # напрямую сдвигаем sla_paused_at в прошлое через БД
    from datetime import datetime, timedelta, timezone
    past_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    client.app.state.database.execute(
        "UPDATE tickets_data SET sla_paused_at = ? "
        "WHERE ticket_number = ? AND valid_to IS NULL",
        (past_ts, num),
    )
    resumed = client.post(f"/api/tickets/{num}/status", json={"status": "in_progress"})
    assert resumed.status_code == 200
    after = client.get(f"/api/tickets/{num}").json()
    assert not after.get("sla_paused_at")
    assert after["sla_due_at"] > waiting["sla_due_at"]

    # Запрещённый переход из waiting в closed? Проверяем, что waiting -> closed запрещён
    client.post(f"/api/tickets/{num}/status", json={"status": "waiting"})
    bad = client.post(f"/api/tickets/{num}/status", json={"status": "closed"})
    assert bad.status_code == 409


# =========================================================================== #
#  Сценарий 6. Изменение: создание, согласование, выполнение, закрытие, цепочка
# =========================================================================== #
def test_scenario6_change_chain(client, services, env):
    _login(client, "editor1", ENG_PASSWORD)
    inc = client.post("/api/tickets", json={
        "ticket_type": "incident", "title": "INC для CHG", "priority": "medium",
    }).json()["ticket_number"]

    chg = client.post(f"/api/tickets/{inc}/change", json={
        "change_risk": "low", "rollback_plan": "Откат",
    })
    assert chg.status_code == 201
    chg_num = chg.json()["ticket_number"]
    assert chg_num.startswith("CHG-")

    # цепочка
    detail = client.get(f"/api/tickets/{chg_num}").json()
    assert detail["chain"]["path"][0]["ticket_number"] == inc
    assert detail["chain"]["path"][1]["ticket_number"] == chg_num

    # согласование -> выполнение -> закрытие
    for st in ["in_progress", "approval", "in_progress", "resolved", "closed"]:
        r = client.post(f"/api/tickets/{chg_num}/status", json={"status": st})
        assert r.status_code == 200, (st, r.text)
    final = client.get(f"/api/tickets/{chg_num}").json()
    assert final["status"] == "closed"

    # инцидент получил уведомление (активность)
    acts = client.get(f"/api/tickets/{inc}").json()["activities"]
    assert any(chg_num in str(a.get("message") or "") for a in acts)


# =========================================================================== #
#  Сценарий 7. Один подтверждает закрытие, другой возвращает в работу
# =========================================================================== #
def test_scenario7_confirm_vs_return(client, services, env):
    _login(client, "req1", REQUESTER_PASSWORD)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item_request = next(x for x in catalog if x["code"] == "request")
    r = client.post("/api/portal/requests", json={
        "item_id": int(item_request["item_id"]),
        "title": "Возврат", "description": "desc",
    })
    assert r.status_code == 201
    num = r.json()["interaction"]["ticket_number"]

    # поддержка решает
    client.post("/logout")
    _login(client, "editor1", ENG_PASSWORD)
    client.post(f"/api/tickets/{num}/status", json={"status": "in_progress"})
    client.post(f"/api/tickets/{num}/status", json={"status": "resolved",
                                                    "message": "Готово"})

    # req1 (владелец) возвращает в работу
    client.post("/logout")
    _login(client, "req1", REQUESTER_PASSWORD)
    ret = client.post(f"/api/portal/tickets/{num}/return",
                      json={"message": "Не помогло"})
    assert ret.status_code == 200, ret.text
    assert ret.json()["status"] == "in_progress"

    # снова решить
    client.post("/logout")
    _login(client, "editor1", ENG_PASSWORD)
    client.post(f"/api/tickets/{num}/status", json={"status": "resolved",
                                                    "message": "Готово2"})

    # req2 (чужой) не может вернуть (404, т.к. не его заявка)
    client.post("/logout")
    _login(client, "req2", REQUESTER_PASSWORD)
    ret2 = client.post(f"/api/portal/tickets/{num}/return",
                       json={"message": "x"})
    assert ret2.status_code == 404

    # владелец подтверждает закрытие
    client.post("/logout")
    _login(client, "req1", REQUESTER_PASSWORD)
    conf = client.post(f"/api/portal/tickets/{num}/confirm")
    assert conf.status_code == 200
    assert conf.json()["status"] == "closed"

    # после закрытия возврат запрещён — только из статуса resolved
    ret3 = client.post(f"/api/portal/tickets/{num}/return",
                       json={"message": "x"})
    assert ret3.status_code == 409


# =========================================================================== #
#  Сценарий 8. Права: requester ограничен
# =========================================================================== #
def test_scenario8_requester_restrictions(client, services, env):
    # requester видит только портал
    _login(client, "req1", REQUESTER_PASSWORD)
    assert client.get("/portal").status_code == 200
    assert client.get("/portal/tickets").status_code == 200
    assert client.get("/tickets").status_code == 403
    assert client.get("/itsm/groups").status_code == 403
    assert client.get("/accounts").status_code == 403
    assert client.get("/api/devices").status_code == 403

    # чужие заявки не видны
    _login(client, "req2", REQUESTER_PASSWORD)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item_request = next(x for x in catalog if x["code"] == "request")
    r = client.post("/api/portal/requests", json={
        "item_id": int(item_request["item_id"]), "title": "чужая", "description": "d",
    })
    other = r.json()["interaction"]["ticket_number"]
    client.post("/logout")
    _login(client, "req1", REQUESTER_PASSWORD)
    assert client.get(f"/api/portal/tickets/{other}").status_code == 404

    # requester не может менять статус и назначать
    # (создаём свою заявку, чтобы был номер)
    r = client.post("/api/portal/requests", json={
        "item_id": int(item_request["item_id"]), "title": "своя", "description": "d",
    })
    own = r.json()["interaction"]["ticket_number"]
    st = client.post(f"/api/tickets/{own}/status", json={"status": "in_progress"})
    assert st.status_code == 403
    take = client.post(f"/api/tickets/{own}/take")
    assert take.status_code == 403
    assign = client.post(f"/api/tickets/{own}/assign",
                         data={"assignment_group_id": "", "assignee_login": "x"})
    assert assign.status_code == 403

    # requester не может создавать через /api/tickets
    cr = client.post("/api/tickets", json={"ticket_type": "incident", "title": "x"})
    assert cr.status_code == 403
