"""P1 аудита портала 3.26.4: вложения, роль viewer, перевыпуск 2FA.

Тесты работают только с временными базами и профилями из conftest.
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
from services import totp  # noqa: E402
from services.auth_service import AuthService  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = secrets.token_urlsafe(32)
PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
REQUESTER_PASSWORD = "Portal-" + secrets.token_hex(8) + "!aA1"
OTHER_PASSWORD = "Other-" + secrets.token_hex(8) + "!aA1"
VIEW_PASSWORD = "View-" + secrets.token_hex(8) + "!aA1"
PDF = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\n"


class ApiClient(TestClient):
    """Клиент с автоматической подстановкой номера формы (CSRF)."""

    def _csrf(self) -> str:
        try:
            rows = self.app.state.database.query(
                "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
                " ORDER BY created_at DESC LIMIT 1"
            )
        except Exception:  # noqa: BLE001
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


def _client(tmp_path) -> ApiClient:
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return ApiClient(app, base_url="https://testserver",
                     follow_redirects=False)


def _login(client: TestClient, login: str, password: str) -> None:
    response = client.post("/login",
                           data={"login": login, "password": password})
    assert response.status_code == 303, response.text[:400]


def _admin(client: TestClient) -> None:
    _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    response = client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
    })
    assert response.status_code == 303


def _make_requester(services, login, user_login):
    services.users.create({"login": user_login, "fio": "Тестовый Пользователь"})
    services.auth.add(login, REQUESTER_PASSWORD, "requester",
                      full_name="Тестовый Пользователь", department="ИТ")
    app_user = services.database.query_one(
        "SELECT id FROM app_users WHERE login = ?", (login,)
    )
    cmdb_user = services.database.query_one(
        "SELECT user_id FROM users WHERE login = ? AND valid_to IS NULL",
        (user_login,),
    )
    services.auth.link_user(int(app_user["id"]), int(cmdb_user["user_id"]),
                            actor="admin")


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


def _add_clean_attachment(database, tmp_path, entity, key, author):
    source = tmp_path / f"file-{secrets.token_hex(3)}.pdf"
    source.write_bytes(PDF)
    services = AppServices(database, user="setup")
    attachment_id = services.attachments.add(
        entity, key, source, "файл", author
    )
    database.execute(
        "UPDATE attachments SET av_status = 'clean' WHERE attachment_id = ?",
        (attachment_id,),
    )
    return attachment_id


# ------------------------------------------------------------------ #
#  P1-1. Вложения: заявитель получает только вложения своих заявок
# ------------------------------------------------------------------ #
def test_requester_downloads_own_ticket_attachment(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    services = AppServices(database, user="setup")
    _admin(client)
    _make_requester(services, "req1", "user001")
    client.post("/logout")
    number = _create_ticket(client, services, "req1", REQUESTER_PASSWORD,
                            "Своя заявка")
    attachment_id = _add_clean_attachment(
        database, tmp_path, "tickets", number, "req1"
    )
    _login(client, "req1", REQUESTER_PASSWORD)
    response = client.get(f"/attachment/{attachment_id}")
    assert response.status_code == 200, response.text[:400]


def test_requester_cannot_download_foreign_ticket_attachment(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    services = AppServices(database, user="setup")
    _admin(client)
    _make_requester(services, "req1", "user001")
    _make_requester(services, "req2", "user002")
    client.post("/logout")
    foreign = _create_ticket(client, services, "req2", REQUESTER_PASSWORD,
                             "Чужая заявка")
    attachment_id = _add_clean_attachment(
        database, tmp_path, "tickets", foreign, "req2"
    )
    _login(client, "req1", REQUESTER_PASSWORD)
    assert client.get(f"/attachment/{attachment_id}").status_code == 404


def test_requester_cannot_download_record_attachment_via_department(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    services = AppServices(database, user="setup")
    _admin(client)
    services.users.create({"login": "ivanov", "fio": "Иванов Иван",
                           "department": "ИТ"})
    services.computers.create({"inventory_no": "INV-IT-1",
                               "owner": "Иванов Иван"})
    services.computers.create({"inventory_no": "INV-EMPTY-1"})
    services.auth.add("req_it", OTHER_PASSWORD, "requester",
                      department="ИТ")
    owned = _add_clean_attachment(
        database, tmp_path, "computers", "INV-IT-1", "setup"
    )
    empty = _add_clean_attachment(
        database, tmp_path, "computers", "INV-EMPTY-1", "setup"
    )
    client.post("/logout")
    _login(client, "req_it", OTHER_PASSWORD)
    for attachment_id in (owned, empty):
        assert client.get(f"/attachment/{attachment_id}").status_code == 404


# ------------------------------------------------------------------ #
#  P1-2. viewer: нет HTML-портала и нет ни одного POST
# ------------------------------------------------------------------ #
def test_viewer_cannot_open_portal_html_pages(tmp_path):
    client = _client(tmp_path)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add("guest", VIEW_PASSWORD, "viewer")
    _login(client, "guest", VIEW_PASSWORD)
    for url in ("/portal", "/portal/new", "/portal/tickets"):
        assert client.get(url).status_code == 403, url


def test_viewer_cannot_create_ticket_via_portal(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    auth.add("guest", VIEW_PASSWORD, "viewer")
    _login(client, "guest", VIEW_PASSWORD)
    before = int(database.scalar(
        "SELECT COUNT(*) FROM tickets_data WHERE valid_to IS NULL",
        default=0,
    ))
    response = client.post("/portal/tickets", data={
        "title": "Заявка от viewer", "description": "Нельзя",
        "item_id": "request",
    })
    assert response.status_code == 403
    after = int(database.scalar(
        "SELECT COUNT(*) FROM tickets_data WHERE valid_to IS NULL",
        default=0,
    ))
    assert after == before


def test_viewer_any_post_is_forbidden(tmp_path):
    client = _client(tmp_path)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add("guest", VIEW_PASSWORD, "viewer")
    _login(client, "guest", VIEW_PASSWORD)
    for url in ("/portal/tickets", "/portal/tickets/HD-00001/edit",
                "/portal/tickets/HD-00001/comment",
                "/portal/tickets/HD-00001/confirm",
                "/portal/tickets/HD-00001/return",
                "/entity/computers", "/security/setup"):
        response = client.post(url, data={})
        assert response.status_code == 403, url


# ------------------------------------------------------------------ #
#  P1-3. Перевыпуск 2FA: пароль, действующий код, старая 2FA жива
# ------------------------------------------------------------------ #
def _enable_2fa(client, login):
    auth = client.app.state.auth
    setup = auth.setup_totp(login)
    secret = setup["secret"]
    code = totp.totp_code(secret)
    codes = auth.confirm_totp(login, code)
    assert codes is not None
    return secret


def _login_2fa(client, login, password, secret):
    response = client.post("/login", data={
        "login": login, "password": password,
        "totp_code": totp.totp_code(secret),
    })
    assert response.status_code == 303, response.text[:400]


def _security_client(tmp_path, login="sec", password=PASSWORD,
                     two_factor=False):
    client = _client(tmp_path)
    _admin(client)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add(login, password, "editor", full_name="Тест 2FA")
    client.post("/logout")
    secret = _enable_2fa(client, login) if two_factor else None
    if two_factor:
        _login_2fa(client, login, password, secret)
    else:
        _login(client, login, password)
    return client, secret


def _row(client, login):
    return dict(client.app.state.database.query_one(
        "SELECT totp_enabled, totp_secret FROM app_users WHERE login = ?",
        (login,),
    ))


def test_2fa_setup_requires_current_password(tmp_path):
    client, _ = _security_client(tmp_path)
    response = client.post("/security/setup", data={})
    assert response.status_code == 400
    response = client.post("/security/setup", data={"password": "Wrong-1!"})
    assert response.status_code == 400
    assert int(_row(client, "sec")["totp_enabled"]) == 0
    response = client.post("/security/setup", data={"password": PASSWORD})
    assert response.status_code == 200
    assert "Секрет:" in response.text
    # До подтверждения 2FA ещё не включена.
    assert int(_row(client, "sec")["totp_enabled"]) == 0


def test_2fa_reissue_requires_code_and_keeps_old_2fa(tmp_path):
    client, old_secret = _security_client(tmp_path, two_factor=True)
    old_code = totp.totp_code(old_secret)
    # Без пароля и без кода — отказ, старая 2FA работает.
    assert client.post("/security/setup", data={
        "code": old_code,
    }).status_code == 400
    assert client.post("/security/setup", data={
        "password": PASSWORD,
    }).status_code == 400
    assert client.post("/security/setup", data={
        "password": PASSWORD, "code": "000000",
    }).status_code == 400
    row = _row(client, "sec")
    assert int(row["totp_enabled"]) == 1
    assert row["totp_secret"] == old_secret

    # С паролем и действующим кодом: новая 2FA только подготовлена.
    response = client.post("/security/setup", data={
        "password": PASSWORD, "code": old_code,
    })
    assert response.status_code == 200
    match = re.search(r"Секрет:</b>\s*([A-Z2-7]+)", response.text)
    assert match is not None
    new_secret = match.group(1)
    assert new_secret != old_secret
    row = _row(client, "sec")
    assert int(row["totp_enabled"]) == 1
    assert row["totp_secret"] == old_secret
    # Старый действующий код всё ещё подтверждается.
    assert client.app.state.auth.verify_totp("sec", old_code)


def test_2fa_confirm_requires_password_and_current_code(tmp_path):
    client, old_secret = _security_client(tmp_path, two_factor=True)
    old_code = totp.totp_code(old_secret)
    response = client.post("/security/setup", data={
        "password": PASSWORD, "code": old_code,
    })
    assert response.status_code == 200
    new_secret = re.search(
        r"Секрет:</b>\s*([A-Z2-7]+)", response.text
    ).group(1)
    new_code = totp.totp_code(new_secret)

    # Без пароля, без текущего кода — отказ, секрет прежний.
    assert client.post("/security/confirm", data={
        "code": new_code,
    }).status_code == 400
    assert client.post("/security/confirm", data={
        "password": PASSWORD, "code": new_code,
    }).status_code == 400
    row = _row(client, "sec")
    assert int(row["totp_enabled"]) == 1
    assert row["totp_secret"] == old_secret

    response = client.post("/security/confirm", data={
        "password": PASSWORD, "current_code": old_code, "code": new_code,
    })
    assert response.status_code == 200
    row = _row(client, "sec")
    assert int(row["totp_enabled"]) == 1
    assert row["totp_secret"] == new_secret


def test_2fa_disable_requires_password_and_code(tmp_path):
    client, secret = _security_client(tmp_path, two_factor=True)
    code = totp.totp_code(secret)
    assert client.post("/security/disable", data={"code": code}).status_code == 400
    assert client.post("/security/disable", data={
        "password": "Wrong-1!", "code": code,
    }).status_code == 400
    assert client.post("/security/disable", data={
        "password": PASSWORD, "code": "000000",
    }).status_code == 400
    assert int(_row(client, "sec")["totp_enabled"]) == 1
    response = client.post("/security/disable", data={
        "password": PASSWORD, "code": code,
    })
    assert response.status_code == 303
    assert int(_row(client, "sec")["totp_enabled"]) == 0


def test_2fa_regenerate_requires_password_and_code(tmp_path):
    client, secret = _security_client(tmp_path, two_factor=True)
    code = totp.totp_code(secret)
    assert client.post("/security/regenerate", data={"code": code}).status_code == 400
    assert client.post("/security/regenerate", data={
        "password": PASSWORD, "code": "000000",
    }).status_code == 400
    response = client.post("/security/regenerate", data={
        "password": PASSWORD, "code": code,
    })
    assert response.status_code == 200
    assert "Коды восстановления" in response.text
