"""Квота папки вложений и расширенная проверка /health.

Предупреждение при 80%, запрет при 100%. `/health` показывает версию схемы,
свободное место, папку вложений, последнюю копию и антивирус.
"""
from __future__ import annotations

import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from db.connection import Database, ensure_database  # noqa: E402
from services.attachment_service import AttachmentService  # noqa: E402
from utils.errors import ValidationError  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402

SECRET = secrets.token_urlsafe(32)
PDF = b"%PDF-1.4\n" + b"0" * (1024 * 1024)


@pytest.fixture()
def database(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    yield db
    db.close()


def test_quota_blocks_full_folder(database, tmp_path):
    service = AttachmentService(database, quota_mb=1)
    source = tmp_path / "big.pdf"
    source.write_bytes(PDF + b"0" * (512 * 1024))
    with pytest.raises(ValidationError):
        service.add("computers", "INV-1", source)


def test_usage_reports_warning(database, tmp_path):
    service = AttachmentService(database, quota_mb=1)
    source = tmp_path / "act.pdf"
    source.write_bytes(PDF[: 900 * 1024])
    service.add("computers", "INV-2", source)
    usage = service.usage()
    assert usage["files"] == 1
    assert usage["percent"] >= 80
    assert usage["warning"] is True
    assert usage["full"] is False


def test_health_reports_state(tmp_path):
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET,
                             password_iterations=1000,
                             attachments_quota_mb=2048,
                             health_token="health-token-123"),
    )
    client = TestClient(app, base_url="https://testserver")
    # Без входа и ключа — только короткий ответ.
    public = client.get("/health")
    assert public.status_code == 200
    assert public.json()["ok"] is True
    assert "database" not in public.json()
    response = client.get("/health", headers={"X-CMDB-Token": "health-token-123"})
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["schema_version"] >= 18
    assert data["disk_free_mb"] >= 0
    assert data["attachments"]["exists"] is True
    assert data["attachments"]["quota_mb"] == 2048
    assert "last_backup" in data
    assert "available" in data["antivirus"]
    assert "exported_at" in data["audit_export"]
