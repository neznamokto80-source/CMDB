"""Заголовки безопасности и CSP.

На всех ответах: nosniff, запрет рамки, Referrer-Policy и CSP. Встроенные
скрипты и стили работают только с номером страницы, поэтому фильтры и
подтверждения продолжают работать. HSTS — только при HTTPS.
"""
from __future__ import annotations

import os
import re
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = secrets.token_urlsafe(32)
PASSWORD = "Str-" + secrets.token_hex(8) + "!aA1"


def _client(tmp_path, base_url: str = "https://testserver") -> TestClient:
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url=base_url, follow_redirects=False)


def _login(client: TestClient) -> None:
    assert client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    ).status_code == 303
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions ORDER BY created_at DESC LIMIT 1"
    )
    token = str(rows[0][0])
    assert client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": token,
    }).status_code == 303


def test_headers_on_login_page(tmp_path):
    client = _client(tmp_path)
    response = client.get("/login")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert "Strict-Transport-Security" in response.headers


def test_headers_on_every_page(tmp_path):
    client = _client(tmp_path)
    _login(client)
    for url in ("/search", "/entity/computers", "/reports", "/audit"):
        response = client.get(url)
        assert response.status_code == 200, url
        assert response.headers["X-Content-Type-Options"] == "nosniff", url
        assert "Content-Security-Policy" in response.headers, url


def test_csp_nonce_matches_page(tmp_path):
    """Номер CSP совпадает с номером у скрипта и стиля."""
    client = _client(tmp_path)
    _login(client)
    response = client.get("/entity/computers")
    policy = response.headers["Content-Security-Policy"]
    nonce = re.search(r"'nonce-([^']+)'", policy).group(1)
    assert f"<style nonce='{nonce}'>" in response.text
    assert f"<script nonce='{nonce}'>" in response.text


def test_no_inline_handlers_or_javascript_urls(tmp_path):
    """CSP запрещает встроенные обработчики: их в разметке нет."""
    client = _client(tmp_path)
    _login(client)
    for url in ("/entity/computers", "/inventory", "/accounts"):
        page = client.get(url).text
        assert "onsubmit=" not in page, url
        assert "onclick=" not in page, url
        assert "javascript:" not in page, url


def test_hsts_only_over_https(tmp_path):
    client = _client(tmp_path, base_url="https://testserver")
    response = client.get("/login")
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000"
    local_http = _client(tmp_path, base_url="http://127.0.0.1")
    health = local_http.get("/health")
    assert health.status_code == 200
    assert "Strict-Transport-Security" not in health.headers
