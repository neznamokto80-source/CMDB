"""Тесты веб-версии на базе приложения.

Веб-версия и программа работают с одним файлом SQLite и одними таблицами:
техника, пользователи, история версий, журнал. Здесь проверяется оформление
как в программе, фильтры со списками, правка с проверкой версии, откат
версии, права и настройки сервера.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from utils.labels import label_url, render_labels  # noqa: E402
from web.main import create_app  # noqa: E402
from web.server import WebServerController, normalize_url  # noqa: E402

#: Подходящий по политике пароль администратора для тестов.
ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
FINANCE_PASSWORD = "Fin-" + secrets.token_hex(8) + "!aA1"
VIEW_PASSWORD = "View-" + secrets.token_hex(8) + "!aA1"
EDITOR_PASSWORD = "Ed-" + secrets.token_hex(8) + "!aA1"
GUEST_PASSWORD = "Gue-" + secrets.token_hex(8) + "!aA1"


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
    """Приложение веб-версии на отдельном файле базы приложения."""
    return create_app(str(tmp_path / "cmdb.db"))


@pytest.fixture()
def client(app):
    return CsrfClient(app, base_url="https://testserver",
                      follow_redirects=False)


@pytest.fixture()
def services(app):
    """Сервисы приложения на той же базе: данные общие."""
    return AppServices(app.state.database, user="setup")


def _login(client: TestClient, login: str, password: str = ""):
    return client.post("/login", data={"login": login, "password": password})


def _set_admin_password(client: TestClient) -> None:
    """Первый вход требует смены пароля — задаём его по политике."""
    response = client.post(
        "/password",
        data={"new_password": ADMIN_PASSWORD,
              "repeat_password": ADMIN_PASSWORD},
    )
    assert response.status_code == 303


def _admin(client: TestClient):
    response = _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    assert response.status_code == 303
    if "/password" in response.headers.get("location", ""):
        _set_admin_password(client)


def test_uses_application_database(client, app):
    """Веб-версия открывает базу приложения: таблицы те же."""
    _admin(client)
    assert app.state.db_path.exists()
    names = {
        str(row[0])
        for row in app.state.database.query(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    for name in ("devices_data", "users_data", "workplaces_data",
                 "audit_log", "app_users"):
        assert name in names
    assert "web_devices" not in names


def test_login_is_required(client):
    """Без входа страницы не показываются."""
    response = client.get("/entity/computers")
    assert response.status_code == 303
    assert client.get("/api/devices").status_code == 401


def test_first_login_requires_password_change(client):
    """Первый вход с начальным паролем: пароль сразу надо сменить."""
    assert _login(client, "admin", "").status_code == 401
    response = _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    assert response.status_code == 303
    assert response.headers["location"] == "/password"
    assert client.get("/search").status_code == 303
    _set_admin_password(client)
    assert client.get("/search").status_code == 200


def test_wrong_password_is_rejected(client):
    """Неверный пароль не пускает."""
    assert _login(client, "admin", "wrong-password").status_code == 401
    assert _login(client, "admin", "").status_code == 401


def test_look_matches_application(client):
    """Тема, боковое меню и фильтры — как в программе."""
    _admin(client)
    page = client.get("/entity/computers").text
    assert "#111827" in page, "тёмная тема программы"
    assert "Рабочие места" in page and "Программы и лицензии" in page
    assert "ФИЛЬТРЫ" in page.upper() or "Фильтры" in page


def test_filters_have_value_lists(client, services):
    """У полей фильтра есть списки значений из базы."""
    services.users.create({"login": "user001", "fio": "Иванов Иван",
                           "department": "Бухгалтерия"})
    services.users.create({"login": "user002", "fio": "Петров Пётр",
                           "department": "ИТ"})
    services.computers.create({"inventory_no": "INV-1", "owner": "Иванов Иван",
                               "ram_gb": 16, "os": "Windows 11"})
    _admin(client)
    page = client.get("/entity/computers").text
    assert "combo-arrow" in page, "выпадающий список у полей фильтра"
    assert "combo-list" in page and "combo-item" in page
    assert "data-value='active'" in page, "значения статусов в списке"
    assert "Иванов Иван" in page and "Петров Пётр" in page
    # Числовое поле (ОЗУ) — просто ввод числа с условием, без списка;
    # текстовое поле ОС — со списком значений.
    assert "name='f_ram_gb'" in page and "data-value='16'" not in page
    assert "Windows 11" in page
    # Поле заполнено кодом статуса, а человеку показывается подпись.
    page = client.get("/entity/computers?f_status=active").text
    assert "value='Активен'" in page


def test_filters_are_collapsed_by_default(client, services):
    """Фильтры по умолчанию скрыты, как в программе."""
    _admin(client)
    page = client.get("/entity/computers").text
    assert "<details class='panel' data-key='computers'>" in page
    assert "data-key='computers' open" not in page
    assert "toggle-hint" in page and "Свернуть" in page
    assert "cmdb_filters_" in page, "состояние панели запоминается"


def test_filters_are_remembered_in_database(client, app, services):
    """Условия поиска хранятся в таблице базы и возвращаются сами."""
    services.computers.create({"inventory_no": "INV-R1", "status": "active"})
    services.computers.create({"inventory_no": "INV-R2", "status": "repair"})
    _admin(client)
    client.get("/entity/computers?f_status=active")
    saved = app.state.database.query(
        "SELECT values_json FROM filter_state"
        " WHERE entity = 'computers' AND login = 'admin'"
    )
    assert saved and "active" in str(saved[0][0])

    page = client.get("/entity/computers").text
    assert "value='Активен'" in page, "условие вернулось в поле"
    assert ">INV-R1</a>" in page and ">INV-R2</a>" not in page


def test_reset_clears_remembered_filters(client, app, services):
    """«Сбросить» стирает сохранённые условия."""
    services.computers.create({"inventory_no": "INV-R3", "status": "active"})
    _admin(client)
    client.get("/entity/computers?f_status=active")
    page = client.get("/entity/computers?reset=1").text
    assert "value='Активен'" not in page
    left = app.state.database.query("SELECT COUNT(*) FROM filter_state")
    assert int(left[0][0]) == 0


def test_server_cannot_be_stopped_from_browser(client, services):
    """Остановка веб-версии — только из программы, не из браузера."""
    _admin(client)
    page = client.get("/server").text
    assert "Остановить сервер" not in page
    assert "/api/server/stop" not in page
    response = client.post("/api/server/stop")
    assert response.status_code == 403


def test_filter_matches_part_of_text(client, services):
    """Фильтр находит запись по части значения."""
    services.users.create({"login": "user001", "fio": "Иванов Иван"})
    services.users.create({"login": "user002", "fio": "Петров Пётр"})
    services.computers.create({"inventory_no": "INV-F1", "owner": "Иванов Иван"})
    services.computers.create({"inventory_no": "INV-F2", "owner": "Петров Пётр"})
    _admin(client)
    page = client.get("/entity/computers?f_owner=Иван").text
    # В таблице — только найденная запись; подсказки фильтра — отдельно.
    assert ">INV-F1</a>" in page
    assert ">INV-F2</a>" not in page


def test_device_created_in_web_is_in_application(client, services):
    """Техника, добавленная в браузере, видна сервисам приложения."""
    _admin(client)
    response = client.post(
        "/entity/computers",
        data={"inventory_no": "INV-WEB-1", "model": "Dell",
              "serial_no": "SN-1", "owner": "Иванов Иван", "cabinet": "101",
              "status": "active"},
    )
    assert response.status_code == 303
    current = services.computers.get_current("INV-WEB-1")
    assert current is not None
    assert current["model"] == "Dell"
    assert current["owner"] == "Иванов Иван"
    assert "INV-WEB-1" in client.get("/entity/computers").text


def test_device_from_application_is_visible(client, services):
    """Техника, добавленная в программе, видна в браузере."""
    services.computers.create({"inventory_no": "INV-APP-1", "model": "HP"})
    _admin(client)
    assert "INV-APP-1" in client.get("/entity/computers").text


def test_update_uses_application_history(client, services):
    """Правка в браузере создаёт версию, история видна в обоих местах."""
    services.computers.create({"inventory_no": "INV-HIST-1", "model": "Dell"})
    current = services.computers.get_current("INV-HIST-1")
    _admin(client)
    response = client.post(
        "/entity/computers/INV-HIST-1",
        data={"model": "HP", "status": "active",
              "version": str(current["valid_from"])},
    )
    assert response.status_code == 303
    assert services.computers.get_current("INV-HIST-1")["model"] == "HP"
    assert len(services.computers.get_history("INV-HIST-1")) >= 2

    page = client.get("/entity/computers/INV-HIST-1/history")
    assert page.status_code == 200
    assert "Dell" in page.text and "HP" in page.text


def test_restore_version_creates_new_version(client, services):
    """Кнопка «Вернуть» возвращает значения старой версии."""
    services.computers.create({"inventory_no": "INV-BACK-1", "model": "Dell"})
    first = services.computers.get_current("INV-BACK-1")
    _admin(client)
    client.post("/entity/computers/INV-BACK-1",
                data={"model": "HP", "status": "active",
                      "version": str(first["valid_from"])})
    assert services.computers.get_current("INV-BACK-1")["model"] == "HP"

    response = client.post("/entity/computers/INV-BACK-1/restore",
                           data={"version": str(first["valid_from"])})
    assert response.status_code == 303
    assert services.computers.get_current("INV-BACK-1")["model"] == "Dell"
    assert len(services.computers.get_history("INV-BACK-1")) == 3


def test_update_rejects_stale_version(client, services):
    """Сохранение из устаревшей формы не затирает чужую правку."""
    services.computers.create({"inventory_no": "INV-VER-1", "model": "Dell"})
    current = services.computers.get_current("INV-VER-1")
    version = str(current["valid_from"])
    _admin(client)
    data = {"model": "HP", "status": "active", "version": version}
    assert client.post("/entity/computers/INV-VER-1", data=data).status_code == 303

    stale = client.post(
        "/entity/computers/INV-VER-1",
        data={"model": "Lenovo", "status": "active", "version": version},
    )
    assert stale.status_code == 409
    assert services.computers.get_current("INV-VER-1")["model"] == "HP"


def test_editor_sees_only_own_department(client, services, app):
    """Редактор видит технику своего подразделения и без ответственного."""
    services.users.create({"login": "buh1", "fio": "Иванов Иван",
                           "department": "Бухгалтерия"})
    services.users.create({"login": "it1", "fio": "Петров Пётр",
                           "department": "ИТ"})
    services.computers.create({"inventory_no": "INV-BUH-1", "owner": "Иванов Иван"})
    services.computers.create({"inventory_no": "INV-IT-1", "owner": "Петров Пётр"})
    services.computers.create({"inventory_no": "INV-SHARED-1"})

    app.state.auth.add("buh", FINANCE_PASSWORD, "editor",
                       department="Бухгалтерия")
    _login(client, "buh", FINANCE_PASSWORD)

    listing = client.get("/entity/computers").text
    assert "INV-BUH-1" in listing
    assert "INV-SHARED-1" in listing
    assert "INV-IT-1" not in listing

    users = client.get("/entity/users").text
    assert "it1" not in users
    assert "buh1" in users


def test_viewer_cannot_create(client, app):
    """Роль «просмотр» не добавляет технику."""
    app.state.auth.add("guest", VIEW_PASSWORD, "viewer")
    _login(client, "guest", VIEW_PASSWORD)
    assert client.post("/entity/computers",
                       data={"inventory_no": "INV-X"}).status_code == 403
    assert client.get("/entity/computers/new/form").status_code == 403


def test_accounts_page_is_admin_only(client, app):
    """Учётные записи видит только администратор."""
    app.state.auth.add("boss", EDITOR_PASSWORD, "editor")
    _login(client, "boss", EDITOR_PASSWORD)
    assert client.get("/accounts").status_code == 403
    assert client.get("/server").status_code == 403


def test_shared_login_between_web_and_application(client, app, services):
    """Логин один: пароль, заданный в браузере, работает и для приложения."""
    account = next(
        item for item in app.state.auth.list_users() if item["login"] == "admin"
    )
    _admin(client)
    new = "Chief-New-2026!"
    assert client.post(f"/accounts/{account['id']}/password",
                       data={"password": new}).status_code == 303
    client.post("/logout")
    assert _login(client, "admin", "").status_code == 401
    # Сброс пароля администратором: вход есть, но нужна своя смена.
    response = _login(client, "admin", new)
    assert response.status_code == 303
    assert response.headers["location"] == "/password"
    fresh = "Chief-Fresh-2026!"
    assert client.post("/password", data={
        "new_password": fresh, "repeat_password": fresh,
    }).status_code == 303
    assert services.auth.authenticate("admin", fresh) is not None


def test_reports_and_reminders_pages(client):
    """Отчёты и напоминания открываются и читают ту же базу."""
    _admin(client)
    for url in ("/reports?name=summary", "/reports?name=movement",
                "/reminders", "/software", "/audit"):
        assert client.get(url).status_code == 200, url


def test_software_and_license_are_saved(client, services):
    """Программа и лицензия, добавленные в браузере, видны в приложении."""
    _admin(client)
    assert client.post("/software", data={"name": "Office 365",
                                          "kind": "office"}).status_code == 303
    software = services.licenses.software()
    assert any(item["name"] == "Office 365" for item in software)
    software_id = next(item["software_id"] for item in software
                       if item["name"] == "Office 365")
    assert client.post("/licenses", data={"software_id": software_id,
                                          "seats": 5}).status_code == 303
    licenses = services.licenses.licenses()
    assert licenses and licenses[0]["seats"] == 5


def test_server_stop_needs_admin_or_token(client):
    """Остановить сервер может администратор или ключ управления."""
    response = client.post("/api/server/stop")
    assert response.status_code == 403


def test_server_address_is_normalized():
    """Адрес веб-версии приводится к http://хост:порт."""
    assert normalize_url("192.168.0.10") == "http://192.168.0.10:8000"
    assert normalize_url("server:8010/") == "http://server:8010"
    assert normalize_url("") == "http://127.0.0.1:8000"
    assert normalize_url("https://cmdb.local") == "https://cmdb.local:8000"


def _free_port() -> int:
    """Свободный порт: на нём точно никто не слушает."""
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# --------------------------------------------------------------------- #
#  Инвентаризация с телефона
# --------------------------------------------------------------------- #
def test_inventory_needs_login(client):
    """Раздел инвентаризации не показывается без входа."""
    assert client.get("/inventory").status_code == 303
    assert client.get("/i/INV-1").status_code == 303


def test_inventory_menu_and_empty_page(client):
    """Пункт меню есть, страница открывается без проверок."""
    _admin(client)
    page = client.get("/inventory")
    assert page.status_code == 200
    assert "Инвентаризация" in page.text
    assert "Новая проверка" in page.text


def test_inventory_start_and_scan(client, services):
    """Проверка открывается, номер из сканера отмечается как найденный."""
    services.computers.create({"inventory_no": "INV-SCAN-1", "model": "Dell"})
    _admin(client)
    response = client.post("/inventory/start",
                           data={"title": "Кабинет 101", "scope": ""})
    assert response.status_code == 303
    session = services.inventory.current()
    assert session is not None
    assert session["title"] == "Кабинет 101"
    session_id = int(session["session_id"])

    page = client.get(f"/inventory?session={session_id}").text
    assert "INV-SCAN-1" in page
    assert "Сканер камерой" in page
    assert "cmdb_inventory_queue" in page, "очередь без сети"

    # Номер в нижнем регистре: сканер и наклейка дают разный регистр.
    marked = client.post(f"/inventory/{session_id}/scan",
                         data={"code": "inv-scan-1"})
    assert marked.status_code == 303
    totals = services.inventory.totals(session_id)
    assert totals["ok"] == 1 and totals["total"] == 1
    assert "Найдено" in client.get(
        f"/inventory?session={session_id}"
    ).text


def test_inventory_unknown_number_is_reported(client, services):
    """Неизвестный номер не отмечается: показывается ошибка."""
    _admin(client)
    client.post("/inventory/start", data={"title": "Проверка"})
    session_id = int(services.inventory.current()["session_id"])
    response = client.post(f"/inventory/{session_id}/scan",
                           data={"code": "НЕТ-ТАКОГО"},)
    assert response.status_code == 303
    assert "error=" in response.headers["location"]
    assert services.inventory.totals(session_id)["total"] == 0


def test_phone_page_opens_check_and_marks(client, services):
    """QR-страница /i/{код}: открыть проверку и отметить запись."""
    services.computers.create({"inventory_no": "INV-PHONE-1",
                               "model": "HP", "cabinet": "101"})
    _admin(client)

    # Проверки ещё нет: страница предлагает её открыть.
    page = client.get("/i/INV-PHONE-1")
    assert page.status_code == 200
    assert "Инвентаризация не открыта" in page.text
    assert "INV-PHONE-1" in page.text

    assert client.post("/i/INV-PHONE-1/start",
                       data={"title": "Телефон"}).status_code == 303
    session_id = int(services.inventory.current()["session_id"])

    page = client.get("/i/INV-PHONE-1").text
    assert "Найдено" in page
    assert "Не найдено" in page

    assert client.post("/i/INV-PHONE-1/mark",
                       data={"result": "ok"}).status_code == 303
    assert services.inventory.totals(session_id)["ok"] == 1
    page = client.get("/i/INV-PHONE-1").text
    assert "Уже отмечено: Найдено" in page


def test_phone_page_unknown_code(client):
    """Неизвестный QR-код даёт понятный ответ, а не ошибку."""
    _admin(client)
    response = client.get("/i/НЕТ-ЗАПИСИ")
    assert response.status_code == 404
    assert "не найден" in response.text


def test_inventory_protocol_shows_marks(client, services):
    """Протокол печатает отметки проверки."""
    services.computers.create({"inventory_no": "INV-PROT-1"})
    _admin(client)
    client.post("/inventory/start", data={"title": "Протокол"})
    session_id = int(services.inventory.current()["session_id"])
    client.post(f"/inventory/{session_id}/scan", data={"code": "INV-PROT-1"})
    page = client.get(f"/inventory/{session_id}/protocol")
    assert page.status_code == 200
    assert "INV-PROT-1" in page.text


def test_viewer_cannot_mark(client, app, services):
    """Роль «просмотр» видит проверку, но не отмечает."""
    services.computers.create({"inventory_no": "INV-VIEW-1"})
    _admin(client)
    client.post("/inventory/start", data={"title": "Чужая"})
    session_id = int(services.inventory.current()["session_id"])
    client.post("/logout")
    app.state.auth.add("guest2", GUEST_PASSWORD, "viewer")
    _login(client, "guest2", GUEST_PASSWORD)
    assert client.get(f"/inventory?session={session_id}").status_code == 200
    assert client.post(f"/inventory/{session_id}/mark",
                       data={"equipment_type": "pc",
                             "equipment_no": "INV-VIEW-1",
                             "result": "ok"}).status_code == 403
    assert client.post("/i/INV-VIEW-1/mark",
                       data={"result": "ok"}).status_code == 403


def test_label_qr_uses_public_url():
    """QR-код на наклейке ведёт на страницу /i/{номер}."""
    assert label_url("http://192.168.0.10:8000/", "PC-0001") == (
        "http://192.168.0.10:8000/i/PC-0001"
    )
    assert label_url("", "PC-0001") == ""
    page = render_labels([{"number": "PC-1",
                           "url": "http://srv:8000/i/PC-1"}])
    assert "PC-1" in page


def test_controller_reads_server_state(tmp_path):
    """Контроллер видит, что сервер не отвечает, и знает свой адрес."""
    controller = WebServerController(db_path=tmp_path / "cmdb.db")
    controller.port = _free_port()
    status = controller.local_status()
    assert status["running"] is False
    assert status["url"].startswith("http://127.0.0.1:")
    assert controller.db_path == tmp_path / "cmdb.db"
