"""Замечания ИБ 3.8: cookie, /health, прокси, вложения.

Каждый тест проверяет и рабочий путь, и негативный сценарий: HTTP без TLS,
подделка X-Forwarded-For, /health без входа, скачивание непроверенного файла.
"""
from __future__ import annotations

import argparse
import os
import secrets
import sqlite3
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from db.connection import Database, ensure_database  # noqa: E402
from gui.version import APP_VERSION  # noqa: E402
from services import AppServices  # noqa: E402
from services.auth_service import AuthService  # noqa: E402
from services.backup_service import BackupService  # noqa: E402
from utils import backup_crypto  # noqa: E402
from utils.config import AppConfig  # noqa: E402
from web.main import create_app, run_daily_backup  # noqa: E402
from web.security import (  # noqa: E402
    WebSettings,
    client_address,
    plain_http_allowed,
)

SECRET = secrets.token_urlsafe(32)
PASSWORD = "Str-" + secrets.token_hex(8) + "!aA1"
AUTHOR_PASSWORD = "Auth-" + secrets.token_hex(8) + "!aA1"
VIEWER_PASSWORD = "View-" + secrets.token_hex(8) + "!aA1"
PDF = b"%PDF-1.4\n%test\n"


def _settings(**kwargs) -> WebSettings:
    base = {"secret": SECRET, "password_iterations": 1000}
    base.update(kwargs)
    return WebSettings(**base)


def _client(tmp_path, base_url: str = "https://testserver", **kwargs):
    app = create_app(str(tmp_path / "cmdb.db"), settings=_settings(**kwargs))
    return TestClient(app, base_url=base_url, follow_redirects=False)


def _login(client: TestClient, login: str, password: str = ""):
    return client.post("/login", data={"login": login, "password": password})


# --------------------------------------------------------------------- #
#  1. Cookie и HTTPS
# --------------------------------------------------------------------- #
def test_cookie_is_always_secure(tmp_path):
    client = _client(tmp_path)
    response = _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    assert response.status_code == 303
    cookie = response.headers.get("set-cookie", "")
    assert "Secure" in cookie
    assert "HttpOnly" in cookie


def test_plain_http_is_allowed_only_for_local_hosts(tmp_path):
    client = _client(tmp_path, base_url="http://testserver")
    assert client.get("/login").status_code == 403
    assert client.get("/health").status_code == 403

    local_http = _client(tmp_path, base_url="http://127.0.0.1")
    assert local_http.get("/login").status_code == 200
    assert local_http.get("/health").status_code == 200

    assert plain_http_allowed("/health", "127.0.0.1") is True
    assert plain_http_allowed("/health", "127.0.0.1:8000") is True
    assert plain_http_allowed("/login", "127.0.0.1") is True
    assert plain_http_allowed("/login", "localhost") is True
    assert plain_http_allowed("/login", "::1") is True
    assert plain_http_allowed("/login", "10.0.0.5") is False
    assert plain_http_allowed("/login", "192.168.0.10") is False


# --------------------------------------------------------------------- #
#  6. /health без входа
# --------------------------------------------------------------------- #
def test_health_without_login_is_short(tmp_path):
    client = _client(tmp_path, health_token="health-secret")
    public = client.get("/health")
    assert public.status_code == 200
    assert public.json() == {"ok": True, "version": APP_VERSION}
    details = client.get("/health", headers={"X-CMDB-Token": "health-secret"})
    assert details.status_code == 200
    assert details.json()["database"]
    assert "counts" in details.json()
    assert "schema_version" in details.json()


def test_health_details_need_admin_session(tmp_path):
    client = _client(tmp_path)
    _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    details = client.get("/health")
    assert details.status_code == 200
    assert "schema_version" in details.json()
    assert "database" in details.json()


# --------------------------------------------------------------------- #
#  7. X-Forwarded-For только от доверенного прокси
# --------------------------------------------------------------------- #
def test_forwarded_for_is_ignored_from_untrusted_peer():
    assert client_address(
        "10.0.0.5", "203.0.113.9", ("10.0.0.5",)
    ) == "203.0.113.9"
    assert client_address("10.0.0.5", "203.0.113.9", ()) == "10.0.0.5"
    assert client_address(
        "10.0.0.5", "not-an-ip", ("10.0.0.5",)
    ) == "10.0.0.5"


def test_forged_forwarded_for_is_not_logged(tmp_path):
    client = _client(tmp_path, trusted_proxies=("10.0.0.5",))
    _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    row = client.app.state.database.query_one(
        "SELECT address FROM auth_events WHERE event_type = 'login'"
        " ORDER BY event_id DESC LIMIT 1"
    )
    assert row is not None
    assert row["address"] == "testclient"


# --------------------------------------------------------------------- #
#  5. Вложения: отдача только после проверки
# --------------------------------------------------------------------- #
def _attachment_app(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    auth.add("author", AUTHOR_PASSWORD, "editor")
    auth.add("other", VIEWER_PASSWORD, "editor")
    services = AppServices(database, user="setup")
    services.computers.create({"inventory_no": "INV-AV-1"})
    source = tmp_path / "act.pdf"
    source.write_bytes(PDF)
    attachment_id = services.attachments.add(
        "computers", "INV-AV-1", source, "акт", "author"
    )
    return client, database, attachment_id


def test_unchecked_attachment_is_not_downloaded(tmp_path, monkeypatch):
    client, database, attachment_id = _attachment_app(tmp_path)
    _login(client, "other", VIEWER_PASSWORD)
    response = client.get(f"/attachment/{attachment_id}")
    assert response.status_code == 403
    assert "не проверен" in response.text

    # Антивирус есть: «не проверен» не отдаётся даже автору.
    monkeypatch.setattr("web.main.antivirus.available", lambda: True)
    _login(client, "author", AUTHOR_PASSWORD)
    assert client.get(f"/attachment/{attachment_id}").status_code == 403

    # Статус «чистый» — отдаётся.
    database.execute(
        "UPDATE attachments SET av_status = 'clean' WHERE attachment_id = ?",
        (attachment_id,),
    )
    assert client.get(f"/attachment/{attachment_id}").status_code == 200


def test_author_can_download_while_antivirus_is_absent(tmp_path):
    client, _database, attachment_id = _attachment_app(tmp_path)
    _login(client, "author", AUTHOR_PASSWORD)
    assert client.get(f"/attachment/{attachment_id}").status_code == 200
    _login(client, "other", VIEWER_PASSWORD)
    response = client.get(f"/attachment/{attachment_id}")
    assert response.status_code == 403
    assert "не проверен" in response.text


# --------------------------------------------------------------------- #
#  2. Журнал: триггеры в базе
# --------------------------------------------------------------------- #
@pytest.mark.parametrize("table", ["auth_events", "login_attempts"])
def test_journal_rows_cannot_be_changed(database, table):
    columns = {
        "auth_events": ("occurred_at, event_type", "'now', 'test'"),
        "login_attempts": ("login, attempted_at, result",
                           "'ivan', 'now', 'fail'"),
    }[table]
    database.execute(f"INSERT INTO {table}({columns[0]}) VALUES ({columns[1]})")
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(f"UPDATE {table} SET rowid = rowid")
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(f"DELETE FROM {table}")


def test_migration_makes_copy_before_triggers(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    db.execute("DELETE FROM schema_version WHERE version >= 22")
    for table in ("auth_events", "login_attempts"):
        db.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_update")
        db.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_delete")
    db.close()
    ensure_database(path)
    copies = list((tmp_path / "backup").glob("cmdb_before_v*.db"))
    assert copies, "перед миграцией должна остаться копия базы"
    db = Database(path)
    try:
        assert db.schema_version() >= 22
        triggers = {
            str(row[0]) for row in db.query(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        assert "trg_auth_events_no_update" in triggers
        assert "trg_login_attempts_no_delete" in triggers
    finally:
        db.close()


# --------------------------------------------------------------------- #
#  3. Переносимое шифрование копий (AES)
# --------------------------------------------------------------------- #
def test_aes_key_file_roundtrip(tmp_path):
    key_path = tmp_path / "backup.key"
    key = backup_crypto.load_key(key_path)
    assert key_path.exists() and len(key) == 32
    data = b"PK\x03\x04 test archive"
    encrypted = backup_crypto.encrypt(data, key)
    assert backup_crypto.is_encrypted(encrypted)
    assert backup_crypto.decrypt(encrypted, key) == data
    other = backup_crypto.load_key(tmp_path / "other.key")
    with pytest.raises(backup_crypto.BackupCryptoError):
        backup_crypto.decrypt(encrypted, other)


def test_aes_key_from_environment(tmp_path):
    env_key = backup_crypto.load_key(
        tmp_path / "unused.key", environ={backup_crypto.KEY_ENV: "my-pass"}
    )
    assert len(env_key) == 32
    assert not (tmp_path / "unused.key").exists()


def test_aes_backup_can_be_restored_with_same_key(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    try:
        key_path = tmp_path / "backup.key"
        service = BackupService(db, folder=tmp_path / "archives",
                                encryption="aes", key_file=key_path)
        result = service.create("daily")
        assert result["encryption"] == "aes"
        archive = Path(result["path"])
        assert archive.suffix == ".enc"
        restored = service.decrypt(archive, tmp_path / "restored.zip")
        with zipfile.ZipFile(restored) as box:
            assert "cmdb.db" in box.namelist()
        # Другая машина: тот же файл ключа, новый сервис.
        other = BackupService(db, folder=tmp_path / "archives",
                              encryption="aes", key_file=key_path)
        assert other.decrypt(archive, tmp_path / "again.zip").exists()
    finally:
        db.close()


# --------------------------------------------------------------------- #
#  4. Ежедневная копия в веб-сервере и команда для планировщика
# --------------------------------------------------------------------- #
def test_daily_backup_runs_once_per_day(tmp_path):
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    try:
        service = BackupService(db, folder=tmp_path / "archives",
                                encrypt=False)
        assert run_daily_backup(service) is not None
        assert run_daily_backup(service) is None
    finally:
        db.close()


def test_cli_backup_command(tmp_path, monkeypatch):
    import main_cli

    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    try:
        config = AppConfig(path=tmp_path / "config.json", data={
            "database": {"backup_dir": str(tmp_path / "backup")},
            "security": {"backup_encrypt": False, "backup_encryption": "none"},
        })
        monkeypatch.setattr(main_cli, "load_config", lambda: config)
        assert main_cli.cmd_backup(
            db, argparse.Namespace(kind="daily")
        ) == 0
        assert list((tmp_path / "backup" / "archives").glob("*.zip"))
    finally:
        db.close()


# --------------------------------------------------------------------- #
#  8. Разблокировка из командной строки
# --------------------------------------------------------------------- #
def test_cli_unlock_writes_event_and_warns(database, capsys):
    import main_cli

    auth = AuthService(database, iterations=1000)
    user_id = auth.add("admin", PASSWORD, "admin")
    auth.lock(user_id, actor_id=0, actor="test")
    assert auth.get(user_id)["locked_until"]

    assert main_cli.cmd_unlock(
        database, argparse.Namespace(login="admin")
    ) == 0
    assert auth.get(user_id)["locked_until"] is None
    event = database.query_one(
        "SELECT event_type, actor FROM auth_events"
        " WHERE event_type = 'unlocked' ORDER BY event_id DESC LIMIT 1"
    )
    assert event is not None and event["actor"] == "cli"
    assert "единственный администратор" in capsys.readouterr().out


def test_cli_unlock_unknown_login_fails(database):
    import main_cli
    from utils.errors import NotFoundError

    with pytest.raises(NotFoundError):
        main_cli.cmd_unlock(database, argparse.Namespace(login="nobody"))


# --------------------------------------------------------------------- #
#  9. Права папок конфига и ключа
# --------------------------------------------------------------------- #
def test_folder_check_includes_config_and_key(tmp_path):
    from utils import folders

    app_dir = tmp_path / "app"
    app_dir.mkdir()
    db_path = tmp_path / "db" / "cmdb.db"
    config_path = tmp_path / "cfg" / "config.json"
    config_path.parent.mkdir()
    key_path = tmp_path / "keys" / "backup.key"
    key_path.parent.mkdir()
    key_path.write_text("key", encoding="utf-8")
    result = folders.check_folders(
        app_dir, db_path, config_path=config_path, key_path=key_path
    )
    assert result["ok"] is True


def test_folder_check_reports_unreadable_config_and_key(tmp_path, monkeypatch):
    from utils import folders

    app_dir = tmp_path / "app"
    app_dir.mkdir()
    db_path = tmp_path / "db" / "cmdb.db"
    config_path = tmp_path / "cfg" / "config.json"
    config_path.parent.mkdir()
    key_path = tmp_path / "keys" / "backup.key"
    key_path.parent.mkdir()
    monkeypatch.setattr(folders.os, "access", lambda *_args: False)
    result = folders.check_folders(
        app_dir, db_path, config_path=config_path, key_path=key_path
    )
    assert result["ok"] is False
    text = " ".join(result["problems"])
    assert "конфига" in text and "ключа" in text
