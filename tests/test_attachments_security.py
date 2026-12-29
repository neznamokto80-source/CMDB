"""Безопасность вложений.

Содержимое проверяется по первым байтам: файл с расширением .jpg и
содержимым программы отклоняется. Размер проверяется на сервере. Скачивание
идёт только для своей записи, тип — из списка, отдача — как файл.
"""
from __future__ import annotations

import os
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services import attachment_service  # noqa: E402
from services.attachment_service import (  # noqa: E402
    AttachmentService,
    check_content,
    media_type,
    sniff_suffixes,
)
from services.auth_service import AuthService  # noqa: E402
from utils.errors import ValidationError  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = secrets.token_urlsafe(32)
PASSWORD = "Str-" + secrets.token_hex(8) + "!aA1"
FINANCE_PASSWORD = "Fin-" + secrets.token_hex(8) + "!aA1"
SYSTEM_PASSWORD = "Sys-" + secrets.token_hex(8) + "!aA1"
PDF = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
EXE = b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 40


def test_program_with_jpg_extension_is_rejected(tmp_path):
    """Расширение .jpg с содержимым программы не проходит."""
    path = tmp_path / "scan.jpg"
    path.write_bytes(EXE)
    with pytest.raises(ValidationError):
        check_content(path, ".jpg")


def test_real_pdf_passes(tmp_path):
    path = tmp_path / "act.pdf"
    path.write_bytes(PDF)
    check_content(path, ".pdf")
    assert sniff_suffixes(PDF) == (".pdf",)


def test_extension_must_match_content(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(PNG)
    with pytest.raises(ValidationError):
        check_content(path, ".pdf")


def test_text_file_with_binary_data_is_rejected(tmp_path):
    path = tmp_path / "note.txt"
    path.write_bytes(b"hello\x00world")
    with pytest.raises(ValidationError):
        check_content(path, ".txt")


def test_size_is_checked_on_server(tmp_path, monkeypatch):
    """Предел размера проверяется в сервисе, а не только в форме."""
    monkeypatch.setattr(attachment_service, "MAX_FILE_BYTES", 10)
    service = AttachmentService(_database(tmp_path))
    path = tmp_path / "big.pdf"
    path.write_bytes(PDF)
    with pytest.raises(ValidationError):
        service.add("computers", "INV-1", path)


def test_media_type_comes_from_list():
    assert media_type(".pdf") == "application/pdf"
    assert media_type(".exe") == "application/octet-stream"


def _database(tmp_path):
    from db.connection import Database, ensure_database

    path = tmp_path / "cmdb.db"
    ensure_database(path)
    return Database(path)


def _client(tmp_path) -> TestClient:
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url="https://testserver",
                      follow_redirects=False)


def _login(client: TestClient, login: str, password: str) -> None:
    assert client.post("/login", data={"login": login, "password": password}
                       ).status_code == 303


def _csrf(client: TestClient) -> str:
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )
    return str(rows[0][0]) if rows else ""


def test_download_of_foreign_record_is_404(tmp_path):
    """Чужая запись не скачивается: ответ 404, а не 403."""
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    auth.add("buh", FINANCE_PASSWORD, "editor", department="Бухгалтерия")
    auth.add("it", SYSTEM_PASSWORD, "editor", department="ИТ")
    from services import AppServices

    services = AppServices(database, user="setup")
    services.users.create({"login": "ivan", "fio": "Иванов Иван",
                           "department": "Бухгалтерия"})
    services.computers.create({"inventory_no": "INV-BUH-1",
                               "owner": "Иванов Иван"})
    source = tmp_path / "act.pdf"
    source.write_bytes(PDF)
    attachment_id = services.attachments.add(
        "computers", "INV-BUH-1", source, "акт", "setup"
    )

    _login(client, "it", SYSTEM_PASSWORD)
    assert client.get(f"/attachment/{attachment_id}").status_code == 404

    database.execute(
        "UPDATE attachments SET av_status = 'clean' WHERE attachment_id = ?",
        (attachment_id,),
    )
    _login(client, "buh", FINANCE_PASSWORD)
    response = client.get(f"/attachment/{attachment_id}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert "attachment" in response.headers["content-disposition"]


def test_web_upload_keeps_original_filename(tmp_path):
    """Вложение из веба хранит исходное имя файла, а не имя временного."""
    client = _client(tmp_path)
    database = client.app.state.database
    from services import AppServices

    services = AppServices(database, user="setup")
    services.computers.create({"inventory_no": "INV-UP-2"})
    assert client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    ).status_code == 303
    token = _csrf(client)
    assert client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": token,
    }).status_code == 303
    response = client.post(
        "/entity/computers/INV-UP-2/attach",
        data={"csrf_token": _csrf(client), "caption": "акт"},
        files={"file": ("акт приёма.pdf", PDF, "application/pdf")},
    )
    assert response.status_code == 303
    items = services.attachments.list("computers", "INV-UP-2")
    assert len(items) == 1
    assert items[0]["file_name"] == "акт приёма.pdf"


def test_upload_of_program_is_rejected_by_web(tmp_path):
    """Загрузка подменённого файла через форму не создаёт вложение."""
    client = _client(tmp_path)
    database = client.app.state.database
    from services import AppServices

    services = AppServices(database, user="setup")
    services.computers.create({"inventory_no": "INV-UP-1"})
    assert client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    ).status_code == 303
    token = _csrf(client)
    assert client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": token,
    }).status_code == 303
    response = client.post(
        "/entity/computers/INV-UP-1/attach",
        data={"csrf_token": _csrf(client), "caption": "скан"},
        files={"file": ("scan.jpg", EXE, "image/jpeg")},
    )
    assert response.status_code == 303
    assert services.attachments.list("computers", "INV-UP-1") == []
