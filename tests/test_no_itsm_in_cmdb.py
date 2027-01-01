"""После выноса ITSM (3.27.0): маршрутов и меню ITSM в CMDB нет.

Проверяются:
  * /tickets, /itsm/*, /portal*, /api/portal* отвечают 404;
  * в меню нет пунктов ITSM и портала;
  * роль requester нельзя создать, старый вход закрыт с понятным текстом;
  * новая база не содержит ITSM-таблиц, существующая — сохраняет их архив.
"""
from __future__ import annotations

import os
import secrets
import sqlite3

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from db.connection import Database, ensure_database  # noqa: E402
from db.migrations import SCHEMA_VERSION  # noqa: E402
from services.auth_service import AuthService  # noqa: E402
from utils.errors import ValidationError  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = secrets.token_urlsafe(32)
PASSWORD = "NoItsm-" + secrets.token_hex(8) + "!aA1"


def _login_admin(client: TestClient) -> None:
    response = client.post("/login", data={
        "login": "admin", "password": os.environ["CMDB_ADMIN_PASSWORD"],
    })
    assert response.status_code == 303
    if "/password" in response.headers.get("location", ""):
        token = str(client.app.state.database.query(
            "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
            " ORDER BY created_at DESC LIMIT 1"
        )[0][0])
        client.post("/password", data={
            "new_password": PASSWORD, "repeat_password": PASSWORD,
            "csrf_token": token,
        })
        response = client.post("/login", data={
            "login": "admin", "password": PASSWORD,
        })
        assert response.status_code == 303


def test_itsm_routes_and_menu_are_gone(tmp_path):
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    client = TestClient(app, base_url="https://testserver",
                        follow_redirects=False)
    _login_admin(client)
    for url in (
        "/tickets", "/tickets/HD-00001", "/itsm/groups", "/itsm/user-stats",
        "/portal", "/portal/new", "/portal/tickets",
        "/api/tickets", "/api/portal/catalog", "/api/portal/tickets",
    ):
        assert client.get(url).status_code == 404, url
    page = client.get("/overview").text
    for text in ("Заявки и изменения", "Рабочие группы и SLA",
                 "Портал заявителя", "/tickets", "/portal", "/itsm/"):
        assert text not in page, text


def test_requester_role_is_removed(tmp_path):
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    auth = AuthService(app.state.database, iterations=1000)
    with pytest.raises(ValidationError):
        auth.add("newreq", PASSWORD, "requester")
    # Старая запись с ролью requester остаётся в базе, но вход закрыт.
    auth.add("legacy", PASSWORD, "viewer")
    app.state.database.execute(
        "UPDATE app_users SET role = 'requester' WHERE login = 'legacy'"
    )
    client = TestClient(app, base_url="https://testserver",
                        follow_redirects=False)
    response = client.post("/login", data={
        "login": "legacy", "password": PASSWORD,
    })
    assert response.status_code == 403
    assert "ITSM" in response.text
    assert "заявител" in response.text.lower()


def test_new_database_has_no_itsm_tables(tmp_path):
    path = tmp_path / "new.db"
    ensure_database(path)
    conn = sqlite3.connect(path)
    try:
        tables = {
            str(row[0]) for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    finally:
        conn.close()
    for name in ("assignment_groups", "sla_rules", "tickets_data",
                 "ticket_devices_data", "ticket_activities",
                 "service_catalog_items"):
        assert name not in tables, name
    database = Database(path)
    try:
        assert database.schema_version() == SCHEMA_VERSION
    finally:
        database.close()


def test_existing_database_keeps_itsm_archive(tmp_path):
    path = tmp_path / "old.db"
    ensure_database(path)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tickets_data ("
            " row_id INTEGER PRIMARY KEY, ticket_id INTEGER,"
            " ticket_number TEXT, status TEXT, requester_user_id INTEGER,"
            " valid_from TEXT, valid_to TEXT)"
        )
        conn.execute(
            "INSERT INTO tickets_data VALUES (1, 1, 'HD-00001', 'new', 1,"
            " '2026-01-01T00:00:00Z', NULL)"
        )
        conn.execute("DELETE FROM schema_version")
        conn.execute("INSERT INTO schema_version(version) VALUES (39)")
        conn.commit()
    finally:
        conn.close()
    ensure_database(path)
    conn = sqlite3.connect(path)
    try:
        count = conn.execute("SELECT COUNT(*) FROM tickets_data").fetchone()[0]
        assert count == 1
        version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        assert int(version) == SCHEMA_VERSION
    finally:
        conn.close()
