"""Тесты этапов v26–v29: связи КЕ, иерархия, ITSM и портал заявителя."""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from utils.errors import ConflictError, NotFoundError, ValidationError  # noqa: E402
from web.main import create_app  # noqa: E402

ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
ENG_PASSWORD = "Ed-" + secrets.token_hex(8) + "!aA1"
REQUESTER_PASSWORD = "Portal-" + secrets.token_hex(8) + "!aA1"


class ApiClient(TestClient):
    """Клиент с CSRF-номером в заголовке и в полях формы."""

    def _csrf(self) -> str:
        try:
            rows = self.app.state.database.query(
                "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
                " ORDER BY created_at DESC LIMIT 1"
            )
        except Exception:  # noqa: BLE001 - сеанса ещё нет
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


def test_schema_version_33(services):
    from db.migrations import SCHEMA_VERSION

    assert services.database.schema_version() == SCHEMA_VERSION
    assert services.database.query("SELECT COUNT(*) FROM tickets")[0][0] == 0
    assert services.database.query("SELECT COUNT(*) FROM sla_rules")[0][0] > 0


# --------------------------------------------------------------------- #
#  Этап 1. Граф связей КЕ
# --------------------------------------------------------------------- #
def test_ci_relationships_dag_and_scd2(services):
    services.computers.create({"inventory_no": "PC-1", "model": "A"})
    services.computers.create({"inventory_no": "PC-2", "model": "B"})
    services.computers.create({"inventory_no": "PC-3", "model": "C"})
    ci = services.ci_relationships
    first = ci.add("PC-1", "PC-2", "connected_to", "провод")
    ci.add("PC-2", "PC-3", "connected_to")
    # Цикл PC-3 -> PC-1 запрещён.
    with pytest.raises(ConflictError):
        ci.add("PC-3", "PC-1", "connected_to")
    # Дублирующая активная связь запрещена.
    with pytest.raises(ConflictError):
        ci.add("PC-1", "PC-2", "connected_to")
    # SCD2: закрытие и повторное создание.
    assert ci.close(int(first["relation_id"]))
    with pytest.raises(NotFoundError):
        ci.close(int(first["relation_id"]))
    again = ci.add("PC-1", "PC-2", "connected_to")
    assert int(again["relation_id"]) != int(first["relation_id"])
    active = [r for r in ci.list_for_device("PC-1")
              if int(r["relation_id"]) == int(again["relation_id"])]
    assert active
    # Списание устройства закрывает его связи.
    services.computers.update("PC-2", {"status": "written_off"})
    left = ci.list_for_device("PC-1")
    assert all(int(r["relation_id"]) != int(again["relation_id"]) for r in left)


def test_ci_relationships_api(client, services):
    services.computers.create({"inventory_no": "PC-1"})
    services.computers.create({"inventory_no": "PC-2"})
    _admin(client)
    created = client.post("/api/ci/relationships", json={
        "parent": "PC-1", "child": "PC-2", "relation_type": "connected_to",
    })
    assert created.status_code == 201, created.text
    relation_id = created.json()["relation_id"]
    listed = client.get("/api/ci/PC-1/relationships")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    cycle = client.post("/api/ci/relationships", json={
        "parent": "PC-2", "child": "PC-1", "relation_type": "connected_to",
    })
    assert cycle.status_code == 409
    closed = client.delete(f"/api/ci/relationships/{relation_id}")
    assert closed.status_code == 200
    assert client.get("/api/ci/PC-1/relationships").json()["count"] == 0


# --------------------------------------------------------------------- #
#  Этап 2. Иерархия подразделений и локаций
# --------------------------------------------------------------------- #
def test_org_tree_cycle_and_descendants(services):
    org = services.organization
    root = org.create_department("Дирекция", "DIR")
    child = org.create_department("ИТ", "IT", root)
    grand = org.create_department("Поддержка", "IT-SUP", child)
    assert set(org.descendants("departments", root)) == {root, child, grand}
    # Цикл запрещён.
    with pytest.raises(ConflictError):
        org.update_department(root, parent_id=grand)
    # Удалённый узел не ломает дерево.
    org.delete_department(grand)
    names = org.department_names_with_children("Дирекция")
    assert "ИТ" in names and "Поддержка" not in names
    loc = org.create_location("Офис", "building")
    room = org.create_location("101", "room", loc)
    assert org.location_tree()[0]["location_id"] == loc
    with pytest.raises(ConflictError):
        org.update_location(loc, parent_id=room)


def test_org_api_tree(client, services):
    services.organization.create_department("ИТ", "IT")
    services.organization.create_location("Офис", "building")
    _admin(client)
    deps = client.get("/api/org/departments/tree")
    assert deps.status_code == 200
    assert any(item["code"] == "IT" for item in deps.json()["items"])
    locs = client.get("/api/org/locations/tree")
    assert locs.status_code == 200
    assert locs.json()["items"]


# --------------------------------------------------------------------- #
#  Этап 3. ITSM
# --------------------------------------------------------------------- #
def test_sla_rules_have_descriptions(services):
    rules = services.itsm.list_sla_rules()
    assert len(rules) == 12
    assert all(str(item.get("description") or "").strip() for item in rules)
    services.itsm.save_sla_rule("incident", "medium", 480, 1440, True,
                                description="Новое описание")
    saved = services.itsm.db.query_one(
        "SELECT description FROM sla_rules"
        " WHERE ticket_type = 'incident' AND priority = 'medium'"
    )
    assert saved["description"] == "Новое описание"


def test_sla_pause_and_resume(services):
    itsm = services.itsm
    ticket = itsm.create_ticket("incident", "Нет сети", priority="critical",
                                author="tester")
    number = ticket["ticket_number"]
    assert number.startswith("INC-")
    early = itsm.get_ticket(number)
    assert early["sla_due_at"]
    itsm.change_status(number, "in_progress")
    itsm.change_status(number, "waiting")
    waiting = itsm.get_ticket(number)
    assert waiting["sla_paused_at"]
    # Сдвигаем паузу в прошлое и возвращаем в работу.
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    services.itsm.db.execute(
        "UPDATE tickets_data SET sla_paused_at = ?"
        " WHERE ticket_number = ? AND valid_to IS NULL",
        (past, number),
    )
    resumed = itsm.change_status(number, "in_progress")
    assert not resumed["sla_paused_at"]
    assert resumed["sla_due_at"] > waiting["sla_due_at"]


def test_groups_routing_and_transitions(services):
    services.auth.add("eng", ENG_PASSWORD, "editor",
                      full_name="Инженер")
    itsm = services.itsm
    group = itsm.create_group("L1", "Первая линия")
    members = itsm.available_users()
    eng = next(item for item in members if item["login"] == "eng")
    itsm.add_member(group, int(eng["app_user_id"]), True)
    ticket = itsm.create_ticket("incident", "Принтер", priority="medium",
                                assignment_group_id=group,
                                assignee_login="eng", author="tester")
    number = ticket["ticket_number"]
    taken = itsm.take(number, "eng")
    assert taken["status"] == "in_progress"
    # Недопустимый переход.
    with pytest.raises(ConflictError):
        itsm.change_status(number, "new")
    resolved = itsm.change_status(number, "resolved",
                                  message="Перезапущен спулер")
    assert resolved["status"] == "resolved"
    closed = itsm.change_status(number, "closed")
    assert closed["status"] == "closed"


def test_escalation_chain_and_sync(services):
    services.users.create({"login": "user1", "fio": "Иванов Иван"})
    services.auth.add("req1", REQUESTER_PASSWORD, "requester")
    app_user = services.database.query_one(
        "SELECT id FROM app_users WHERE login = 'req1'"
    )
    user = services.database.query_one(
        "SELECT user_id FROM users WHERE login = 'user1' AND valid_to IS NULL"
    )
    services.auth.link_user(int(app_user["id"]), int(user["user_id"]),
                            actor="admin")
    services.computers.create({"inventory_no": "PC-9"})
    itsm = services.itsm
    hd = itsm.create_ticket("interaction", "Не работает мышь",
                            description="Кнопка не нажимается",
                            requester="req1", devices=["PC-9"],
                            author="req1")
    inc = itsm.escalate_to_incident(hd["ticket_number"], user="dispatcher")
    assert inc["ticket_number"].startswith("INC-")
    hd_after = itsm.get_ticket(hd["ticket_number"])
    assert hd_after["status"] == "escalated"
    # Ручное закрытие эскалированного HD запрещено.
    with pytest.raises(ConflictError):
        itsm.change_status(hd["ticket_number"], "closed")
    inc_row = itsm.get_ticket(inc["ticket_number"])
    assert inc_row["requester_user_id"] == user["user_id"]
    assert itsm.list_devices(inc["ticket_number"])
    chg = itsm.create_change(inc["ticket_number"], change_risk="low",
                             rollback_plan="Вернуть как было")
    assert chg["ticket_number"].startswith("CHG-")
    # Закрытие CHG уведомляет INC.
    itsm.change_status(chg["ticket_number"], "in_progress")
    itsm.change_status(chg["ticket_number"], "resolved")
    itsm.change_status(chg["ticket_number"], "closed")
    acts = itsm.list_activities(inc["ticket_number"])
    assert any(chg["ticket_number"] in str(a.get("message") or "")
               for a in acts)
    # INC -> Решён копирует решение в HD.
    itsm.change_status(inc["ticket_number"], "resolved",
                       message="Заменена мышь")
    hd_resolved = itsm.get_ticket(hd["ticket_number"])
    assert hd_resolved["status"] == "resolved"
    assert hd_resolved["resolution_summary"] == "Заменена мышь"
    chain = itsm.chain(chg["ticket_number"])
    assert [item["ticket_number"] for item in chain["path"]] == [
        hd["ticket_number"], inc["ticket_number"], chg["ticket_number"],
    ]


def test_tickets_api(client, services):
    _admin(client)
    created = client.post("/api/tickets", json={
        "ticket_type": "incident", "title": "API инцидент",
        "priority": "medium",
    })
    assert created.status_code == 201, created.text
    number = created.json()["ticket_number"]
    listed = client.get("/api/tickets?type=incident")
    assert listed.status_code == 200
    assert listed.json()["count"] >= 1
    detail = client.get(f"/api/tickets/{number}")
    assert detail.status_code == 200
    assert detail.json()["chain"]["path"][0]["ticket_number"] == number
    take = client.post(f"/api/tickets/{number}/take")
    assert take.status_code == 200
    assert take.json()["status"] == "in_progress"
    escalated = client.post(f"/api/tickets/{number}/escalate")
    assert escalated.status_code == 400  # это инцидент, не обращение
    comment = client.post(f"/api/tickets/{number}/comments",
                          json={"message": "Проверяю", "is_public": True})
    assert comment.status_code == 201


# --------------------------------------------------------------------- #
#  Этап 4. Портал заявителя и сквозная цепочка
# --------------------------------------------------------------------- #
def _requester(client, services) -> None:
    services.users.create({"login": "user1", "fio": "Иванов Иван"})
    services.auth.add("req1", REQUESTER_PASSWORD, "requester")
    row = services.database.query_one(
        "SELECT id FROM app_users WHERE login = 'req1'"
    )
    user = services.database.query_one(
        "SELECT user_id FROM users WHERE login = 'user1' AND valid_to IS NULL"
    )
    services.auth.link_user(int(row["id"]), int(user["user_id"]), actor="admin")
    response = client.post("/login", data={
        "login": "req1", "password": REQUESTER_PASSWORD,
    })
    assert response.status_code == 303
    assert response.headers["location"] == "/portal"


def test_portal_access_restrictions(client, services):
    _requester(client, services)
    # Реестр CMDB и чужие разделы закрыты.
    assert client.get("/entity/computers").status_code == 403
    assert client.get("/tickets").status_code == 403
    assert client.get("/accounts").status_code == 403
    assert client.get("/api/devices").status_code == 403
    # Портал доступен.
    assert client.get("/portal").status_code == 200
    assert client.get("/portal/tickets").status_code == 200
    assert client.get("/api/portal/catalog").status_code == 200


def test_portal_create_filter_public_and_return(client, services):
    _requester(client, services)
    services.computers.create({"inventory_no": "PC-7"})
    catalog = client.get("/api/portal/catalog").json()["items"]
    request_item = next(item for item in catalog if item["code"] == "request")
    # Обычная заявка: только HD.
    created = client.post("/api/portal/requests", json={
        "item_id": int(request_item["item_id"]),
        "description": "Нужна справка", "devices": ["PC-7"],
    })
    assert created.status_code == 201, created.text
    payload = created.json()
    number = payload["interaction"]["ticket_number"]
    assert number.startswith("HD-")
    assert payload["incident"] is None
    # Автоэскалация по шаблону.
    auto_item = next(item for item in catalog
                     if int(item.get("auto_escalate_to_incident") or 0))
    created_auto = client.post("/api/portal/requests", json={
        "item_id": int(auto_item["item_id"]),
        "description": "Не работает почта",
    })
    assert created_auto.status_code == 201
    auto_payload = created_auto.json()
    assert auto_payload["incident"] is not None
    assert auto_payload["interaction"]["status"] == "escalated"
    # Внутренняя заметка не видна заявителю, публичная — видна.
    services.itsm.add_activity(number, "Секретная заметка", user="admin",
                               is_public=False)
    services.itsm.add_activity(number, "Публичный ответ", user="admin",
                               is_public=True)
    page = client.get(f"/api/portal/tickets/{number}")
    assert page.status_code == 200
    messages = [item["message"] for item in page.json()["activities"]]
    assert "Публичный ответ" in messages
    assert "Секретная заметка" not in messages
    # Чужой тикет закрыт.
    other = services.itsm.create_ticket("interaction", "Чужой",
                                        author="admin")
    assert client.get(f"/api/portal/tickets/{other['ticket_number']}").status_code == 404
    # Решение и возврат в работу.
    services.itsm.change_status(number, "in_progress")
    services.itsm.change_status(number, "resolved", message="Готово")
    returned = client.post(f"/api/portal/tickets/{number}/return",
                           json={"message": "Не помогло"})
    assert returned.status_code == 200, returned.text
    assert returned.json()["status"] == "in_progress"
    services.itsm.change_status(number, "resolved", message="Готово снова")
    confirmed = client.post(f"/api/portal/tickets/{number}/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "closed"


def test_portal_return_reopens_incident(client, services):
    _requester(client, services)
    item = next(item for item in client.get("/api/portal/catalog").json()["items"]
                if int(item.get("auto_escalate_to_incident") or 0))
    payload = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]), "description": "Нет доступа",
    }).json()
    hd = payload["interaction"]["ticket_number"]
    inc = payload["incident"]["ticket_number"]
    services.itsm.change_status(inc, "in_progress")
    services.itsm.change_status(inc, "resolved", message="Доступ выдан")
    assert services.itsm.get_ticket(hd)["status"] == "resolved"
    response = client.post(f"/api/portal/tickets/{hd}/return",
                           json={"message": "Всё ещё нет"})
    assert response.status_code == 200, response.text
    assert services.itsm.get_ticket(inc)["status"] == "in_progress"


def test_portal_web_pages(client, services):
    _requester(client, services)
    assert client.get("/portal").status_code == 200
    assert client.get("/portal/new").status_code == 200
    page = client.get("/portal/tickets")
    assert page.status_code == 200


def test_portal_three_templates_and_multidevice(client, services):
    _requester(client, services)
    services.computers.create({"inventory_no": "PC-1"})
    services.computers.create({"inventory_no": "PC-2"})
    catalog = client.get("/api/portal/catalog").json()["items"]
    names = {item["name"] for item in catalog}
    assert "Сброс пароля" in names
    assert "Неработоспособность техники" in names
    assert "Замена картриджа" in names
    item = next(x for x in catalog if x["name"] == "Сброс пароля")
    created = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]),
        "description": "Сбросьте пароль",
        "devices": ["PC-1", "PC-2"],
    })
    assert created.status_code == 201, created.text
    number = created.json()["interaction"]["ticket_number"]
    devices = services.itsm.list_devices(number)
    assert {d["inventory_no"] for d in devices} == {"PC-1", "PC-2"}


def test_portal_cartridge_auto_and_choice(client, services):
    _requester(client, services)
    services.printers.create({"inventory_no": "PR-1", "model": "HP LaserJet"})
    # один совместимый картридж
    services.database.execute(
        "INSERT OR IGNORE INTO cartridges(model, deleted) VALUES('CF283A', 0)"
    )
    car = services.database.query_one(
        "SELECT cartridge_id FROM cartridges WHERE model='CF283A'"
    )
    dev = services.database.query_one(
        "SELECT device_id FROM devices WHERE inventory_no='PR-1' AND valid_to IS NULL"
    )
    services.database.execute(
        "INSERT OR IGNORE INTO printer_cartridges(device_id, cartridge_id) VALUES(?, ?)",
        (int(dev["device_id"]), int(car["cartridge_id"])),
    )
    user = services.database.query_one(
        "SELECT user_id FROM users WHERE login='user1' AND valid_to IS NULL"
    )
    services.database.execute(
        "INSERT INTO user_equipment_data(user_id, device_id, valid_from, valid_to, created_by) "
        "VALUES(?, ?, datetime('now'), NULL, 'setup')",
        (int(user["user_id"]), int(dev["device_id"])),
    )
    catalog = client.get("/api/portal/catalog").json()["items"]
    item = next(x for x in catalog if x["name"] == "Замена картриджа")
    # автоподстановка
    created = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]),
        "description": "Нужен картридж",
        "devices": ["PR-1"],
        "printer_device": str(dev["device_id"]),
    })
    assert created.status_code == 201, created.text
    ticket = services.itsm.get_ticket(created.json()["interaction"]["ticket_number"])
    assert int(ticket.get("cartridge_id") or 0) == int(car["cartridge_id"])
