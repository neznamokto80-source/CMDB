"""Три блока «Программы и лицензии», мультивыбор КЕ, портал и справка."""
from __future__ import annotations

import os
import secrets

import pytest

from db.connection import Database
from services import AppServices
from utils.testdb import create_test_database

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from web.main import create_app  # noqa: E402

ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
REQUESTER_PASSWORD = "Req-" + secrets.token_hex(8) + "!aA1"


class CsrfClient(TestClient):
    """Клиент с номером формы: защита от подделки включена всегда."""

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
            data = kwargs.get("data")
            if isinstance(data, dict):
                data = dict(data)
                data.setdefault("csrf_token", self._csrf())
                kwargs["data"] = data
        return super().request(method, url, **kwargs)


@pytest.fixture()
def app(tmp_path):
    return create_app(str(tmp_path / "cmdb.db"))


@pytest.fixture()
def client(app):
    return CsrfClient(app, base_url="https://testserver",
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
    assert response.status_code == 303
    if "/password" in response.headers.get("location", ""):
        response = client.post("/password", data={
            "new_password": ADMIN_PASSWORD, "repeat_password": ADMIN_PASSWORD,
        })
        assert response.status_code == 303


def _requester(client: TestClient, services: AppServices) -> None:
    """Заявитель user1 с учётной записью req1 (только портал)."""
    if services.users.get_current("user1") is None:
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


# --------------------------------------------------------------------- #
#  Программы и лицензии: три блока и сервис
# --------------------------------------------------------------------- #
def test_license_service_blocks_and_update_assignment(tmp_path):
    """Сервис: установки устройства, фильтры и изменение привязки."""
    database = Database(tmp_path / "t.db")
    target = tmp_path / "test.db"
    database.close()
    create_test_database(target, count=6)
    database = Database(target)
    try:
        services = AppServices(database, user="admin", role="admin")
        service = services.licenses
        software_id = service.add_software("TestProg", "Vendor", "utility")
        first = service.add_license(software_id, "KEY-1", seats=2)
        second = service.add_license(software_id, "KEY-2", seats=2)
        other_id = service.add_software("OtherProg", "Vendor", "utility")
        other_license = service.add_license(other_id, "KEY-3", seats=2)
        numbers = service.device_numbers("pc")
        assert numbers
        service.assign(first, "pc", numbers[0])
        service.assign(second, "pc", numbers[1])
        service.assign(other_license, "pc", numbers[2])

        # Программа → её лицензии и устройства с любой её лицензией.
        by_program = service.installation_list(software_id=software_id)
        assert {item["license_id"] for item in by_program} == {first, second}
        assert {item["inventory_no"] for item in by_program} == {
            numbers[0], numbers[1],
        }
        # Лицензия → только её устройства.
        by_license = service.installation_list(license_id=first)
        assert [item["inventory_no"] for item in by_license] == [numbers[0]]
        # Устройство → его программы и лицензии.
        installs = service.installations("pc", numbers[0])
        assert (first, "TestProg") in [
            (i["license_id"], i["software"]) for i in installs
        ]

        # Изменение установки: другая лицензия и другой номер.
        row = by_license[0]
        assert service.update_assignment(
            int(row["license_device_id"]), other_license, "pc", numbers[3]
        )
        moved = service.assignment_by_id(int(row["license_device_id"]))
        assert moved["license_id"] == other_license
        assert moved["inventory_no"] == numbers[3]
        assert service.assignment(other_license, "pc", numbers[3]) is not None
        # Повтор номера на той же лицензии запрещён.
        from utils.errors import ConflictError

        with pytest.raises(ConflictError):
            service.update_assignment(
                int(row["license_device_id"]), other_license, "pc", numbers[2]
            )
    finally:
        database.close()


def test_web_software_three_blocks(client, services):
    """Веб: три блока, выбор программы/лицензии/ПК и изменение установки."""
    _admin(client)
    software_id = services.licenses.add_software("Office Web", "Microsoft", "office")
    license_id = services.licenses.add_license(software_id, "WEB-KEY-1", seats=3)
    second_program = services.licenses.add_software("Other Web", "Vendor", "utility")
    second_license = services.licenses.add_license(second_program, "WEB-KEY-2", seats=1)
    services.computers.create({"inventory_no": "PC-WEB-1", "name": "Web PC"})
    services.computers.create({"inventory_no": "PC-WEB-2", "name": "Web PC 2"})
    services.computers.create({"inventory_no": "PC-WEB-3", "name": "Web PC 3"})
    services.licenses.assign(license_id, "pc", "PC-WEB-1")
    services.licenses.assign(second_license, "pc", "PC-WEB-2")

    page = client.get("/software")
    assert page.status_code == 200
    for title in ("Программы", "Лицензии",
                  "На каких устройствах установлено"):
        assert title in page.text, title

    by_program = client.get(f"/software?program={software_id}")
    assert "Office Web" in by_program.text
    assert "WEB-KEY-1" in by_program.text
    assert "PC-WEB-1" in by_program.text
    assert "PC-WEB-2" not in by_program.text

    by_license = client.get(f"/software?license={license_id}")
    assert "PC-WEB-1" in by_license.text
    assert "PC-WEB-2" not in by_license.text

    by_device = client.get(
        "/software?device_type=pc&device_no=PC-WEB-1"
    )
    assert "PC-WEB-1" in by_device.text
    assert "Office Web" in by_device.text
    assert "WEB-KEY-1" in by_device.text

    # Установка новой лицензии из блока устройств и изменение привязки.
    install = client.get(f"/software?assign={license_id}")
    assert install.status_code == 200
    assert "Установить лицензию на устройство" in install.text
    created = client.post("/license-devices/assign", data={
        "license_id": license_id, "device_type": "pc",
        "inventory_no": "PC-WEB-2",
    })
    assert created.status_code == 303
    assignment = services.licenses.assignment(license_id, "pc", "PC-WEB-2")
    assert assignment is not None
    updated = client.post(
        f"/license-devices/{assignment['license_device_id']}",
        data={"license_id": license_id, "device_type": "pc",
              "inventory_no": "PC-WEB-3"},
    )
    assert updated.status_code == 303
    assert services.licenses.assignment(license_id, "pc", "PC-WEB-2") is None
    assert services.licenses.assignment(license_id, "pc", "PC-WEB-3") is not None
    removed = client.post(
        f"/license-devices/{assignment['license_device_id']}/delete",
        data={"license_id": license_id},
    )
    assert removed.status_code == 303
    assert services.licenses.assignment(license_id, "pc", "PC-WEB-3") is None


# --------------------------------------------------------------------- #
#  Тестовая БД: техника admin; мультивыбор КЕ в тикете
# --------------------------------------------------------------------- #
def test_test_database_has_admin_equipment(tmp_path):
    """В тестовой БД у admin есть пользователь и закреплённые ПК."""
    target = tmp_path / "test.db"
    create_test_database(target, count=6)
    database = Database(target)
    try:
        services = AppServices(database, user="admin", role="admin")
        assert services.users.get_current("admin") is not None
        devices = services.itsm.requester_devices("admin")
        assert devices and all(d["inventory_no"] for d in devices)
        all_devices = services.itsm.ticket_devices("admin")
        linked = [item for item in all_devices if item["linked"]]
        assert {item["inventory_no"] for item in linked} == {
            item["inventory_no"] for item in devices
        }
        account = database.query_one(
            "SELECT user_id FROM app_users WHERE login = 'admin'"
        )
        assert account is not None and account["user_id"]
    finally:
        database.close()


def test_gui_software_tab_and_ticket_dialog(qapp, tmp_path):
    """GUI: три блока с фильтрами и предзаполненный мультивыбор КЕ."""
    from ui.dialogs.ticket_create_dialog import TicketCreateDialog
    from ui.tabs.software_tab import SoftwareTab

    target = tmp_path / "test.db"
    create_test_database(target, count=6)
    database = Database(target)
    try:
        services = AppServices(database, user="admin", role="admin")
        tab = SoftwareTab(services)
        assert tab.splitter.count() == 3
        assert tab.programs_table.rowCount() >= 1
        # Выбор программы: только её лицензии и её устройства.
        row = next(
            index for index, item in enumerate(tab.programs)
            if item["name"] == "Windows 11 Pro"
        )
        tab.programs_table.selectRow(row)
        qapp.processEvents()
        assert tab.selected_software_id is not None
        assert tab._license_rows
        assert all("Windows 11 Pro" in str(item["software"])
                   for item in tab._license_rows)
        assert tab.device_items
        assert all(item["software"] == "Windows 11 Pro"
                   for item in tab.device_items)
        # Выбор лицензии: устройства именно этой лицензии.
        tab.licenses_table.selectRow(0)
        qapp.processEvents()
        assert tab.selected_license_id is not None
        license_devices = services.licenses.devices(tab.selected_license_id)
        assert {item["inventory_no"] for item in tab.device_items} == {
            item["inventory_no"] for item in license_devices
        }
        # Выбор ПК: в подсказке его программы и лицензии.
        tab.licenses_table.clearSelection()
        tab.selected_license_id = None
        tab.selected_software_id = None
        tab.refresh()
        tab.devices_table.selectRow(0)
        qapp.processEvents()
        device = tab.device_items[0]
        assert tab.selected_device_key == (
            device["device_type"], device["inventory_no"],
        )
        assert device["inventory_no"] in tab.device_info.text()

        # Диалог тикета: вся техника, техника admin отмечена заранее.
        dialog = TicketCreateDialog(services)
        all_devices = services.itsm.ticket_devices("admin")
        assert dialog.devices_list.count() == len(all_devices)
        checked = dialog.selected_devices()
        linked = [item["inventory_no"] for item in all_devices if item["linked"]]
        assert checked and set(checked) == set(linked)
        # Пустой список у сотрудника без техники: отметок нет.
        empty_services = AppServices(database, user="nobody", role="viewer")
        empty_dialog = TicketCreateDialog(empty_services)
        assert empty_dialog.selected_devices() == []
        assert empty_dialog.devices_list.count() == len(all_devices)
        dialog.deleteLater()
        empty_dialog.deleteLater()
        tab.deleteLater()
    finally:
        database.close()


def test_web_tickets_create_multiselect(client, services):
    """Веб: в форме тикета мультивыбор КЕ, техника admin отмечена."""
    _admin(client)
    services.users.create({"login": "admin", "fio": "Администратор"})
    account = services.database.query_one(
        "SELECT id FROM app_users WHERE login = 'admin'"
    )
    user = services.database.query_one(
        "SELECT user_id FROM users WHERE login = 'admin' AND valid_to IS NULL"
    )
    services.auth.link_user(int(account["id"]), int(user["user_id"]),
                            actor="admin")
    services.computers.create({"inventory_no": "PC-A-1", "name": "Мой ПК"})
    services.computers.create({"inventory_no": "PC-A-2", "name": "Чужой ПК"})
    services.assignments.attach("admin", "pc", "PC-A-1", "owner", "", "admin")

    page = client.get("/tickets")
    assert page.status_code == 200
    assert "name='devices'" in page.text
    assert "value='PC-A-1' checked" in page.text
    assert "value='PC-A-2'" in page.text
    assert "value='PC-A-2' checked" not in page.text

    created = client.post("/tickets/create", data={
        "ticket_type": "interaction", "title": "Тест КЕ",
        "description": "Проверка", "priority": "medium",
        "devices": ["PC-A-1", "PC-A-2"],
    })
    assert created.status_code == 303
    number = created.headers["location"].rsplit("/", 1)[-1]
    devices = services.itsm.list_devices(number)
    assert {item["inventory_no"] for item in devices} == {"PC-A-1", "PC-A-2"}


# --------------------------------------------------------------------- #
#  Портал заявителя и справка в вебе
# --------------------------------------------------------------------- #
def test_portal_templates_and_other_ke(client, services):
    """Портал: плитки шаблонов, «Другие КЕ» и выбор чужой техники."""
    _requester(client, services)
    services.computers.create({"inventory_no": "PC-REQ-1", "name": "Свой ПК"})
    services.computers.create({"inventory_no": "PC-OTHER-1", "name": "Другой ПК"})
    services.printers.create({"inventory_no": "PR-PORTAL-1", "model": "HP"})
    user = services.database.query_one(
        "SELECT user_id FROM users WHERE login = 'user1' AND valid_to IS NULL"
    )
    device = services.database.query_one(
        "SELECT device_id FROM devices WHERE inventory_no = 'PC-REQ-1'"
        " AND valid_to IS NULL"
    )
    services.assignments.attach("user1", "pc", "PC-REQ-1", "owner", "", "admin")

    home = client.get("/portal")
    assert home.status_code == 200
    assert "tile-grid" in home.text
    assert "Сброс пароля" in home.text
    assert "Неработоспособность техники" in home.text
    assert "Замена картриджа" in home.text

    page = client.get("/portal/new")
    assert page.status_code == 200
    assert "Другие КЕ" in page.text
    assert "name='devices'" in page.text
    assert "PC-REQ-1" in page.text
    assert "PC-OTHER-1" in page.text
    assert "PC-REQ-1" in page.text and "Выдано вам" in page.text
    catalog = client.get("/api/portal/catalog").json()["items"]
    cartridge = next(item for item in catalog
                     if item["code"] == "cartridge-replacement")
    cartridge_page = client.get(f"/portal/new?item={cartridge['item_id']}")
    assert cartridge_page.status_code == 200
    assert "PR-PORTAL-1" in cartridge_page.text
    assert "name='cartridge_id'" in cartridge_page.text

    created = client.post("/portal/tickets", data={
        "item_id": str(cartridge["item_id"]),
        "title": "Замена картриджа",
        "description": "Нужен картридж",
        "devices": ["PC-OTHER-1", "PR-PORTAL-1"],
        "printer_device": "",
        "cartridge_id": "",
    })
    assert created.status_code == 303
    number = created.headers["location"].rsplit("/", 1)[-1]
    devices = services.itsm.list_devices(number)
    assert {item["inventory_no"] for item in devices} == {
        "PC-OTHER-1", "PR-PORTAL-1",
    }


def test_web_help_for_admin_and_requester(client, services):
    """Справка в вебе: админу полная, заявителю — портал и разработчик."""
    _admin(client)
    admin_page = client.get("/help")
    assert admin_page.status_code == 200
    for text in ("Руководство администратора", "Портал заявителя",
                 "Разработчик", "Береговой"):
        assert text in admin_page.text, text
    client.post("/logout")

    _requester(client, services)
    page = client.get("/help")
    assert page.status_code == 200
    assert "Портал заявителя" in page.text
    assert "Разработчик" in page.text
    assert "Береговой" in page.text
    assert "Руководство администратора" not in page.text
