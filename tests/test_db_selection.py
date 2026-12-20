"""Выбор БД и подключение MSSQL от пользователя Windows."""
from __future__ import annotations

import sys
import types

import pytest

from db.external import _connect_mssql
from utils.config import AppConfig, DEFAULTS


def test_mssql_config_uses_windows_auth_by_default():
    cfg = AppConfig(path=None, data={
        "database": {
            **DEFAULTS["database"],
            "engine": "mssql",
            "host": "sql.local",
            "name": "cmdb",
        }
    })
    assert cfg.db_engine == "mssql"
    settings = cfg.db_settings
    assert settings["windows_auth"] is True


def test_mssql_uses_trusted_connection_without_uid_and_pwd(monkeypatch):
    captured = {}

    class FakeCursor:
        def close(self):
            pass

    class FakeConnection:
        def close(self):
            pass

    def connect(connection_string, autocommit=True):
        captured["dsn"] = connection_string
        captured["autocommit"] = autocommit
        return FakeConnection()

    fake = types.SimpleNamespace(
        drivers=lambda: ["ODBC Driver 18 for SQL Server"],
        connect=connect,
    )
    monkeypatch.setitem(sys.modules, "pyodbc", fake)

    _connect_mssql({
        "host": "sql.local",
        "port": 1433,
        "name": "cmdb",
        "user": "ignored",
        "password": "ignored",
        "windows_auth": True,
    }, 5.0)
    dsn = captured["dsn"]
    assert "Trusted_Connection=yes" in dsn
    assert "UID=" not in dsn
    assert "PWD=" not in dsn
    assert "SERVER=sql.local,1433" in dsn
    assert "DATABASE=cmdb" in dsn


def test_mssql_explicit_sql_user_when_windows_auth_off(monkeypatch):
    captured = {}

    class FakeConnection:
        def close(self):
            pass

    def connect(connection_string, autocommit=True):
        captured["dsn"] = connection_string
        return FakeConnection()

    fake = types.SimpleNamespace(
        drivers=lambda: ["ODBC Driver 18 for SQL Server"],
        connect=connect,
    )
    monkeypatch.setitem(sys.modules, "pyodbc", fake)
    _connect_mssql({
        "host": "sql.local", "name": "cmdb",
        "user": "sa", "password": "secret", "windows_auth": False,
    }, 5.0)
    dsn = captured["dsn"]
    assert "Trusted_Connection" not in dsn
    assert "UID=sa" in dsn
    assert "PWD=secret" in dsn
