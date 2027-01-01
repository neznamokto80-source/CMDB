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


def _identity_columns(conn, table: str) -> set[str]:
    """Колонки INTEGER PRIMARY KEY AUTOINCREMENT таблицы."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,),
    ).fetchone()
    sql = str(row[0]) if row and row[0] else ""
    if "AUTOINCREMENT" not in sql.upper():
        return set()
    return {
        str(info[1]) for info in conn.execute(f"PRAGMA table_info({table})")
        if info[5] and "INT" in str(info[2]).upper()
    }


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
        # Начальные записи справочников: те же, что создают миграции
        # SQLite (SLA, типы связей КЕ, шаблоны портала).
        for table in (
            "statuses", "entity_types", "sla_rules",
            "ci_relation_types", "service_catalog_items",
        ):
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            if not rows:
                continue
            columns = list(rows[0].keys())
            # Колонки с автоинкрементом не пишем явно: во внешних СУБД
            # (IDENTITY / GENERATED AS IDENTITY) счётчик остался бы на 1,
            # и первая же новая запись получила бы занятый ключ.
            identity = _identity_columns(conn, table)
            columns = [col for col in columns if col not in identity]
            # Каждая строка — отдельный INSERT: при частичном дубле
            # пропускается только она (Oracle и MSSQL не умеют ON CONFLICT).
            for row in rows:
                values = ", ".join(
                    _literal(row[col]) for col in columns
                )
                parts.append(
                    f"INSERT OR IGNORE INTO {table}"
                    f"({', '.join(columns)}) VALUES ({values});"
                )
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
