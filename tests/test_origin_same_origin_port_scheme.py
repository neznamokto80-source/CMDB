"""Проверка Origin/Referer: тот же источник с учётом схемы и порта.

Same-origin запрос с https://192.168.1.163:8010 должен проходить.
Чужой источник, другой порт, другая схема, `null` и `//evil.example`
отклоняются. Браузер без Origin/Referer пропускается только при
Sec-Fetch-Site: same-origin.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from web.main import create_app  # noqa: E402
from web.security import WebSettings, origin_allowed  # noqa: E402

SECRET = secrets.token_urlsafe(32)
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
HOST = "192.168.1.163:8010"
ORIGIN = "https://192.168.1.163:8010"


def test_same_origin_with_port_and_scheme_allowed():
    assert origin_allowed(
        ORIGIN, "https://192.168.1.163:8010/login", HOST, (),
        BROWSER_UA, scheme="https",
    ) is True


def test_same_origin_rejects_other_port_and_scheme():
    for origin in (
        "https://192.168.1.163:9999",
        "http://192.168.1.163:8010",
        "https://192.168.1.163",
    ):
        assert origin_allowed(
            origin, "", HOST, (), BROWSER_UA, scheme="https",
        ) is False, origin
    assert origin_allowed(
        "", "https://192.168.1.163:9999/login", HOST, (), BROWSER_UA,
        scheme="https",
    ) is False


def test_same_origin_keeps_rejecting_null_and_foreign():
    for origin in ("null", "//evil.example", "https://evil.example", "not a url"):
        assert origin_allowed(
            origin, "", HOST, (), BROWSER_UA, scheme="https",
        ) is False, origin


def test_public_url_origin_allowed():
    assert origin_allowed(
        "https://cmdb.example.ru", "", "10.0.0.5:8000", (), BROWSER_UA,
        scheme="http", public_url="https://cmdb.example.ru",
    ) is True


def test_browser_without_headers_requires_same_origin_fetch_site():
    assert origin_allowed(
        "", "", HOST, (), BROWSER_UA, scheme="https",
    ) is False
    assert origin_allowed(
        "", "", HOST, (), BROWSER_UA, scheme="https",
        sec_fetch_site="cross-site",
    ) is False
    assert origin_allowed(
        "", "", HOST, (), BROWSER_UA, scheme="https",
        sec_fetch_site="same-origin",
    ) is True


def test_cli_without_headers_still_allowed():
    assert origin_allowed(
        "", "", HOST, (), "curl/8.0", scheme="https",
    ) is True


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(
            secret=SECRET, password_iterations=1000,
            public_url=ORIGIN, https_only=True,
            ssl_certfile="cert.pem", ssl_keyfile="key.pem",
        ),
    )
    return TestClient(app, base_url=ORIGIN, follow_redirects=False)


def _login(client: TestClient, **headers):
    data = {
        "login": "admin",
        "password": os.environ["CMDB_ADMIN_PASSWORD"],
    }
    return client.post("/login", data=data, headers=headers)


def test_login_accepts_browser_same_origin(client):
    response = _login(
        client, **{
            "User-Agent": BROWSER_UA,
            "Origin": ORIGIN,
            "Referer": ORIGIN + "/login",
            "Sec-Fetch-Site": "same-origin",
        },
    )
    assert response.status_code == 303


def test_login_accepts_browser_same_origin_without_origin_headers(client):
    response = _login(
        client,
        **{
            "User-Agent": BROWSER_UA,
            "Sec-Fetch-Site": "same-origin",
        },
    )
    assert response.status_code == 303


def test_login_rejects_foreign_port_scheme_and_null(client):
    for headers in (
        {"User-Agent": BROWSER_UA, "Origin": "https://192.168.1.163:9999"},
        {"User-Agent": BROWSER_UA, "Origin": "http://192.168.1.163:8010"},
        {"User-Agent": BROWSER_UA, "Origin": "null"},
        {"User-Agent": BROWSER_UA, "Origin": "//evil.example"},
    ):
        assert _login(client, **headers).status_code == 403, headers
