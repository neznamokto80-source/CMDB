"""Тесты исправлений живой проверки Oracle (ветка 3.26.2).

Сервер Oracle не нужен: проверяются перевод диалекта, обёртка соединения,
сгенерированная схема и запросы сервисов на двойниках.
"""
from __future__ import annotations

from pathlib import Path

from db.connection import ensure_database, schema_full_sql
from db.dialect import get_dialect
from db.external import ExternalConnection
from db.schema_docs import ensure_schema_docs
from services.itsm_service import ITSMService
from services import AppServices

ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------- #
#  DDL и запросы Oracle
# --------------------------------------------------------------------------- #
def test_oracle_ddl_default_before_not_null():
    """Oracle требует DEFAULT ... NOT NULL, а не NOT NULL DEFAULT ..."""
    ddl = (
        "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " status TEXT NOT NULL DEFAULT 'active',"
        " comment TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    sql = get_dialect("oracle").translate_table(ddl)
    assert "NOT NULL DEFAULT" not in sql.upper(), sql
    assert "DEFAULT 'active' NOT NULL" in sql, sql
    assert "SYS_EXTRACT_UTC" in sql.upper(), sql
    # пустой DEFAULT '' становится NULL и снимает NOT NULL
    assert "DEFAULT NULL" in sql, sql


def test_oracle_reserved_columns_quoted_in_ddl_and_runtime():
    """comment и size — зарезервированные слова Oracle: берём в кавычки."""
    dialect = get_dialect("oracle")
    ddl = dialect.translate_table(
        "CREATE TABLE t (id INTEGER PRIMARY KEY, comment TEXT, size INTEGER)"
    )
    assert '"comment"' in ddl and '"size"' in ddl, ddl
    sql = dialect.translate_runtime(
        "SELECT comment, size FROM t WHERE comment = ?"
    ).sql
    assert '"comment"' in sql and '"size"' in sql, sql
    # строковые литералы не меняются
    literal = dialect.translate_runtime("SELECT 'comment' FROM t").sql
    assert "'comment'" in literal and '"comment"' not in literal


def test_oracle_derived_table_alias_without_as():
    """Oracle не разрешает AS перед псевдонимом таблицы/подзапроса."""
    sql = get_dialect("oracle").translate_runtime(
        "SELECT * FROM (SELECT code FROM w) AS w_all"
        " WHERE w_all.code LIKE ?"
    ).sql
    assert ") w_all" in sql and ") AS w_all" not in sql, sql


def test_oracle_cast_keeps_as():
    """Замена AS после «)» не ломает CAST(... AS VARCHAR2)."""
    sql = get_dialect("oracle").translate_runtime(
        "SELECT CAST(name AS TEXT) FROM t"
    ).sql
    assert "AS VARCHAR2(4000)" in sql, sql


# --------------------------------------------------------------------------- #
#  Обёртка соединения Oracle на двойнике драйвера
# --------------------------------------------------------------------------- #
class _FakeCursor:
    def __init__(self, raw):
        self.raw = raw
        self.description = None
        self.rowcount = -1
        self._rows: list[tuple] = []

    def execute(self, sql, params=None):
        self.raw.executed.append((sql, params))
        upper = sql.upper()
        if "USER_TAB_IDENTITY_COLS" in upper:
            self.description = [("COLUMN_NAME",)]
            self._rows = [("ID",)]
            self.rowcount = 1
        elif upper.startswith("SELECT") and "USER_TABLES" in upper:
            self.description = [("TABLE_NAME",)]
            self._rows = [("WORKPLACES_DATA",)]
            self.rowcount = 1
        elif upper.startswith("SELECT"):
            self.description = [("CODE",), ("NAME",)]
            self._rows = [("active", "Активен")]
            self.rowcount = 1
        else:
            self.description = None
            self._rows = []
            self.rowcount = 1

    def var(self, typ):
        return _FakeVar(77)

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def close(self):
        pass


class _FakeVar:
    """out-bind python-oracledb: только getvalue(), без get_value()."""

    def __init__(self, value):
        self._value = value

    def getvalue(self):
        return self._value


class _FakeRaw:
    def __init__(self):
        self.autocommit = True
        self.executed: list = []
        self.cursor_obj = None

    def cursor(self):
        self.cursor_obj = _FakeCursor(self)
        return self.cursor_obj

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def test_oracle_rows_have_lowercase_keys():
    """dict(row) должен давать ключи в нижнем регистре, как у SQLite."""
    raw = _FakeRaw()
    conn = ExternalConnection("oracle", raw, get_dialect("oracle"))
    row = conn.execute("SELECT code, name FROM t").fetchone()
    assert dict(row) == {"code": "active", "name": "Активен"}
    assert row["CODE"] == "active"


def test_oracle_lastrowid_uses_getvalue():
    """INSERT в Oracle возвращает id через getvalue() out-переменной."""
    import pytest

    pytest.importorskip("oracledb")
    raw = _FakeRaw()
    conn = ExternalConnection("oracle", raw, get_dialect("oracle"))
    cursor = conn.execute("INSERT INTO t(name) VALUES (?)", ("x",))
    assert cursor.lastrowid == 77
    insert_sql, insert_params = raw.executed[-1]
    assert 'RETURNING "ID" INTO :2' in insert_sql, insert_sql
    assert len(insert_params) == 2


def test_oracle_multi_row_insert_skips_returning():
    """Многострочный INSERT ... VALUES (...), (...) не получает RETURNING."""
    assert ExternalConnection._is_multi_row_insert(
        "INSERT INTO statuses(code) VALUES (?), (?)"
    ) is True
    assert ExternalConnection._is_multi_row_insert(
        "INSERT INTO statuses(code) VALUES (?)"
    ) is False
    assert ExternalConnection._is_multi_row_insert(
        "SELECT * FROM t"
    ) is False


def test_oracle_list_tables_returns_lowercase():
    """Обычные имена объектов Oracle приводятся к нижнему регистру."""
    raw = _FakeRaw()
    conn = ExternalConnection("oracle", raw, get_dialect("oracle"))
    assert conn.list_tables() == ["workplaces_data"]


# --------------------------------------------------------------------------- #
#  Схема и описания
# --------------------------------------------------------------------------- #
def test_schema_full_seeds_sla_ci_and_catalog():
    """Полная схема содержит начальные записи SLA, КЕ и портала."""
    sql = schema_full_sql()
    for token in (
        "INSERT OR IGNORE INTO sla_rules(ticket_type, priority",
        "INSERT OR IGNORE INTO ci_relation_types(code, name",
        "INSERT OR IGNORE INTO service_catalog_items(code, name",
    ):
        assert token in sql, token
    assert "('incident', 'critical', 240, 240, 1" in sql
    # seed построчный: у частичного дубля пропускается только одна строка
    line = next(
        item for item in sql.splitlines()
        if item.startswith("INSERT OR IGNORE INTO statuses(")
    )
    assert line.endswith(");")


class _DocsCursor:
    def fetchone(self):
        return None

    def fetchall(self):
        return []


class _DocsConn:
    """Двойник соединения Oracle для проверки заполнения schema_docs."""

    engine = "oracle"

    def __init__(self):
        self.rows: list = []

    def execute(self, sql, params=()):
        return _DocsCursor()

    def executemany(self, sql, rows):
        self.rows = list(rows)


def test_schema_docs_oracle_empty_column_is_space():
    """В Oracle пустая строка — NULL: column_name для таблиц равен пробелу."""
    conn = _DocsConn()
    count = ensure_schema_docs(conn)
    assert count == len(conn.rows) and conn.rows
    object_rows = [row for row in conn.rows if row[0] in ("table", "view")]
    assert object_rows
    assert all(row[2] == " " for row in object_rows)
    column_rows = [row for row in conn.rows if row[0] == "column"]
    assert column_rows and all(row[2] for row in column_rows)


# --------------------------------------------------------------------------- #
#  ITSM без таблицы people (внешняя СУБД)
# --------------------------------------------------------------------------- #
def test_itsm_user_stats_uses_users_when_no_people(tmp_path):
    """Если таблицы people нет, статистика читает представление users."""
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    from db.connection import Database

    db = Database(path)
    try:
        services = AppServices(db, user="tester")
        services.users.create({"login": "ivanov", "fio": "Иванов Иван",
                               "department": "ИТ", "status": "active"})
        itsm = ITSMService(db, user="tester")
        rows = itsm.user_stats_list()
        assert any(row.get("login") == "ivanov" for row in rows), rows
    finally:
        db.close()
