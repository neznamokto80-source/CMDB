"""Антивирусная проверка вложений.

Проверка идёт Microsoft Defender (`MpCmdRun.exe`), без новых программ.
Заражённый файл не сохраняется. Если проверить нечем, статус «не проверен»,
а загрузка не блокируется.
"""
from __future__ import annotations

import pytest

from db.connection import Database, ensure_database
from services import antivirus
from services.attachment_service import AttachmentService
from utils.errors import ValidationError

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"


@pytest.fixture()
def database(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    yield db
    db.close()


def test_statuses_and_labels():
    assert antivirus.STATUS_PENDING == "pending"
    assert antivirus.STATUS_CLEAN == "clean"
    assert antivirus.STATUS_INFECTED == "infected"
    for status in (antivirus.STATUS_PENDING, antivirus.STATUS_CLEAN,
                   antivirus.STATUS_INFECTED):
        assert antivirus.STATUS_LABELS[status]


def test_scanner_lookup_does_not_fail():
    """Поиск антивируса не падает ни на Windows, ни без него."""
    scanner = antivirus.find_scanner()
    assert scanner is None or scanner.name.lower() == "mpcmdrun.exe"
    assert isinstance(antivirus.available(), bool)


def test_scan_of_file_returns_known_status(tmp_path):
    path = tmp_path / "note.pdf"
    path.write_bytes(PDF)
    result = antivirus.scan(path)
    assert result.status in (antivirus.STATUS_CLEAN, antivirus.STATUS_PENDING)
    assert isinstance(result.infected, bool)


class _Result:
    def __init__(self, code, text):
        self.returncode = code
        self.stdout = text
        self.stderr = ""


def test_error_is_not_infected(tmp_path, monkeypatch):
    """Ошибка проверки не должна удалять чистый файл."""
    path = tmp_path / "act.pdf"
    path.write_bytes(PDF)
    monkeypatch.setattr(antivirus, "find_scanner", lambda: tmp_path / "x.exe")
    monkeypatch.setattr(
        antivirus.subprocess, "run",
        lambda *args, **kwargs: _Result(
            2, "Scan starting...\nCmdTool: Failed with hr = 0x80508023"
        ),
    )
    result = antivirus.scan(path)
    assert result.status == antivirus.STATUS_PENDING


def test_threat_is_infected(tmp_path, monkeypatch):
    path = tmp_path / "act.pdf"
    path.write_bytes(PDF)
    monkeypatch.setattr(antivirus, "find_scanner", lambda: tmp_path / "x.exe")
    monkeypatch.setattr(
        antivirus.subprocess, "run",
        lambda *args, **kwargs: _Result(
            2, "Scan starting...\nThreat information:\nName: EICAR"
        ),
    )
    result = antivirus.scan(path)
    assert result.status == antivirus.STATUS_INFECTED
    assert result.infected is True


def test_no_threats_is_clean(tmp_path, monkeypatch):
    path = tmp_path / "act.pdf"
    path.write_bytes(PDF)
    monkeypatch.setattr(antivirus, "find_scanner", lambda: tmp_path / "x.exe")
    monkeypatch.setattr(
        antivirus.subprocess, "run",
        lambda *args, **kwargs: _Result(
            0, "Scanning file found no threats."
        ),
    )
    assert antivirus.scan(path).status == antivirus.STATUS_CLEAN


def test_infected_file_is_not_saved(database, tmp_path, monkeypatch):
    """Заражённый файл удаляется и в базу не попадает."""
    monkeypatch.setattr(
        antivirus, "scan",
        lambda path: antivirus.ScanResult(antivirus.STATUS_INFECTED, "тест"),
    )
    service = AttachmentService(database)
    source = tmp_path / "act.pdf"
    source.write_bytes(PDF)
    with pytest.raises(ValidationError):
        service.add("computers", "INV-1", source)
    assert service.list("computers", "INV-1") == []
    assert list(service.folder.iterdir()) == []


def test_clean_file_gets_status(database, tmp_path, monkeypatch):
    monkeypatch.setattr(
        antivirus, "scan",
        lambda path: antivirus.ScanResult(antivirus.STATUS_CLEAN, "чисто"),
    )
    service = AttachmentService(database)
    source = tmp_path / "act.pdf"
    source.write_bytes(PDF)
    service.add("computers", "INV-2", source)
    items = service.list("computers", "INV-2")
    assert items[0]["av_status"] == antivirus.STATUS_CLEAN
    assert items[0]["av_checked_at"]


def test_rescan_updates_pending(database, tmp_path, monkeypatch):
    monkeypatch.setattr(
        antivirus, "scan",
        lambda path: antivirus.ScanResult(antivirus.STATUS_PENDING, "нет"),
    )
    service = AttachmentService(database)
    source = tmp_path / "act.pdf"
    source.write_bytes(PDF)
    service.add("computers", "INV-3", source)
    monkeypatch.setattr(
        antivirus, "scan",
        lambda path: antivirus.ScanResult(antivirus.STATUS_CLEAN, "чисто"),
    )
    result = service.rescan()
    assert result["checked"] == 1
    assert service.list("computers", "INV-3")[0]["av_status"] == \
        antivirus.STATUS_CLEAN
