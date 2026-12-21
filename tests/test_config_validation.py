"""Проверка config.json и сообщения о нехватке компонентов."""
from __future__ import annotations

import copy
import json

import pytest

from db import external
from db.external import component_status
from utils.config import (
    AppConfig, ConfigError, DEFAULTS, ensure_valid_config, load_config,
    validate_config,
)


def test_default_config_has_no_errors():
    cfg = AppConfig(path=None, data=copy.deepcopy(DEFAULTS))
    assert validate_config(cfg) == []
    ensure_valid_config(cfg)


def test_validation_reports_types_and_ranges_in_russian():
    data = copy.deepcopy(DEFAULTS)
    data["database"]["port"] = "8000"
    data["database"]["retries"] = 100
    data["database"]["engine"] = "mysql"
    data["web"]["session_hours"] = 0
    data["web"]["secret"] = "short"
    data["web"]["secure_cookie"] = "yes"
    data["logging"]["level"] = "VERBOSE"
    data["security"]["attachments_quota_mb"] = -5
    problems = validate_config(data)
    text = "\n".join(problems)
    assert "«database.port»" in text and "целое число" in text
    assert "«database.retries»" in text and "вне диапазона" in text
    assert "«database.engine»" in text and "sqlite, postgresql" in text
    assert "«web.session_hours»" in text and "вне диапазона" in text
    assert "«web.secret»" in text and "16 символов" in text
    assert "«web.secure_cookie»" in text and "да/нет" in text
    assert "«logging.level»" in text
    assert "«security.attachments_quota_mb»" in text and "вне диапазона" in text
    with pytest.raises(ConfigError) as error:
        ensure_valid_config(data)
    assert "config.json содержит ошибки" in str(error.value)


def test_validation_reports_bad_section_and_json(tmp_path):
    data = {"database": "sqlite"}
    problems = validate_config(data)
    assert any("Раздел «database»" in item for item in problems)
    path = tmp_path / "config.json"
    path.write_text("{broken json", encoding="utf-8")
    cfg = load_config(path)
    problems = validate_config(cfg)
    assert any("не является правильным JSON" in item for item in problems)


def test_missing_components_show_what_to_install(monkeypatch):
    def missing(name):
        return None

    monkeypatch.setattr(external.importlib.util, "find_spec", missing)
    for engine, expected in (
        ("postgresql", "psycopg2-binary"),
        ("mssql", "pyodbc"),
        ("oracle", "oracledb"),
    ):
        status = component_status(engine)
        assert status["ok"] is False
        assert expected in status["hint"]
        assert "pip install" in status["hint"]
    assert component_status("sqlite")["ok"] is True


def test_windows_service_status_is_safe():
    pytest.importorskip("win32serviceutil")
    from web.windows_service import component_status as service_component
    from web.windows_service import service_status
    check = service_component()
    assert check["ok"] is True
    status = service_status()
    assert "message" in status
    assert isinstance(status["installed"], bool)
