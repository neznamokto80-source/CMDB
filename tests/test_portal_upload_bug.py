from __future__ import annotations

import io
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from services import AppServices
from services.auth_service import AuthService
from web.main import create_app
from web.security import WebSettings


SECRET = secrets.token_urlsafe(32)
PASSWORD = "Req-" + secrets.token_hex(8) + "!aA1"


def _client(tmp_path):
    app = create_app(str(tmp_path / "cmdb.db"), settings=WebSettings(secret=SECRET, password_iterations=1000))
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def _csrf(client, db):
    rows = db.query("SELECT csrf_token FROM web_sessions WHERE revoked = 0 ORDER BY created_at DESC LIMIT 1")
    return str(rows[0][0]) if rows else ""


def test_portal_attachment_upload_works(tmp_path):
    client = _client(tmp_path)
    db = client.app.state.database
    auth = AuthService(db, iterations=1000)
    auth.add("requester", PASSWORD, "requester")
    AppServices(db, user="setup").users.create({"login": "requester", "fio": "Requester User"})

    assert client.post("/login", data={"login": "requester", "password": PASSWORD}).status_code == 303
    token = _csrf(client, db)
    response = client.post(
        "/portal/tickets",
        data={"csrf_token": token, "item_id": "1", "title": "My ticket", "description": "desc"},
    )
    assert response.status_code == 303
    number = response.headers["location"].split("/")[-1]

    upload = client.post(
        f"/portal/tickets/{number}/attach",
        data={"csrf_token": token},
        files={"file": ("note.txt", io.BytesIO(b"hello"), "text/plain")},
    )
    assert upload.status_code == 303

    page = client.get(f"/portal/tickets/{number}")
    assert page.status_code == 200
    assert "note.txt" in page.text
