"""
Тесты поддержки внешних СУБД: диалекты SQL, схема, конфиг и обёртка
соединения. Серверы PostgreSQL/MSSQL/Oracle для тестов не нужны: драйвер
подменяется простым двойником.
"""
from __future__ import annotations

import re
import sqlite3

import pytest

from db import connection as connection_module
from db.connection import Database, schema_full_sql
from db.dialect import (
    get_dialect,
    normalize_engine,
    split_scripts,
)
from db.external import ExternalConnection, Row
from utils.config import AppConfig, DEFAULTS


# --------------------------------------------------------------------------- #
#  Имена движков и конфигурация
# --------------------------------------------------------------------------- #
def test_normalize_engine_aliases():
    assert normalize_engine("sqlite") == "sqlite"
    assert normalize_engine("PostgreSQL") == "postgresql"
    assert normalize_engine("pg") == "postgresql"
    assert normalize_engine("sql server") == "mssql"
    assert normalize_engine("oracle") == "oracle"
    assert normalize_engine("") == "sqlite"
    with pytest.raises(ValueError):
        normalize_engine("mysql")


def test_config_external_engine_and_settings(monkeypatch):
    cfg = AppConfig(path=None, data={
        "database": {
            **DEFAULTS["database"],
            "engine": "postgresql",
            "host": "db.local",
            "port": 5433,
            "name": "cmdb_prod",
            "user": "cmdb",
            "password": "secret",
        }
    })
    assert cfg.db_engine == "postgresql"
    assert cfg.db_is_external is True
    assert cfg.db_is_network is False
    settings = cfg.db_settings
    assert settings["host"] == "db.local"
    assert settings["port"] == 5433
    assert settings["name"] == "cmdb_prod"
    assert settings["password"] == "secret"
    assert "PostgreSQL" in cfg.db_target
    monkeypatch.setenv("CMDB_DB_PASSWORD", "from-env")
    assert cfg.db_settings["password"] == "from-env"


def test_config_sqlite_is_default():
    cfg = AppConfig(path=None, data={"database": dict(DEFAULTS["database"])})
    assert cfg.db_engine == "sqlite"
    assert cfg.db_is_external is False


# --------------------------------------------------------------------------- #
#  Перевод запросов
# --------------------------------------------------------------------------- #
def test_sqlite_dialect_does_not_change_sql():
    dialect = get_dialect("sqlite")
    sql = "SELECT IFNULL(a, '') FROM t WHERE b LIKE ? LIMIT 5"
    result = dialect.translate_runtime(sql)
    assert result.sql == sql
    assert result.ignore_duplicate is False
    assert dialect.placeholders(sql, ("x",)) == sql


def test_postgresql_translation():
    dialect = get_dialect("postgresql")
    result = dialect.translate_runtime(
        "SELECT cf(IFNULL(CAST(name AS TEXT), '')) FROM users"
        " WHERE login = ? COLLATE NOCASE AND name LIKE ? LIMIT 10"
    )
    assert "LOWER(COALESCE(CAST(name AS TEXT), ''))" in result.sql
    assert "LOWER(login) = LOWER(?)" in result.sql
    assert "ILIKE ?" in result.sql
    assert "LIMIT 10" in result.sql
    assert "COLLATE NOCASE" not in result.sql
    assert dialect.placeholders(result.sql, ("a", "b")) == (
        "SELECT LOWER(COALESCE(CAST(name AS TEXT), '')) FROM users"
        " WHERE LOWER(login) = LOWER(%s) AND name ILIKE %s LIMIT 10"
    )


def test_postgresql_ignore_duplicate_and_group_concat():
    dialect = get_dialect("postgresql")
    result = dialect.translate_runtime(
        "INSERT OR IGNORE INTO statuses(code) VALUES (?)"
    )
    assert result.sql.endswith("ON CONFLICT DO NOTHING")
    assert result.ignore_duplicate is False
    result = dialect.translate_runtime(
        "SELECT GROUP_CONCAT(e.equipment_no, ', ') FROM x e"
    )
    assert "STRING_AGG(e.equipment_no, ', ')" in result.sql


def test_mssql_translation():
    dialect = get_dialect("mssql")
    result = dialect.translate_runtime(
        "SELECT IFNULL(a, '') || ' / ' || b FROM t"
        " WHERE name LIKE ? ORDER BY name LIMIT ?"
    )
    assert "COALESCE(a, '') + ' / ' + b" in result.sql
    assert "ORDER BY name OFFSET 0 ROWS FETCH NEXT ? ROWS ONLY" in result.sql
    result = dialect.translate_runtime("SELECT * FROM t WHERE a = ? LIMIT 5")
    assert "ORDER BY (SELECT NULL) OFFSET 0 ROWS FETCH NEXT 5 ROWS ONLY" in result.sql
    result = dialect.translate_runtime(
        "SELECT * FROM t WHERE id IN (SELECT id FROM x ORDER BY id LIMIT 1)"
    )
    assert "ORDER BY id OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY" in result.sql
    result = dialect.translate_runtime(
        "INSERT OR IGNORE INTO t(a) VALUES (?)"
    )
    assert result.ignore_duplicate is True
    assert "OR IGNORE" not in result.sql
    assert "CAST(name AS TEXT)" not in dialect.translate_runtime(
        "SELECT CAST(name AS TEXT) FROM t"
    ).sql


def test_oracle_translation():
    dialect = get_dialect("oracle")
    result = dialect.translate_runtime(
        "SELECT cf(IFNULL(CAST(name AS TEXT), '')) FROM users"
        " WHERE name LIKE ? LIMIT ?"
    )
    assert "LOWER(COALESCE(CAST(name AS VARCHAR2(4000)), ''))" in result.sql
    assert "FETCH FIRST ? ROWS ONLY" in result.sql
    assert dialect.placeholders(result.sql, ("a", 5)).endswith(
        "LIKE :1 FETCH FIRST :2 ROWS ONLY"
    )
    result = dialect.translate_runtime(
        "SELECT GROUP_CONCAT(e.equipment_no, ', ') FROM x e"
    )
    assert "LISTAGG(e.equipment_no, ', ') WITHIN GROUP" in result.sql
    result = dialect.translate_runtime(
        "SELECT * FROM t WHERE TRIM(CAST(a AS TEXT)) <> ''"
    )
    assert "IS NOT NULL" in result.sql
    result = dialect.translate_runtime(
        "INSERT OR IGNORE INTO t(a) VALUES (?)"
    )
    assert result.ignore_duplicate is True
    assert "OR IGNORE" not in result.sql


# --------------------------------------------------------------------------- #
#  Полная схема в диалектах
# --------------------------------------------------------------------------- #
def _translated_schema(engine: str) -> str:
    dialect = get_dialect(engine)
    parts: list[str] = []
    for statement in split_scripts(schema_full_sql()):
        if re.match(r"\s*(CREATE|DROP|ALTER)\b", statement, re.I):
            text = dialect.translate_ddl(statement)
        else:
            text = dialect.translate_runtime(statement).sql
        if text.strip():
            parts.append(text)
    return "\n".join(parts)


@pytest.mark.parametrize("engine", ["postgresql", "mssql", "oracle"])
def test_schema_has_no_sqlite_only_syntax(engine):
    text = _translated_schema(engine)
    for token in (
        "AUTOINCREMENT", "IFNULL", "GROUP_CONCAT", "COLLATE NOCASE",
        "INSERT OR IGNORE", "INSERT OR REPLACE",
    ):
        assert token not in text.upper()
    if engine == "oracle":
        assert not re.search(r"\bLIMIT\s", text, re.I)
        assert "GENERATED BY DEFAULT ON NULL AS IDENTITY" in text
        assert "VARCHAR2(" in text
        assert "CREATE OR REPLACE VIEW devices" in text
        # Частичный уникальный индекс Oracle: функция CASE.
        assert "CASE WHEN valid_to IS NULL THEN code_attr_id END" in text
    if engine == "mssql":
        assert "IDENTITY(1,1)" in text
        assert "NVARCHAR(MAX)" in text
        assert "NVARCHAR(450)" in text
        assert "CREATE OR ALTER VIEW devices" in text
        assert "OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY" in text
    if engine == "postgresql":
        assert "GENERATED BY DEFAULT AS IDENTITY" in text
        assert "CREATE OR REPLACE VIEW devices" in text
        assert "WHERE valid_to IS NULL" in text


def test_oracle_empty_default_columns_are_nullable():
    text = _translated_schema("oracle")
    match = re.search(r"CREATE TABLE statuses \((.*?)\n\)", text, re.S)
    assert match
    body = match.group(1)
    line = next(item for item in body.splitlines() if "created_by" in item)
    assert "NOT NULL" not in line
    assert "DEFAULT NULL" in line


# --------------------------------------------------------------------------- #
#  Обёртка соединения на двойнике драйвера
# --------------------------------------------------------------------------- #
class _FakeError(Exception):
    pass


class _FakeCursor:
    def __init__(self, raw):
        self.raw = raw
        self.description = None
        self.rowcount = -1
        self._rows: list[tuple] = []
        self.lastrowid = None

    def execute(self, sql, params=None):
        self.raw.executed.append((sql, params))
        if (self.raw.fail_next is not None
                and sql.lstrip().upper().startswith("INSERT")):
            error = self.raw.fail_next
            self.raw.fail_next = None
            raise error
        upper = sql.upper()
        if upper.startswith("SELECT LASTVAL"):
            self.description = [("lastval",)]
            self._rows = [(42,)]
            self.rowcount = 1
        elif "INFORMATION_SCHEMA.COLUMNS" in upper:
            # У таблицы t нет колонки IDENTITY за автоинкрементом.
            self.description = [("column_name",)]
            self._rows = []
            self.rowcount = 0
        elif upper.startswith("SELECT"):
            self.description = [("id",), ("name",)]
            self._rows = [(1, "Тест")]
            self.rowcount = 1
        elif "RETURNING" in upper:
            self.description = [("id",)]
            self._rows = [(42,)]
            self.rowcount = 1
        else:
            self.description = None
            self._rows = []
            self.rowcount = 1

    def executemany(self, sql, rows):
        self.raw.executed.append((sql, list(rows)))
        self.rowcount = len(list(rows))

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def fetchmany(self, size=1):
        rows, self._rows = self._rows[:size], self._rows[size:]
        return rows

    def close(self):
        pass


class _FakeRaw:
    def __init__(self):
        self.autocommit = True
        self.executed: list = []
        self.commits = 0
        self.rollbacks = 0
        self.fail_next = None

    def cursor(self):
        return _FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


def _fake_external(engine: str):
    raw = _FakeRaw()
    return ExternalConnection(engine, raw, get_dialect(engine)), raw


def test_external_connection_rows_and_lastrowid():
    conn, raw = _fake_external("postgresql")
    cursor = conn.execute("SELECT id, name FROM t WHERE id = ?", (1,))
    row = cursor.fetchone()
    assert isinstance(row, Row)
    assert row[0] == 1 and row["name"] == "Тест"
    assert dict(row) == {"id": 1, "name": "Тест"}
    assert raw.executed[-1] == ("SELECT id, name FROM t WHERE id = %s", [1])

    cursor = conn.execute("INSERT INTO t(name) VALUES (?)", ("x",))
    assert cursor.lastrowid == 42
    assert raw.executed[-2][0] == "INSERT INTO t(name) VALUES (%s)"


def test_external_connection_transaction_switches_autocommit():
    conn, raw = _fake_external("mssql")
    conn.execute("BEGIN IMMEDIATE")
    assert raw.autocommit is False
    conn.execute("INSERT INTO t(a) VALUES (?)", (1,))
    conn.execute("COMMIT")
    assert raw.autocommit is True
    assert raw.commits == 1
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("ROLLBACK")
    assert raw.rollbacks == 1


def test_external_connection_ignores_duplicate():
    conn, raw = _fake_external("oracle")
    raw.fail_next = _FakeError("ORA-00001: unique constraint violated")
    cursor = conn.execute("INSERT OR IGNORE INTO t(a) VALUES (?)", (1,))
    assert cursor.rowcount == 0
    assert raw.executed[-1][0] == "INSERT INTO t(a) VALUES (:1)"


def test_external_connection_translates_ddl_and_script():
    conn, raw = _fake_external("oracle")
    conn.executescript(
        "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT);\n"
        "CREATE UNIQUE INDEX ux_t ON t(name) WHERE valid_to IS NULL;"
    )
    sqls = [item[0] for item in raw.executed]
    assert any("GENERATED BY DEFAULT ON NULL AS IDENTITY" in sql for sql in sqls)
    assert any("CASE WHEN valid_to IS NULL THEN name END" in sql for sql in sqls)


def test_database_external_uses_wrapper(monkeypatch):
    conn, raw = _fake_external("postgresql")
    monkeypatch.setattr(connection_module, "connect_external",
                        lambda engine, settings, timeout: conn)
    database = Database(
        "data/cmdb.db", engine="postgresql",
        settings={"host": "localhost", "name": "cmdb"},
    )
    assert database.is_external is True
    assert "PostgreSQL" in database.target
    assert database.scalar("SELECT id FROM t WHERE id = ?", (1,)) == 1
    assert database.backup("backup") is None
    with database.transaction() as tx:
        tx.execute("UPDATE t SET name = ? WHERE id = ?", ("a", 1))
    assert raw.commits == 1
    database.close()


def test_sqlite_database_still_works(tmp_path):
    path = tmp_path / "cmdb.db"
    connection_module.ensure_database(path)
    database = Database(path)
    assert database.is_external is False
    assert database.scalar("SELECT 1") == 1
    database.close()
