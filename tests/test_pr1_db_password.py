"""PR #1: защищённое хранение пароля СУБД и настройка внешней СУБД.

Проверяется:
  * DPAPI на Windows и файл с правами 600 на Linux;
  * password_ref, приоритеты пароля и перенос из открытого config.json;
  * предупреждение при открытом пароле;
  * CMDB_DB_PASSWORD вместе с dsn;
  * санитизация ошибок подключения, веб-ответов, логов и audit_log;
  * маскировка пароля в окне DatabaseDialog.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

import pytest

from db import external
from db.connection import Database, ensure_database
from repositories.audit import record_settings_change
from utils import secrets_store, startup
from utils.config import DEFAULTS, AppConfig, load_config
from utils.errors import DatabaseError


def _config(tmp_path) -> AppConfig:
    data = {
        name: dict(value) if isinstance(value, dict) else value
        for name, value in DEFAULTS.items()
    }
    return AppConfig(path=tmp_path / "config.json", data=data)


def test_dpapi_store_roundtrip(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("DPAPI доступен только в Windows")
    ref = secrets_store.store_password("Db-Secret-2026!")
    assert ref.startswith("dpapi:")
    assert "Db-Secret-2026!" not in ref
    assert secrets_store.read_password_ref(ref) == "Db-Secret-2026!"


def test_linux_file_store_600(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets_store.sys, "platform", "linux")
    monkeypatch.delenv("CMDB_DB_PASSWORD_STORE", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    ref = secrets_store.store_password("Linux-Secret-2026!")
    assert ref.startswith("file:")
    path = Path(ref.split(":", 1)[1])
    assert path == tmp_path / "cfg" / "cmdb" / "db_password"
    assert path.read_text(encoding="utf-8") == "Linux-Secret-2026!"
    assert secrets_store.read_password_ref(ref) == "Linux-Secret-2026!"
    if os.name != "nt":
        assert (path.stat().st_mode & 0o777) == 0o600


def test_password_ref_priority_and_legacy(tmp_path):
    ref_file = tmp_path / "db_password"
    ref_file.write_text("stored-secret", encoding="utf-8")
    section = {
        "password_ref": f"file:{ref_file}",
        "password": "legacy-secret",
    }
    env = {"CMDB_DB_PASSWORD": "env-secret"}
    assert secrets_store.resolve_password(section, env) == "stored-secret"
    assert secrets_store.resolve_password(
        {"password": "legacy-secret"}, env
    ) == "env-secret"
    assert secrets_store.resolve_password(
        {"password": "legacy-secret"}, {}
    ) == "legacy-secret"
    assert secrets_store.resolve_password(
        {"password_ref": "env:CMDB_DB_PASSWORD"}, env
    ) == "env-secret"


def test_move_plaintext_password_clears_config(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets_store.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    config = _config(tmp_path)
    config.set("database", "password", "Old-Open-Secret")
    config.save()
    assert "Old-Open-Secret" in config.path.read_text(encoding="utf-8")

    ref = secrets_store.move_plaintext_password(config)
    saved = load_config(config.path)
    assert saved.value("database", "password") == ""
    assert saved.value("database", "password_ref") == ref
    assert "Old-Open-Secret" not in config.path.read_text(encoding="utf-8")
    assert secrets_store.resolve_password(saved.section("database")) == \
        "Old-Open-Secret"


def test_plaintext_warning_logged(caplog):
    config = _config(Path("."))
    config.set("database", "password", "Open-Secret")
    logger = logging.getLogger("test.pr1.warning")
    with caplog.at_level(logging.WARNING, logger="test.pr1.warning"):
        assert secrets_store.log_plaintext_warning(config, logger) is True
    assert "Пароль в config.json — небезопасно" in caplog.text
    assert "Open-Secret" not in caplog.text


def test_gui_startup_dialog_moves_password(tmp_path, monkeypatch, caplog):
    class _FakeBox:
        Warning = 2
        AcceptRole = 0
        RejectRole = 1

        def __init__(self, *_args, **_kwargs):
            self.buttons: list[tuple[str, object]] = []
            self._clicked = None
            self.move_button = None

        def setIcon(self, *_args):
            return None

        def setWindowTitle(self, *_args):
            return None

        def setText(self, *_args):
            return None

        def setInformativeText(self, *_args):
            return None

        def setDefaultButton(self, *_args):
            return None

        def addButton(self, text, _role):
            button = object()
            if text.startswith("Перенести"):
                self.move_button = button
            self.buttons.append((text, button))
            return button

        def exec_(self):
            self._clicked = self.move_button
            return 0

        def clickedButton(self):
            return self._clicked

    monkeypatch.setattr(startup, "QMessageBox", _FakeBox)
    monkeypatch.setattr(secrets_store.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    config = _config(tmp_path)
    config.set("database", "password", "Gui-Open-Secret")
    config.save()
    with caplog.at_level(logging.WARNING, logger="utils.startup"):
        assert startup.ask_move_plaintext_password(config) is True
    saved = load_config(config.path)
    assert saved.value("database", "password") == ""
    assert saved.value("database", "password_ref").startswith("file:")
    assert "Gui-Open-Secret" not in config.path.read_text(encoding="utf-8")


def test_env_password_applied_without_dsn(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.set("database", "engine", "postgresql")
    config.set("database", "password", "legacy")
    monkeypatch.setenv("CMDB_DB_PASSWORD", "Env-Secret-2026")
    assert config.db_settings["password"] == "Env-Secret-2026"


def _fake_psycopg(monkeypatch):
    calls: list[tuple[tuple, dict]] = []

    class _Raw:
        autocommit = True

        def close(self):
            return None

        def commit(self):
            return None

        def rollback(self):
            return None

    class _Module:
        @staticmethod
        def connect(*args, **kwargs):
            calls.append((args, kwargs))
            return _Raw()

    import types

    monkeypatch.setitem(sys.modules, "psycopg2", types.SimpleNamespace(
        connect=_Module.connect
    ))
    return calls


def test_env_password_applied_with_dsn(tmp_path, monkeypatch):
    calls = _fake_psycopg(monkeypatch)
    config = _config(tmp_path)
    config.set("database", "engine", "postgresql")
    config.set("database", "dsn", "postgresql://cmdb@db.local:5432/cmdb")
    monkeypatch.setenv("CMDB_DB_PASSWORD", "Dsn-Env-Secret")
    settings = config.db_settings
    assert settings["password"] == "Dsn-Env-Secret"
    conn = external.connect_external("postgresql", settings, timeout=5)
    conn.close()
    assert calls
    args, kwargs = calls[0]
    assert "Dsn-Env-Secret" in args[0]
    assert "Dsn-Env-Secret" not in str(kwargs)


def test_dsn_password_has_priority_over_env(monkeypatch):
    calls = _fake_psycopg(monkeypatch)
    config = _config(Path("."))
    config.set("database", "engine", "postgresql")
    config.set(
        "database", "dsn",
        "postgresql://cmdb:Inside-Dsn-Secret@db.local:5432/cmdb",
    )
    monkeypatch.setenv("CMDB_DB_PASSWORD", "Env-Secret")
    conn = external.connect_external("postgresql", config.db_settings, timeout=5)
    conn.close()
    args, _kwargs = calls[0]
    assert "Inside-Dsn-Secret" in args[0]
    assert "Env-Secret" not in args[0]


def test_connection_error_is_sanitized(monkeypatch):
    secret = "VerySecretPass"
    def _fail(_settings, _timeout):
        raise RuntimeError(
            f"connection failed: postgresql://user:{secret}@db.local/cmdb "
            f"password={secret} pwd={secret}"
        )
    monkeypatch.setattr(external, "_connect_postgresql", _fail)
    config = _config(Path("."))
    config.set("database", "engine", "postgresql")
    config.set("database", "password", secret)
    monkeypatch.delenv("CMDB_DB_PASSWORD", raising=False)
    with pytest.raises(DatabaseError) as info:
        external.connect_external("postgresql", config.db_settings, timeout=5)
    text = str(info.value)
    assert secret not in text
    assert "***" in text


def test_sanitize_patterns():
    secret = "S3cret!"
    sample = (
        f"password={secret}; pwd={secret}; "
        f"postgresql://user:{secret}@host/db "
        f"user:{secret}@host "
        f'{{"password": "{secret}"}}'
    )
    cleaned = secrets_store.sanitize(sample, [secret])
    assert secret not in cleaned
    assert cleaned.count("***") >= 5


def test_record_settings_change_has_no_password(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    database = Database(path)
    try:
        record_settings_change(database, "admin", ["engine", "password"])
        rows = database.query("SELECT * FROM audit_log")
        assert rows
        text = json.dumps([dict(row) for row in rows], ensure_ascii=False)
        assert "password" in text
        assert "SuperSecret" not in text
    finally:
        database.close()


def test_web_startup_error_logged_without_password(tmp_path, monkeypatch, caplog):
    import web.main as web_main

    config = _config(tmp_path)
    monkeypatch.setattr(web_main, "load_config", lambda: config)
    secret = "WebStart-Secret"
    def _fail(*_args, **_kwargs):
        raise DatabaseError(
            f"Не удалось подключиться: password={secret} "
            f"postgresql://user:{secret}@host/db"
        )
    monkeypatch.setattr(web_main, "open_database", _fail)
    with caplog.at_level(logging.ERROR, logger="web.main"):
        with pytest.raises(DatabaseError) as info:
            web_main.create_app(str(tmp_path / "cmdb.db"),
                                settings=web_main.WebSettings(
                                    secret="test-secret-key-0123456789",
                                    password_iterations=1000,
                                ))
    assert secret not in str(info.value)
    assert secret not in caplog.text
    assert "***" in caplog.text


def _web_client(tmp_path, monkeypatch, **config_values):
    import web.main as web_main
    config = _config(tmp_path)
    for key, value in config_values.items():
        config.set("database", key, value)
    config.save()
    monkeypatch.setattr(web_main, "load_config", lambda: config)
    app = web_main.create_app(
        str(tmp_path / "cmdb.db"),
        settings=web_main.WebSettings(
            secret="test-secret-key-0123456789",
            password_iterations=1000,
        ),
    )
    from fastapi.testclient import TestClient

    return web_main, config, TestClient(
        app, base_url="https://testserver", follow_redirects=False
    )


def _login_admin(client) -> None:
    assert client.post("/login", data={"login": "admin", "password": ""}
                       ).status_code == 303
    token = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )[0][0]
    assert client.post("/password", data={
        "new_password": "Chief-Pass-2026!",
        "repeat_password": "Chief-Pass-2026!",
        "csrf_token": token,
    }).status_code == 303


def _csrf(client) -> str:
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )
    return str(rows[0][0]) if rows else ""


def test_web_settings_page_hides_password_and_shows_warning(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient  # noqa: F401 - проверка наличия

    _main, _config, client = _web_client(
        tmp_path, monkeypatch,
        password="Plain-Web-Secret",
        password_ref="",
    )
    _login_admin(client)
    response = client.get("/settings")
    assert response.status_code == 200
    assert "Plain-Web-Secret" not in response.text
    assert "Пароль в config.json — небезопасно" in response.text
    assert "/settings/database/migrate-password" in response.text


def test_web_database_save_stores_password_and_audits_fields(
    tmp_path, monkeypatch
):
    secret = "Web-New-Secret-2026"
    monkeypatch.setattr(secrets_store, "store_password",
                        lambda password: "file:/tmp/test_secret")
    _main, config, client = _web_client(tmp_path, monkeypatch)
    _login_admin(client)
    response = client.post("/settings/database", data={
        "csrf_token": _csrf(client),
        "engine": "postgresql",
        "host": "db.local",
        "port": "5432",
        "name": "cmdb",
        "user": "cmdb",
        "password": secret,
        "dsn": "",
        "sslmode": "require",
        "options": "",
        "driver": "",
    })
    assert response.status_code == 303
    saved = load_config(config.path)
    assert saved.value("database", "engine") == "postgresql"
    assert saved.value("database", "password_ref") == "file:/tmp/test_secret"
    assert saved.value("database", "password") == ""
    assert secret not in config.path.read_text(encoding="utf-8")
    rows = client.app.state.database.query("SELECT * FROM audit_log")
    text = json.dumps([dict(row) for row in rows], ensure_ascii=False)
    assert "password" in text
    assert secret not in text


def test_web_database_error_response_and_log_have_no_password(
    tmp_path, monkeypatch, caplog
):
    secret = "Web-Error-Secret-2026"

    def _fail(_password):
        raise secrets_store.SecretStoreError(
            f"Не удалось сохранить password={secret}"
        )

    monkeypatch.setattr(secrets_store, "store_password", _fail)
    _main, _config, client = _web_client(tmp_path, monkeypatch)
    _login_admin(client)
    with caplog.at_level(logging.WARNING, logger="web.main"):
        response = client.post("/settings/database", data={
            "csrf_token": _csrf(client),
            "engine": "postgresql",
            "host": "db.local",
            "port": "5432",
            "name": "cmdb",
            "user": "cmdb",
            "password": secret,
            "dsn": "",
            "sslmode": "",
            "options": "",
            "driver": "",
        })
    assert response.status_code == 303
    location = response.headers["location"]
    assert secret not in location
    assert secret not in caplog.text
    assert "***" in caplog.text


def test_gui_dialog_masks_password_and_saves_ref(tmp_path, qapp, monkeypatch):
    from PyQt5.QtWidgets import QLineEdit
    from ui.dialogs.database_dialog import DatabaseDialog

    monkeypatch.setattr(secrets_store, "store_password",
                        lambda password: "file:/tmp/dialog_secret")
    config = _config(tmp_path)
    config.set("database", "engine", "postgresql")
    dialog = DatabaseDialog(config)
    assert dialog.password_edit.echoMode() == QLineEdit.Password
    index = dialog.engine_combo.findData("postgresql")
    dialog.engine_combo.setCurrentIndex(index)
    dialog.host_edit.setText("db.local")
    dialog.port_edit.setText("5432")
    dialog.name_edit.setText("cmdb")
    dialog.user_edit.setText("cmdb")
    dialog.password_edit.setText("Dialog-Secret-2026")
    dialog._accept()
    saved = load_config(config.path)
    assert saved.value("database", "engine") == "postgresql"
    assert saved.value("database", "host") == "db.local"
    assert saved.value("database", "password_ref") == "file:/tmp/dialog_secret"
    assert saved.value("database", "password") == ""
    assert "Dialog-Secret-2026" not in config.path.read_text(encoding="utf-8")


def test_config_example_has_password_ref_without_plaintext():
    example = Path(__file__).resolve().parents[1] / "config.example.json"
    data = json.loads(example.read_text(encoding="utf-8"))
    database = data["database"]
    assert "password_ref" in database
    assert "password" not in database
