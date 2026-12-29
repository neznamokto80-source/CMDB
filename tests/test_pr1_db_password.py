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
import secrets
import sys
from pathlib import Path

import pytest

from db import external
from db.connection import Database, ensure_database
from repositories.audit import record_settings_change
from utils import secrets_store, startup
from utils.config import DEFAULTS, AppConfig, load_config
from utils.errors import DatabaseError

SECRET = secrets.token_urlsafe(32)
ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
DB_SECRET = "Db-" + secrets.token_hex(8) + "!"
LINUX_SECRET = "Linux-" + secrets.token_hex(8) + "!"
OLD_OPEN_SECRET = "OldOpen-" + secrets.token_hex(8)
OPEN_SECRET = "Open-" + secrets.token_hex(8)
GUI_OPEN_SECRET = "GuiOpen-" + secrets.token_hex(8)
LEGACY_SECRET = "Legacy-" + secrets.token_hex(8)
STORED_SECRET = "Stored-" + secrets.token_hex(8)
ENV_SECRET = "Env-" + secrets.token_hex(8)


def _config(tmp_path) -> AppConfig:
    data = {
        name: dict(value) if isinstance(value, dict) else value
        for name, value in DEFAULTS.items()
    }
    return AppConfig(path=tmp_path / "config.json", data=data)


def test_dpapi_store_roundtrip(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("DPAPI доступен только в Windows")
    ref = secrets_store.store_password(DB_SECRET)
    assert ref.startswith("dpapi:")
    assert DB_SECRET not in ref
    assert secrets_store.read_password_ref(ref) == DB_SECRET


def test_linux_file_store_600(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets_store.sys, "platform", "linux")
    monkeypatch.delenv("CMDB_DB_PASSWORD_STORE", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    ref = secrets_store.store_password(LINUX_SECRET)
    assert ref.startswith("file:")
    path = Path(ref.split(":", 1)[1])
    assert path == tmp_path / "cfg" / "cmdb" / "db_password"
    assert path.read_text(encoding="utf-8") == LINUX_SECRET
    assert secrets_store.read_password_ref(ref) == LINUX_SECRET
    if os.name != "nt":
        assert (path.stat().st_mode & 0o777) == 0o600


def test_password_ref_priority_and_legacy(tmp_path):
    ref_file = tmp_path / "db_password"
    ref_file.write_text(STORED_SECRET, encoding="utf-8")
    section = {
        "password_ref": f"file:{ref_file}",
        "password": LEGACY_SECRET,
    }
    env = {"CMDB_DB_PASSWORD": ENV_SECRET}
    assert secrets_store.resolve_password(section, env) == STORED_SECRET
    assert secrets_store.resolve_password(
        {"password": LEGACY_SECRET}, env
    ) == ENV_SECRET
    assert secrets_store.resolve_password(
        {"password": LEGACY_SECRET}, {}
    ) == LEGACY_SECRET
    assert secrets_store.resolve_password(
        {"password_ref": "env:CMDB_DB_PASSWORD"}, env
    ) == ENV_SECRET


def test_move_plaintext_password_clears_config(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets_store.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    config = _config(tmp_path)
    config.set("database", "password", OLD_OPEN_SECRET)
    config.save()
    assert OLD_OPEN_SECRET in config.path.read_text(encoding="utf-8")

    ref = secrets_store.move_plaintext_password(config)
    saved = load_config(config.path)
    assert saved.value("database", "password") == ""
    assert saved.value("database", "password_ref") == ref
    assert OLD_OPEN_SECRET not in config.path.read_text(encoding="utf-8")
    assert secrets_store.resolve_password(saved.section("database")) == \
        OLD_OPEN_SECRET


def test_plaintext_warning_logged(caplog):
    config = _config(Path("."))
    config.set("database", "password", OPEN_SECRET)
    logger = logging.getLogger("test.pr1.warning")
    with caplog.at_level(logging.WARNING, logger="test.pr1.warning"):
        assert secrets_store.log_plaintext_warning(config, logger) is True
    assert "Пароль в config.json — небезопасно" in caplog.text
    assert OPEN_SECRET not in caplog.text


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
    config.set("database", "password", GUI_OPEN_SECRET)
    config.save()
    with caplog.at_level(logging.WARNING, logger="utils.startup"):
        assert startup.ask_move_plaintext_password(config) is True
    saved = load_config(config.path)
    assert saved.value("database", "password") == ""
    assert saved.value("database", "password_ref").startswith("file:")
    assert GUI_OPEN_SECRET not in config.path.read_text(encoding="utf-8")


def test_env_password_applied_without_dsn(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.set("database", "engine", "postgresql")
    config.set("database", "password", LEGACY_SECRET)
    monkeypatch.setenv("CMDB_DB_PASSWORD", ENV_SECRET)
    assert config.db_settings["password"] == ENV_SECRET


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
    dsn_env_secret = "Dsn-" + secrets.token_hex(8)
    monkeypatch.setenv("CMDB_DB_PASSWORD", dsn_env_secret)
    settings = config.db_settings
    assert settings["password"] == dsn_env_secret
    conn = external.connect_external("postgresql", settings, timeout=5)
    conn.close()
    assert calls
    args, kwargs = calls[0]
    assert dsn_env_secret in args[0]
    assert dsn_env_secret not in str(kwargs)


def test_dsn_password_has_priority_over_env(monkeypatch):
    calls = _fake_psycopg(monkeypatch)
    config = _config(Path("."))
    config.set("database", "engine", "postgresql")
    dsn_secret = "Dsn-" + secrets.token_hex(8)
    env_secret = "Env-" + secrets.token_hex(8)
    config.set(
        "database", "dsn",
        f"postgresql://cmdb:{dsn_secret}@db.local:5432/cmdb",
    )
    monkeypatch.setenv("CMDB_DB_PASSWORD", env_secret)
    conn = external.connect_external("postgresql", config.db_settings, timeout=5)
    conn.close()
    args, _kwargs = calls[0]
    assert dsn_secret in args[0]
    assert env_secret not in args[0]


def test_connection_error_is_sanitized(monkeypatch):
    secret = "Very-" + secrets.token_hex(8)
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
    secret = "S3-" + secrets.token_hex(8) + "!"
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
    secret = "Super-" + secrets.token_hex(8)
    try:
        record_settings_change(database, "admin", ["engine", "password"])
        rows = database.query("SELECT * FROM audit_log")
        assert rows
        text = json.dumps([dict(row) for row in rows], ensure_ascii=False)
        assert "password" in text
        assert secret not in text
    finally:
        database.close()


def test_web_startup_error_logged_without_password(tmp_path, monkeypatch, caplog):
    import web.main as web_main

    config = _config(tmp_path)
    monkeypatch.setattr(web_main, "load_config", lambda: config)
    secret = "WebStart-" + secrets.token_hex(8)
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
                                    secret=SECRET,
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
            secret=SECRET,
            password_iterations=1000,
        ),
    )
    from fastapi.testclient import TestClient

    return web_main, config, TestClient(
        app, base_url="https://testserver", follow_redirects=False
    )


def _login_admin(client) -> None:
    assert client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    ).status_code == 303
    token = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )[0][0]
    assert client.post("/password", data={
        "new_password": ADMIN_PASSWORD,
        "repeat_password": ADMIN_PASSWORD,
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

    secret = "Plain-" + secrets.token_hex(8)

    _main, _config, client = _web_client(
        tmp_path, monkeypatch,
        password=secret,
        password_ref="",
    )
    _login_admin(client)
    response = client.get("/settings")
    assert response.status_code == 200
    assert secret not in response.text
    assert "Пароль в config.json — небезопасно" in response.text
    assert "/settings/database/migrate-password" in response.text


def test_web_database_save_stores_password_and_audits_fields(
    tmp_path, monkeypatch
):
    secret = "Web-New-" + secrets.token_hex(8)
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
    secret = "Web-Error-" + secrets.token_hex(8)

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
    dialog_secret = "Dialog-" + secrets.token_hex(8)
    dialog.password_edit.setText(dialog_secret)
    dialog._accept()
    saved = load_config(config.path)
    assert saved.value("database", "engine") == "postgresql"
    assert saved.value("database", "host") == "db.local"
    assert saved.value("database", "password_ref") == "file:/tmp/dialog_secret"
    assert saved.value("database", "password") == ""
    assert dialog_secret not in config.path.read_text(encoding="utf-8")


def test_config_example_has_password_ref_without_plaintext():
    example = Path(__file__).resolve().parents[1] / "config.example.json"
    data = json.loads(example.read_text(encoding="utf-8"))
    database = data["database"]
    assert "password_ref" in database
    assert "password" not in database
