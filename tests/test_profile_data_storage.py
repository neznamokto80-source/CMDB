"""Тесты хранения данных в профиле пользователя и переноса старых данных."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path


from utils import paths, secrets_store
from db.connection import app_version_newer, stored_app_version


def test_user_data_dir_windows(monkeypatch, tmp_path):
    monkeypatch.delenv("CMDB_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert paths.user_data_dir() == tmp_path / "Local" / "CMDB"


def test_user_data_dir_linux_xdg(monkeypatch, tmp_path):
    monkeypatch.delenv("CMDB_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert paths.user_data_dir() == tmp_path / "xdg" / "CMDB"


def test_user_data_dir_linux_default(monkeypatch, tmp_path):
    monkeypatch.delenv("CMDB_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert paths.user_data_dir() == tmp_path / ".local" / "share" / "CMDB"


def test_data_dir_is_profile(monkeypatch, tmp_path):
    monkeypatch.delenv("CMDB_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert paths.data_dir() == paths.user_data_dir()


def test_migration_copies_and_backs_up(tmp_path):
    old = tmp_path / "old"
    new = tmp_path / "new"
    (old / "data").mkdir(parents=True)
    (old / "config.json").write_text("{}", encoding="utf-8")
    db = old / "data" / "cmdb.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE t(x);")
    conn.commit()
    conn.close()

    backup_dir = paths.migrate_legacy_data(old, new)
    assert (new / "config.json").exists()
    assert (new / "data" / "cmdb.db").exists()
    assert backup_dir.exists()
    assert any(backup_dir.glob("cmdb.pre-migration-*.db"))
    # old files remain
    assert (old / "data" / "cmdb.db").exists()


def test_has_profile_and_legacy_data(tmp_path):
    old = tmp_path / "old"
    new = tmp_path / "new"
    (old / "data").mkdir(parents=True)
    (old / "data" / "cmdb.db").write_text("x", encoding="utf-8")
    assert paths.has_legacy_data(old)
    assert not paths.has_profile_data(new)
    new.mkdir(parents=True, exist_ok=True)
    (new / "config.json").write_text("{}", encoding="utf-8")
    assert paths.has_profile_data(new)
    assert paths.has_legacy_data(old)


def test_undecryptable_password_ref_returns_empty():
    # Повреждённая/чужая dpapi-ссылка не должна давать пароль.
    assert secrets_store.read_password_ref("dpapi:!!!") == ""


def test_app_version_newer():
    assert app_version_newer("3.19.0", "3.18.1") is True
    assert app_version_newer("3.18.1", "3.18.1") is False
    assert app_version_newer("3.17.0", "3.18.1") is False


def test_stored_app_version_reads_latest(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL, app_version TEXT)")
    conn.execute("INSERT INTO schema_version(version, app_version) VALUES (1, '3.17.0')")
    conn.execute("INSERT INTO schema_version(version, app_version) VALUES (2, '3.19.0')")
    conn.commit()
    assert stored_app_version(conn) == "3.19.0"
    conn.close()
