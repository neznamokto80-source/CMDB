"""
Осмотр схемы БД: таблицы, колонки, представления.

Работает и с sqlite3, и с внешними СУБД (обёртка ExternalConnection):
для SQLite используются sqlite_master и PRAGMA table_info, для остальных —
information_schema / user_tables / user_tab_columns.
"""
from __future__ import annotations

from typing import Iterable


def _external(conn) -> bool:
    return bool(getattr(conn, "is_external", False))


def table_columns(conn, table: str) -> set[str]:
    """Имена колонок таблицы (пустое множество, если таблицы нет)."""
    if not _external(conn):
        try:
            rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        except Exception:  # noqa: BLE001 - нет таблицы или старая SQLite
            return set()
        return {str(row[1]) for row in rows}
    return conn.table_columns(table)


def table_exists(conn, table: str) -> bool:
    """Есть ли таблица в базе."""
    if not _external(conn):
        try:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
        except Exception:  # noqa: BLE001
            return False
        return row is not None
    return conn.table_exists(table)


def view_exists(conn, view: str) -> bool:
    """Есть ли представление в базе."""
    if not _external(conn):
        try:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='view' AND name=?",
                (view,),
            ).fetchone()
        except Exception:  # noqa: BLE001
            return False
        return row is not None
    return conn.view_exists(view)


def list_tables(conn) -> list[str]:
    """Имена таблиц базы."""
    if not _external(conn):
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        return [str(row[0]) for row in rows]
    return conn.list_tables()


def list_views(conn) -> list[str]:
    """Имена представлений базы."""
    if not _external(conn):
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='view'"
        ).fetchall()
        return [str(row[0]) for row in rows]
    return conn.list_views()


def schema_objects(conn) -> set[str]:
    """Имена всех таблиц, представлений и индексов (для проверки схемы)."""
    if not _external(conn):
        rows = conn.execute("SELECT name FROM sqlite_master").fetchall()
        return {str(row[0]) for row in rows}
    return conn.schema_objects()


def table_sql(conn, table: str) -> str:
    """SQL-определение таблицы (нужно старым миграциям SQLite)."""
    if _external(conn):
        return ""
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
    except Exception:  # noqa: BLE001
        return ""
    return str(row[0] or "") if row else ""


def existing_names(values: Iterable[str]) -> set[str]:
    """Множество непустых имён (мелкая помощь тестам и отчётам)."""
    return {str(value) for value in values if value}


__all__ = [
    "existing_names",
    "list_tables",
    "list_views",
    "schema_objects",
    "table_columns",
    "table_exists",
    "table_sql",
    "view_exists",
]
