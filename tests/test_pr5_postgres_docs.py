"""Тесты PR #5: документация PostgreSQL и предупреждение о внешней СУБД."""
from __future__ import annotations

from pathlib import Path

from utils.db_warning import (
    WARNING_TEXT,
    reset_warnings,
    take_warning,
    warning_for_engine,
)

ROOT = Path(__file__).resolve().parent.parent


def test_databases_doc_has_required_sections():
    """В docs/DATABASES.md есть все разделы о PostgreSQL и миграциях."""
    text = (ROOT / "docs" / "DATABASES.md").read_text(encoding="utf-8")
    for title in (
        "PostgreSQL",
        "Миграции",
        "Перенос с SQLite на PostgreSQL",
        "Ограничения",
        "Частые ошибки",
    ):
        assert title in text, f"нет раздела: {title}"
    for word in (
        "psycopg2-binary",
        "password_ref",
        "CMDB_DB_PASSWORD",
        "sslmode",
        "pg_dump",
        "psql",
        "attachments/",
        "v25",
    ):
        assert word in text, f"нет упоминания: {word}"


def test_warning_for_postgresql_returns_text():
    """Для PostgreSQL и других внешних движков есть текст, для SQLite — нет."""
    for engine in ("postgresql", "postgres", "mssql", "oracle"):
        assert warning_for_engine(engine) == WARNING_TEXT
    assert warning_for_engine("sqlite") == ""
    assert warning_for_engine(None) == ""
    assert warning_for_engine(12345) == ""


def test_warning_shown_once_per_session():
    """Предупреждение показывается один раз за сеанс."""
    reset_warnings()
    assert take_warning("postgresql", "test-session") == WARNING_TEXT
    assert take_warning("postgresql", "test-session") == ""
    # Другой сеанс снова получает предупреждение.
    assert take_warning("postgresql", "other-session") == WARNING_TEXT
    reset_warnings()


def test_warning_does_not_fail_on_any_value():
    """Функция не падает на неожиданных значениях."""
    reset_warnings()
    assert take_warning(object(), "test") == ""
    assert isinstance(warning_for_engine(["postgresql"]), str)
    reset_warnings()
