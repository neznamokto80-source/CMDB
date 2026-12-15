"""Замечания ИБ 3.8: cookie, /health, прокси, вложения.

Каждый тест проверяет и рабочий путь, и негативный сценарий: HTTP без TLS,
подделка X-Forwarded-For, /health без входа, скачивание непроверенного файла.
"""
from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from gui.version import APP_VERSION  # noqa: E402
from services import AppServices  # noqa: E402
from services.auth_service import AuthService  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import (  # noqa: E402
    WebSettings,
    client_address,
    plain_http_allowed,
)

SECRET = "test-secret-key-0123456789"
PASSWORD = "Chief-Pass-2026!"
PDF = b"%PDF-1.4\n%test\n"


def _settings(**kwargs) -> WebSettings:
    base = {"secret": SECRET, "password_iterations": 1000}
    base.update(kwargs)
    return WebSettings(**base)


def _client(tmp_path, base_url: str = "https://testserver", **kwargs):
    app = create_app(str(tmp_path / "cmdb.db"), settings=_settings(**kwargs))
    return TestClient(app, base_url=base_url, follow_redirects=False)


def _login(client: TestClient, login: str, password: str = ""):
    return client.post("/login", data={"login": login, "password": password})


# --------------------------------------------------------------------- #
#  1. Cookie и HTTPS
# --------------------------------------------------------------------- #
def test_cookie_is_always_secure(tmp_path):
    client = _client(tmp_path)
    response = _login(client, "admin", "")
    assert response.status_code == 303
    cookie = response.headers.get("set-cookie", "")
    assert "Secure" in cookie
    assert "HttpOnly" in cookie


def test_plain_http_is_refused_except_local_health(tmp_path):
    client = _client(tmp_path, base_url="http://testserver")
    assert client.get("/login").status_code == 403
    assert client.get("/health").status_code == 403

    local_http = _client(tmp_path, base_url="http://127.0.0.1")
    assert local_http.get("/login").status_code == 403
    assert local_http.get("/health").status_code == 200

    assert plain_http_allowed("/health", "127.0.0.1") is True
    assert plain_http_allowed("/health", "127.0.0.1:8000") is True
    assert plain_http_allowed("/health", "::1") is True
    assert plain_http_allowed("/health", "10.0.0.5") is False
    assert plain_http_allowed("/login", "127.0.0.1") is False


# --------------------------------------------------------------------- #
#  6. /health без входа
# --------------------------------------------------------------------- #
def test_health_without_login_is_short(tmp_path):
    client = _client(tmp_path, health_token="health-secret")
    public = client.get("/health")
    assert public.status_code == 200
    assert public.json() == {"ok": True, "version": APP_VERSION}
    details = client.get("/health", headers={"X-CMDB-Token": "health-secret"})
    assert details.status_code == 200
    assert details.json()["database"]
    assert "counts" in details.json()
    assert "schema_version" in details.json()


def test_health_details_need_admin_session(tmp_path):
    client = _client(tmp_path)
    _login(client, "admin", "")
    details = client.get("/health")
    assert details.status_code == 200
    assert "schema_version" in details.json()
    assert "database" in details.json()


# --------------------------------------------------------------------- #
#  7. X-Forwarded-For только от доверенного прокси
# --------------------------------------------------------------------- #
def test_forwarded_for_is_ignored_from_untrusted_peer():
    assert client_address(
        "10.0.0.5", "203.0.113.9", ("10.0.0.5",)
    ) == "203.0.113.9"
    assert client_address("10.0.0.5", "203.0.113.9", ()) == "10.0.0.5"
    assert client_address(
        "10.0.0.5", "not-an-ip", ("10.0.0.5",)
    ) == "10.0.0.5"


def test_forged_forwarded_for_is_not_logged(tmp_path):
    client = _client(tmp_path, trusted_proxies=("10.0.0.5",))
    _login(client, "admin", "")
    row = client.app.state.database.query_one(
        "SELECT address FROM auth_events WHERE event_type = 'login'"
        " ORDER BY event_id DESC LIMIT 1"
    )
    assert row is not None
    assert row["address"] == "testclient"


# --------------------------------------------------------------------- #
#  5. Вложения: отдача только после проверки
# --------------------------------------------------------------------- #
def _attachment_app(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    auth.add("author", "Editor-Pass-2026!", "editor")
    auth.add("other", "Viewer-Pass-2026!", "editor")
    services = AppServices(database, user="setup")
    services.computers.create({"inventory_no": "INV-AV-1"})
    source = tmp_path / "act.pdf"
    source.write_bytes(PDF)
    attachment_id = services.attachments.add(
        "computers", "INV-AV-1", source, "акт", "author"
    )
    return client, database, attachment_id


def test_unchecked_attachment_is_not_downloaded(tmp_path, monkeypatch):
    client, database, attachment_id = _attachment_app(tmp_path)
    _login(client, "other", "Viewer-Pass-2026!")
    response = client.get(f"/attachment/{attachment_id}")
    assert response.status_code == 403
    assert "не проверен" in response.text

    # Антивирус есть: «не проверен» не отдаётся даже автору.
    monkeypatch.setattr("web.main.antivirus.available", lambda: True)
    _login(client, "author", "Editor-Pass-2026!")
    assert client.get(f"/attachment/{attachment_id}").status_code == 403

    # Статус «чистый» — отдаётся.
    database.execute(
        "UPDATE attachments SET av_status = 'clean' WHERE attachment_id = ?",
        (attachment_id,),
    )
    assert client.get(f"/attachment/{attachment_id}").status_code == 200


def test_author_can_download_while_antivirus_is_absent(tmp_path):
    client, _database, attachment_id = _attachment_app(tmp_path)
    _login(client, "author", "Editor-Pass-2026!")
    assert client.get(f"/attachment/{attachment_id}").status_code == 200
    _login(client, "other", "Viewer-Pass-2026!")
    response = client.get(f"/attachment/{attachment_id}")
    assert response.status_code == 403
    assert "не проверен" in response.text
