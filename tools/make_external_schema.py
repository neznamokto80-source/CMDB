"""
Снимок полной схемы CMDB для внешних СУБД (PostgreSQL, MSSQL, Oracle).

Собирает итоговую схему SQLite (после всех миграций) в один SQL-файл
`db/schema_full.sql`: таблицы, начальные записи справочников, индексы и
представления. При первом подключении к внешней СУБД файл переводится
диалектом (db/dialect.py) и выполняется.

Запуск: python tools/make_external_schema.py
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.connection import ensure_database  # noqa: E402
from db.migrations import SCHEMA_VERSION  # noqa: E402


def _literal(value) -> str:
    """Значение для SQL-литерала (строки экранируются)."""
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).replace("'", "''")
    return f"'{text}'"


def build(path: Path) -> Path:
    """Создаёт db/schema_full.sql из свежей базы SQLite."""
    work = Path(tempfile.mkdtemp(prefix="cmdb_schema_"))
    fresh = work / "schema.db"
    ensure_database(fresh)
    conn = sqlite3.connect(fresh)
    conn.row_factory = sqlite3.Row
    try:
        objects = conn.execute(
            "SELECT type, name, sql FROM sqlite_master"
            " WHERE sql IS NOT NULL AND type IN ('table', 'index', 'view')"
            " ORDER BY CASE type WHEN 'table' THEN 0"
            " WHEN 'index' THEN 1 ELSE 2 END, rowid"
        ).fetchall()
        parts: list[str] = [
            "-- Полная схема CMDB для внешних СУБД.",
            f"-- Сгенерировано tools/make_external_schema.py (схема v{SCHEMA_VERSION}).",
            "-- Не правьте вручную: пересоберите скриптом.",
            "",
        ]
        tables = [row for row in objects if row["type"] == "table"]
        indexes = [row for row in objects if row["type"] == "index"]
        views = [row for row in objects if row["type"] == "view"]
        for row in tables:
            if str(row["name"]).startswith("sqlite_"):
                continue
            parts.append(str(row["sql"]).rstrip(";") + ";")
            parts.append("")
        for table in ("statuses", "entity_types"):
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            if not rows:
                continue
            columns = list(rows[0].keys())
            parts.append(
                f"INSERT OR IGNORE INTO {table}"
                f"({', '.join(columns)}) VALUES"
            )
            values = []
            for row in rows:
                values.append(
                    "    (" + ", ".join(_literal(row[col]) for col in columns) + ")"
                )
            parts.append(",\n".join(values) + ";")
            parts.append("")
        for row in indexes:
            if str(row["name"]).startswith("sqlite_"):
                continue
            parts.append(str(row["sql"]).rstrip(";") + ";")
            parts.append("")
        for row in views:
            parts.append(str(row["sql"]).rstrip(";") + ";")
            parts.append("")
        path.write_text("\n".join(parts), encoding="utf-8")
        return path
    finally:
        conn.close()
        try:
            fresh.unlink()
            work.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    target = build(ROOT / "db" / "schema_full.sql")
    print(f"Готово: {target} ({target.stat().st_size} байт)")
