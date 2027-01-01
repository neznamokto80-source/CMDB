"""P2 аудита портала 3.26.4: редирект, Origin, чужая заявка, сброс
пароля, фильтр device, внутренние заметки viewer, размер тела и CSRF.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import AppServices  # noqa: E402
from services import auth_service  # noqa: E402
from services.auth_service import AuthService  # noqa: E402
from utils.errors import NotFoundError, ValidationError  # noqa: E402
from web import main as web_main  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = secrets.token_urlsafe(32)
PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
USER_PASSWORD = "Usr-" + secrets.token_hex(8) + "!aA1"
REQUESTER_PASSWORD = "Portal-" + secrets.token_hex(8) + "!aA1"
VIEW_PASSWORD = "View-" + secrets.token_hex(8) + "!aA1"


class ApiClient(TestClient):
    """Клиент с CSRF-номером в заголовке и в полях формы."""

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


def _client(tmp_path, **kwargs) -> ApiClient:
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return ApiClient(app, base_url="https://testserver",
                     follow_redirects=False, **kwargs)


def _plain(tmp_path, **kwargs) -> TestClient:
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url="https://testserver",
                      follow_redirects=False, **kwargs)


def _csrf(client: TestClient) -> str:
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )
    return str(rows[0][0]) if rows else ""


def _login(client: TestClient, login: str, password: str) -> None:
    response = client.post("/login",
                           data={"login": login, "password": password})
    assert response.status_code == 303, response.text[:400]


def _admin(client: TestClient) -> None:
    _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    response = client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": _csrf(client),
    })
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


def _services(app) -> AppServices:
    return AppServices(app.state.database, user="setup",
                       itsm_database=getattr(app.state, "itsm_database", None))


# ------------------------------------------------------------------ #
#  P2-1. Открытая переадресация после входа
# ------------------------------------------------------------------ #
def test_login_next_allows_only_safe_relative_path(tmp_path):
    client = _plain(tmp_path)
    database = client.app.state.database
    AuthService(database, iterations=1000).add(
        "user", USER_PASSWORD, "editor"
    )
    for bad in ("//evil.example/x", "https://evil.example/x",
                "/\\evil.example/x", "/\tevil", "/ok\r\nX-Test: 1",
                "javascript:alert(1)", "///evil.example"):
        response = client.post("/login", data={
            "login": "user", "password": USER_PASSWORD, "next": bad,
        })
        assert response.status_code == 303, bad
        assert response.headers["location"] == "/overview", bad
    response = client.post("/login", data={
        "login": "user", "password": USER_PASSWORD,
        "next": "/search?q=abc",
    })
    assert response.status_code == 303
    assert response.headers["location"] == "/search?q=abc"


def test_login_next_for_requester_goes_to_portal(tmp_path):
    client = _plain(tmp_path)
    AuthService(client.app.state.database, iterations=1000).add(
        "req", USER_PASSWORD, "requester"
    )
    response = client.post("/login", data={
        "login": "req", "password": USER_PASSWORD,
        "next": "//evil.example/x",
    })
    assert response.status_code == 303
    assert response.headers["location"] == "/portal"


# ------------------------------------------------------------------ #
#  P2-2. Origin/Referer и CSRF у /logout
# ------------------------------------------------------------------ #
def test_origin_rejects_null_and_unparseable(tmp_path):
    client = _plain(tmp_path)
    AuthService(client.app.state.database, iterations=1000).add(
        "user", USER_PASSWORD, "editor"
    )
    for headers in (
        {"Origin": "null"},
        {"Referer": "null"},
        {"Origin": "http://[::1"},
        {"Origin": "not a url"},
        {"Referer": "http://[::1"},
    ):
        response = client.post("/login", data={
            "login": "user", "password": USER_PASSWORD,
        }, headers=headers)
        assert response.status_code == 403, headers


def test_missing_origin_allowed_only_for_non_browser(tmp_path):
    client = _plain(tmp_path)
    AuthService(client.app.state.database, iterations=1000).add(
        "user", USER_PASSWORD, "editor"
    )
    browser = client.post("/login", data={
        "login": "user", "password": USER_PASSWORD,
    }, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    assert browser.status_code == 403
    cli = client.post("/login", data={
        "login": "user", "password": USER_PASSWORD,
    }, headers={"User-Agent": "curl/8.0"})
    assert cli.status_code == 303
    with_origin = client.post("/login", data={
        "login": "user", "password": USER_PASSWORD,
    }, headers={"User-Agent": "Mozilla/5.0", "Origin": "https://testserver"})
    assert with_origin.status_code == 303


def test_logout_requires_csrf_token(tmp_path):
    client = _plain(tmp_path)
    AuthService(client.app.state.database, iterations=1000).add(
        "user", USER_PASSWORD, "editor"
    )
    _login(client, "user", USER_PASSWORD)
    no_token = client.post("/logout")
    assert no_token.status_code == 403
    assert client.get("/overview").status_code == 200
    token = _csrf(client)
    ok = client.post("/logout", data={"csrf_token": token})
    assert ok.status_code == 303
    assert client.get("/overview").status_code == 303


# ------------------------------------------------------------------ #
#  P2-3. Чужая заявка: одинаковый 404
# ------------------------------------------------------------------ #
def _tickets_setup(client):
    database = client.app.state.database
    services = _services(client.app)
    _admin(client)
    _make_requester(services, "req1", "user001")
    _make_requester(services, "req2", "user002")
    client.post("/logout")
    _login(client, "req2", REQUESTER_PASSWORD)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item = next(x for x in catalog if x["code"] == "request")
    response = client.post("/api/portal/requests", json={
        "item_id": int(item["item_id"]), "title": "Чужая",
        "description": "Описание",
    })
    assert response.status_code == 201
    number = response.json()["interaction"]["ticket_number"]
    client.post("/logout")
    _login(client, "req1", REQUESTER_PASSWORD)
    return number


def test_foreign_ticket_edit_is_same_404_as_missing(tmp_path):
    client = _client(tmp_path)
    other = _tickets_setup(client)
    foreign = client.post(f"/api/portal/tickets/{other}/edit", json={
        "title": "Взлом",
    })
    missing = client.post("/api/portal/tickets/HD-99999/edit", json={
        "title": "Взлом",
    })
    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json() == missing.json()
    html = client.post(f"/portal/tickets/{other}/edit", data={
        "title": "Взлом", "description": "x", "priority": "low",
    })
    assert html.status_code == 404


def test_portal_update_ticket_foreign_raises_not_found(tmp_path):
    client = _client(tmp_path)
    other = _tickets_setup(client)
    services = _services(client.app)
    with pytest.raises(NotFoundError):
        services.itsm.portal_update_ticket(other, "req1", {"title": "Взлом"})
    with pytest.raises(NotFoundError):
        services.itsm.portal_update_ticket("HD-99999", "req1",
                                           {"title": "Взлом"})


# ------------------------------------------------------------------ #
#  P2-4. Сброс пароля: одинаковое время для неудач
# ------------------------------------------------------------------ #
def test_keyword_reset_failures_do_dummy_hash_and_pause(
        database, monkeypatch):
    auth = AuthService(database, iterations=1000)
    active_id = auth.add("hasword", USER_PASSWORD, "editor",
                         reset_keyword="word123")
    no_word_id = auth.add("noword", USER_PASSWORD, "editor")
    inactive_id = auth.add("inactive", USER_PASSWORD, "editor",
                           reset_keyword="word123")
    auth.set_active(inactive_id, False)
    assert active_id and no_word_id

    pauses: list = []
    hashes: list = []
    original_hash = auth_service.hash_password

    def spy_pause(*args, **kwargs):
        pauses.append(args or kwargs)

    def spy_hash(password, salt=None, iterations=None):
        hashes.append(iterations or auth_service.ITERATIONS)
        return original_hash(password, salt, iterations)

    monkeypatch.setattr(auth, "_pause", spy_pause)
    monkeypatch.setattr(auth_service, "hash_password", spy_hash)

    for login, keyword in (
        ("nobody", "word123"),
        ("inactive", "word123"),
        ("noword", "word123"),
        ("hasword", "wrong"),
    ):
        pauses.clear()
        hashes.clear()
        with pytest.raises(ValidationError):
            auth.reset_password_by_keyword(
                login, keyword, "Fresh-" + secrets.token_hex(6) + "!aA1"
            )
        assert pauses and bool(pauses[-1][0]) is True, login
        assert hashes and all(value == 1000 for value in hashes), login


# ------------------------------------------------------------------ #
#  P2-5. Фильтр device в отдельной itsm.db
# ------------------------------------------------------------------ #
def test_ticket_list_device_filter_uses_separate_itsm_db(tmp_path):
    client = _client(tmp_path, raise_server_exceptions=False)
    database = client.app.state.database
    services = _services(client.app)
    services.computers.create({"inventory_no": "PC-1"})
    _admin(client)
    created = client.post("/api/tickets", json={
        "ticket_type": "interaction", "title": "С техникой",
        "description": "desc", "devices": ["PC-1"],
    })
    assert created.status_code == 201, created.text
    number = created.json()["ticket_number"]
    found = client.get("/api/tickets?device=PC-1")
    assert found.status_code == 200, found.text
    assert found.json()["count"] == 1
    assert found.json()["items"][0]["ticket_number"] == number
    empty = client.get("/api/tickets?device=PC-404")
    assert empty.status_code == 200
    assert empty.json()["count"] == 0
    direct = services.itsm.list_tickets(device="PC-1")
    assert [item["ticket_number"] for item in direct] == [number]


# ------------------------------------------------------------------ #
#  P2-6. Внутренние заметки видны только admin/editor
# ------------------------------------------------------------------ #
def test_viewer_does_not_see_internal_comments(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    auth.add("guest", VIEW_PASSWORD, "viewer")
    auth.add("boss", USER_PASSWORD, "editor")
    services = _services(client.app)
    ticket = services.itsm.create_ticket("interaction", "Заметки",
                                         author="setup")
    number = ticket["ticket_number"]
    services.itsm.add_activity(number, "Секретная заметка",
                               user="setup", is_public=False)
    services.itsm.add_activity(number, "Публичная заметка",
                               user="setup", is_public=True)

    _login(client, "guest", VIEW_PASSWORD)
    page = client.get(f"/tickets/{number}")
    assert page.status_code == 200
    assert "Публичная заметка" in page.text
    assert "Секретная заметка" not in page.text
    api = client.get(f"/api/tickets/{number}")
    assert api.status_code == 200
    messages = [item["message"] for item in api.json()["activities"]]
    assert "Публичная заметка" in messages
    assert "Секретная заметка" not in messages

    client.post("/logout")
    _login(client, "boss", USER_PASSWORD)
    api = client.get(f"/api/tickets/{number}")
    messages = [item["message"] for item in api.json()["activities"]]
    assert "Секретная заметка" in messages
    page = client.get(f"/tickets/{number}")
    assert "Секретная заметка" in page.text


# ------------------------------------------------------------------ #
#  P2-7. Размер тела до разбора, CSRF API из заголовка, лимит файла
# ------------------------------------------------------------------ #
def test_request_body_over_limit_returns_413(tmp_path, monkeypatch):
    client = _plain(tmp_path)
    AuthService(client.app.state.database, iterations=1000).add(
        "user", USER_PASSWORD, "editor"
    )
    monkeypatch.setattr(web_main, "MAX_REQUEST_BYTES", 256, raising=False)
    response = client.post("/login", data={
        "login": "user", "password": USER_PASSWORD,
        "padding": "x" * 1024,
    })
    assert response.status_code == 413


def test_multipart_file_part_over_limit_returns_413(tmp_path, monkeypatch):
    client = _client(tmp_path)
    services = _services(client.app)
    services.computers.create({"inventory_no": "INV-BIG-1"})
    _admin(client)
    monkeypatch.setattr(web_main, "MAX_FILE_BYTES", 100, raising=False)
    response = client.post(
        "/entity/computers/INV-BIG-1/attach",
        data={"caption": "большой"},
        files={"file": ("big.pdf", b"%PDF-1.4\n" + b"x" * 512,
                        "application/pdf")},
    )
    assert response.status_code == 413


def test_api_csrf_token_read_only_from_header(tmp_path):
    client = _plain(tmp_path)
    database = client.app.state.database
    services = _services(client.app)
    _admin(client)
    _make_requester(services, "req1", "user001")
    client.post("/logout", data={"csrf_token": _csrf(client)})
    _login(client, "req1", REQUESTER_PASSWORD)
    token = _csrf(client)
    catalog = client.get("/api/portal/catalog").json()["items"]
    item = next(x for x in catalog if x["code"] == "request")
    payload = {
        "item_id": int(item["item_id"]), "title": "Из формы",
        "description": "Описание", "csrf_token": token,
    }
    # Для API токен из тела формы не принимается: ответ 403.
    body_only = client.post("/api/portal/requests", data=payload)
    assert body_only.status_code == 403
    header_ok = client.post(
        "/api/portal/requests", data=payload,
        headers={"x-csrf-token": token},
    )
    assert header_ok.status_code == 201, header_ok.text
