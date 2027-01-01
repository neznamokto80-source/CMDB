"""2FA: доступ к настройкам из портала заявителя и из программы.

Веб: заявитель открывает «Моя безопасность», включает 2FA, подтверждает
кодом и входит с кодом. Программа: пункт меню «Двухфакторная
аутентификация…» и кнопка «Сбросить 2FA» в окне «Пользователи и роли».
"""
from __future__ import annotations

import copy
import os
import re
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import totp  # noqa: E402
from services.auth_service import AuthService  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = secrets.token_urlsafe(32)
REQUESTER_PASSWORD = "Portal-" + secrets.token_hex(8) + "!aA1"


class CsrfClient(TestClient):
    """Клиент с номером формы в заголовке."""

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
            headers = dict(kwargs.get("headers") or {})
            headers.setdefault("x-csrf-token", self._csrf())
            kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    auth = AuthService(app.state.database, iterations=1000)
    auth.add("req", REQUESTER_PASSWORD, "requester",
             full_name="Заявитель Тест")
    return CsrfClient(app, base_url="https://testserver",
                      follow_redirects=False)


def test_requester_opens_security_and_has_menu_link(client):
    assert client.post("/login", data={
        "login": "req", "password": REQUESTER_PASSWORD,
    }).status_code == 303
    portal = client.get("/portal")
    assert portal.status_code == 200
    assert "href='/security'" in portal.text
    page = client.get("/security")
    assert page.status_code == 200
    assert "Двухфакторная аутентификация" in page.text
    assert "action='/security/setup'" in page.text


def test_requester_enables_2fa_and_logs_in_with_code(client):
    assert client.post("/login", data={
        "login": "req", "password": REQUESTER_PASSWORD,
    }).status_code == 303
    setup = client.post("/security/setup", data={
        "password": REQUESTER_PASSWORD,
    })
    assert setup.status_code == 200
    match = re.search(r"Секрет:</b>\s*([A-Z2-7]+)", setup.text)
    assert match, setup.text[:500]
    secret = match.group(1)
    confirmed = client.post("/security/confirm", data={
        "password": REQUESTER_PASSWORD, "code": totp.totp_code(secret),
    })
    assert confirmed.status_code == 200
    assert "Коды восстановления" in confirmed.text
    assert client.app.state.auth.totp_enabled("req")
    # После включения 2FA прежний сеанс завершён: нужен вход с кодом.
    assert client.get("/portal").status_code == 303
    no_code = client.post("/login", data={
        "login": "req", "password": REQUESTER_PASSWORD,
    })
    assert no_code.status_code == 401
    with_code = client.post("/login", data={
        "login": "req", "password": REQUESTER_PASSWORD,
        "totp_code": totp.totp_code(secret),
    })
    assert with_code.status_code == 303
    assert with_code.headers["location"] == "/portal"


def test_desktop_has_twofa_menu_and_reset_button(qapp, services, tmp_path,
                                                  monkeypatch):
    from PyQt5.QtCore import QCoreApplication, QEvent
    from PyQt5.QtWidgets import QAction, QPushButton, QMessageBox

    from ui import style
    from ui.design import tokens
    from ui.dialogs.access_dialog import AccessDialog
    from ui.main_window import MainWindow
    from utils.config import DEFAULTS, AppConfig

    class FakeSettings:
        def __init__(self, *_args, **_kwargs):
            self.values: dict = {}

        def value(self, key, default=None):
            return self.values.get(key, default)

        def setValue(self, key, value):  # noqa: N802 - имя из Qt
            self.values[key] = value

    monkeypatch.setattr("ui.main_window.QSettings", FakeSettings)
    config = AppConfig(path=tmp_path / "config.json",
                       data=copy.deepcopy(DEFAULTS))
    config.set("database", "path", str(services.database.path))
    config.set("ui", "theme", tokens.DEFAULT_THEME)
    window = MainWindow(services, config)
    try:
        texts = [act.text() for act in window.findChildren(QAction)]
        assert "Двухфакторная аутентификация…" in texts

        dialog = AccessDialog(services, window)
        try:
            labels = [btn.text() for btn in dialog.findChildren(QPushButton)]
            assert "Сбросить 2FA" in labels
        finally:
            dialog.close()
            dialog.deleteLater()
    finally:
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()
        style.apply_theme(qapp, tokens.DEFAULT_THEME)
