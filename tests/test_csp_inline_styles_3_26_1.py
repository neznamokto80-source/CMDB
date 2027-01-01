"""CSP и встроенные стили (3.26.1): разметка без атрибута style.

Заголовок style-src пропускает только стили с номером страницы.
Атрибут style в разметке браузер отбрасывает: поля формы правки
перестают занимать всю ширину, кнопки ломают сетку. Проверяем, что
страницы не содержат style=, а нужные классы есть в разметке.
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
from web.main import create_app  # noqa: E402

ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"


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
    return ApiClient(app, base_url="https://testserver",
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
    if response.status_code == 401:
        # Пароль уже сменён при первом входе в этом тесте.
        response = client.post(
            "/login",
            data={"login": "admin", "password": ADMIN_PASSWORD},
        )
    assert response.status_code == 303
    if "/password" in response.headers.get("location", ""):
        response = client.post(
            "/password",
            data={"new_password": ADMIN_PASSWORD,
                  "repeat_password": ADMIN_PASSWORD},
        )
        assert response.status_code == 303


def _no_inline_style(response, url: str) -> None:
    assert response.status_code == 200, url
    # Атрибут style= не должен попадать в разметку: CSP его отбрасывает.
    assert not re.search(r"\sstyle\s*=", response.text), url
    policy = response.headers.get("Content-Security-Policy", "")
    assert "style-src" in policy
    assert "unsafe-inline" not in policy


def test_admin_pages_have_no_inline_styles(client, services):
    _admin(client)
    for url in ("/settings", "/org", "/accounts",
                "/entity/computers/import", "/entity/computers"):
        _no_inline_style(client.get(url), url)
    assert "class='check-label'" in client.get("/settings").text
