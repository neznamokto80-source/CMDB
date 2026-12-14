"""Выгрузка журнала: JSON Lines и цепочка хешей.

Каждая строка содержит хеш прошлой строки. Правка, вставка или пропуск
строки видны при проверке. Выгрузка идёт раз в сутки.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from db.connection import Database, ensure_database
from services.audit_export import AuditExportService


@pytest.fixture()
def database(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    yield db
    db.close()


def _add_rows(database, count: int) -> None:
    for index in range(count):
        database.execute(
            "INSERT INTO audit_log(table_name, business_key, action,"
            " changed_at, changed_by, details) VALUES (?,?,?,?,?,?)",
            ("devices_data", f"INV-{index}", "update",
             "2026-12-14T10:00:00.000000Z", "tester", "модель"),
        )


def _service(database, tmp_path) -> AuditExportService:
    return AuditExportService(database, folder=tmp_path / "exports")


def test_export_writes_json_lines(database, tmp_path):
    _add_rows(database, 3)
    service = _service(database, tmp_path)
    result = service.export()
    assert result["exported"] == 3
    path = Path(result["file"])
    lines = [json.loads(item) for item in path.read_text(
        encoding="utf-8").splitlines()]
    assert len(lines) == 3
    assert lines[0]["prev_hash"] == ""
    assert lines[1]["prev_hash"] == lines[0]["hash"]
    assert service.verify(path) is True


def test_second_export_continues_chain(database, tmp_path):
    _add_rows(database, 2)
    service = _service(database, tmp_path)
    first = service.export()
    _add_rows(database, 2)
    second = service.export()
    assert second["exported"] == 2
    lines = [json.loads(item) for item in Path(second["file"]).read_text(
        encoding="utf-8").splitlines()]
    assert lines[0]["prev_hash"] == first["last_hash"]
    assert service.verify(Path(second["file"]),
                          start_hash=first["last_hash"]) is True


def test_tampered_file_is_detected(database, tmp_path):
    _add_rows(database, 2)
    service = _service(database, tmp_path)
    result = service.export()
    path = Path(result["file"])
    lines = path.read_text(encoding="utf-8").splitlines()
    item = json.loads(lines[0])
    item["record"]["changed_by"] = "подмена"
    lines[0] = json.dumps(item, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert service.verify(path) is False


def test_daily_export_is_not_repeated(database, tmp_path):
    _add_rows(database, 1)
    service = _service(database, tmp_path)
    assert service.maybe_daily()["exported"] == 1
    assert service.maybe_daily().get("skipped") is True
    assert service.is_due() is False


def test_empty_journal_writes_nothing(database, tmp_path):
    service = _service(database, tmp_path)
    result = service.export()
    assert result["exported"] == 0
    assert not list((tmp_path / "exports").glob("*.jsonl"))
