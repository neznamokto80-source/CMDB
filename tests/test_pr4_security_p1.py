"""Сверка документа безопасности с кодом: чек-лист P1 (журнал, вложения, Linux).

Проверяет, что docs/SECURITY.md содержит разделы 11, 12, 15, 16c, итоговый
чек-лист P1 по трём темам и значения, совпадающие с кодом.
"""
from __future__ import annotations

from pathlib import Path

from services import antivirus
from services.attachment_service import MAX_FILE_BYTES
from services.audit_export import EXPORT_HOURS
from utils.config import DEFAULTS

SECURITY = Path(__file__).resolve().parents[1] / "docs" / "SECURITY.md"


def _text() -> str:
    return SECURITY.read_text(encoding="utf-8")


def test_checklist_sections_exist():
    text = _text()
    for heading in (
        "## 11. Антивирусная проверка вложений",
        "## 12. Квота папки вложений",
        "## 15. Выгрузка журнала",
        "## 16c. Проверка функций 3.5–3.7 (аудит ИБ 3.8)",
        "### Итоговый чек-лист P1",
    ):
        assert heading in text


def test_checklist_has_three_topics_and_statuses():
    text = _text()
    checklist = text.split("### Итоговый чек-лист P1", 1)[1]
    for topic in (
        "#### Формат выгрузки журнала",
        "#### Хранение вложений",
        "#### Антивирус на Linux",
    ):
        assert topic in checklist
    assert "закрыто" in checklist
    assert "принято с ограничением" in checklist
    assert "ClamAV" in checklist


def test_document_matches_code_constants():
    text = _text()
    assert antivirus.STATUS_PENDING in text
    assert antivirus.STATUS_CLEAN in text
    assert antivirus.STATUS_INFECTED in text
    assert f"{EXPORT_HOURS} ч" in text
    assert DEFAULTS["security"]["attachments_quota_mb"] == 2048
    assert "2048" in text
    assert f"{MAX_FILE_BYTES // (1024 * 1024)} МБ" in text
    assert "AuditExportService.verify(path, start_hash" in text
    assert "AttachmentService.rescan()" in text
    assert "security.attachments_quota_mb" in text
