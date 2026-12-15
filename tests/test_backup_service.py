"""Копии базы с вложениями: архив, опись, сумма, шифрование, хранение.

Копия файла базы без папки вложений неполная. Архив содержит базу,
вложения и опись; рядом лежит SHA-256. Старые копии удаляются: 30
ежедневных и 5 перед обновлением.
"""
from __future__ import annotations

import json
import zipfile

import pytest

from db.connection import Database, ensure_database
from services.backup_service import BackupService, sha256_of
from utils import dpapi


@pytest.fixture()
def database(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    yield db
    db.close()


def _service(database, **kwargs) -> BackupService:
    return BackupService(database, folder=database.path.parent / "archives",
                         **kwargs)


def test_archive_has_database_attachments_and_manifest(database):
    folder = database.path.parent / "attachments"
    folder.mkdir(exist_ok=True)
    (folder / "act.pdf").write_bytes(b"%PDF-1.4\n")
    service = _service(database, encrypt=False)
    result = service.create("daily")
    assert result["files"] == 1
    archive = database.path.parent / "archives" / "cmdb_1.zip"
    assert archive.exists() is False  # имя с датой
    path = next((database.path.parent / "archives").glob("*.zip"))
    with zipfile.ZipFile(path) as box:
        names = set(box.namelist())
        assert "cmdb.db" in names
        assert "manifest.json" in names
        assert "attachments/act.pdf" in names
        manifest = json.loads(box.read("manifest.json"))
        assert manifest["kind"] == "daily"
        assert manifest["attachments"]["files"] == 1


def test_checksum_file_is_written(database):
    service = _service(database, encrypt=False)
    result = service.create("daily")
    checksum_file = next(
        (database.path.parent / "archives").glob("*.sha256")
    )
    text = checksum_file.read_text(encoding="utf-8")
    assert result["sha256"] in text
    assert sha256_of(next((database.path.parent / "archives").glob("*.zip"))) \
        == result["sha256"]


def test_encryption_roundtrip(database):
    """Архив шифруется ключом Windows и расшифровывается обратно."""
    if not dpapi.available():
        pytest.skip("DPAPI доступен только в Windows")
    service = _service(database, encrypt=True, encryption="dpapi")
    result = service.create("daily")
    assert result["encrypted"] is True
    path = next((database.path.parent / "archives").glob("*.zip.enc"))
    data = dpapi.unprotect(path.read_bytes())
    assert data.startswith(b"PK")


def test_rotation_keeps_limits(database):
    service = _service(database, encrypt=False, keep_daily=2, keep_update=1)
    for _ in range(4):
        service.create("daily")
    for _ in range(3):
        service.create("update")
    assert len(service.archives("daily")) == 2
    assert len(service.archives("update")) == 1


def test_last_and_due(database):
    service = _service(database, encrypt=False)
    assert service.last() is None
    assert service.is_due() is True
    service.create("daily")
    last = service.last()
    assert last is not None and last["size"] > 0
    assert service.is_due() is False
