"""Тесты PR #3: проверка веб-версии с телефона.

Ссылка собирается из web.public_url, иначе из адреса, порта и HTTPS.
QR-код рисуется без интернета библиотекой segno. Окно и веб-страница
показывают ссылку и QR, документация содержит раздел «Проверка с телефона».
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

import pytest

from utils.qr import qr_data_uri, qr_png, web_url

ROOT = Path(__file__).resolve().parent.parent


def test_url_uses_public_url():
    """web.public_url важнее адреса, порта и HTTPS."""
    section = {
        "public_url": "https://cmdb.company.local:8000/",
        "host": "127.0.0.1",
        "port": 9000,
        "https": False,
    }
    assert web_url(section) == "https://cmdb.company.local:8000"


def test_url_default_is_https_local_ip():
    """Без public_url — адрес компьютера в сети и HTTPS из сертификата."""
    section = {
        "host": "0.0.0.0",
        "port": 8443,
        "ssl_certfile": "data/certs/cert.pem",
        "ssl_keyfile": "data/certs/key.pem",
    }
    assert web_url(section, ip="192.168.0.10") == "https://192.168.0.10:8443"


def test_url_http_when_https_off():
    """HTTPS выключен — ссылка по http://, порт по умолчанию 8000."""
    assert web_url({}, ip="192.168.0.10") == "http://192.168.0.10:8000"
    assert web_url({"host": "127.0.0.1", "port": 8010}, ip="192.168.0.10") == (
        "http://192.168.0.10:8010"
    )


def test_url_uses_explicit_host_and_https_flag():
    """Явный адрес и признак web.https учитываются."""
    section = {"host": "192.168.1.5", "port": 8443, "https": True}
    assert web_url(section, ip="10.0.0.1") == "https://192.168.1.5:8443"


def test_qr_module_returns_image():
    """QR-модуль возвращает непустое изображение."""
    pytest.importorskip("segno", reason="QR-код требует библиотеки segno")
    png = qr_png("https://192.168.0.10:8000")
    assert png.startswith(b"\x89PNG")
    assert len(png) > 100
    uri = qr_data_uri("https://192.168.0.10:8000")
    assert uri.startswith("data:image/png;base64,")


def test_qr_pixmap_is_not_empty():
    """Проверка через QPixmap для окна «Веб-сервер»."""
    pytest.importorskip("segno", reason="QR-код требует библиотеки segno")
    pytest.importorskip("PyQt5")
    from PyQt5.QtWidgets import QApplication

    from utils.qr import qr_pixmap

    app = QApplication.instance() or QApplication([])
    pixmap = qr_pixmap("https://192.168.0.10:8000", size=160)
    assert not pixmap.isNull()
    assert pixmap.width() > 0 and pixmap.height() > 0
    assert app is not None


def test_web_server_page_shows_link_and_qr(tmp_path):
    """Страница «Веб-сервер» показывает ссылку и QR администратору."""
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    pytest.importorskip("segno", reason="QR-код требует библиотеки segno")
    from fastapi.testclient import TestClient

    from web.main import create_app

    app = create_app(str(tmp_path / "cmdb.db"))
    app.state.config.set("web", "public_url", "https://cmdb.company.local:8000")
    client = TestClient(app, base_url="https://testserver",
                        follow_redirects=False)
    assert client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    ).status_code == 303
    rows = app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )
    password = "Adm-" + secrets.token_hex(8) + "!aA1"
    assert client.post("/password", data={
        "new_password": password, "repeat_password": password,
        "csrf_token": str(rows[0][0]),
    }).status_code == 303
    page = client.get("/server")
    assert page.status_code == 200
    text = page.text
    assert "https://cmdb.company.local:8000" in text
    assert "data:image/png;base64," in text
    assert "Откройте с телефона" in text


def test_docs_have_phone_section():
    """В docs/WEB.md есть раздел «Проверка с телефона»."""
    text = (ROOT / "docs" / "WEB.md").read_text(encoding="utf-8")
    assert "Проверка с телефона" in text
    assert "web.public_url" in text
    assert "QR" in text
