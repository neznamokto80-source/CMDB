"""Тесты 3.26.1: секреты из окружения и запрет входа без пароля.

Проверяются негативные сценарии: пустой пароль администратора, создание
первой учётной записи без CMDB_ADMIN_PASSWORD и приоритет ключей из
окружения над config.json и файлом ключа.
"""
from __future__ import annotations

import logging
import secrets

import pytest

from services.auth_service import AuthService, check_password
from utils import backup_crypto
from web.security import SecurityConfigError, load_settings


class _Config:
    """Минимальный конфиг с разделами web и security."""

    def __init__(self, web: dict | None = None):
        self._web = web or {}

    def section(self, name: str) -> dict:
        if name == "web":
            return dict(self._web)
        if name == "security":
            return {}
        return {}


def _auth(database) -> AuthService:
    return AuthService(database, iterations=1000)


def test_empty_password_hash_never_authenticates(database):
    """Старая запись с пустым хешем не пускает с пустым паролем."""
    assert check_password("", "", "") is False
    database.execute(
        "INSERT INTO app_users(login, role, password_hash, password_salt,"
        " is_active, created_at, must_change_password, password_algo,"
        " password_iterations)"
        " VALUES ('admin', 'admin', '', '', 1, '2026-01-01T00:00:00Z', 1,"
        " 'pbkdf2_sha256', 0)"
    )
    auth = _auth(database)
    assert auth.authenticate("admin", "") is None
    assert auth.authenticate("admin", "any-password") is None


def test_bootstrap_without_password_creates_empty_admin(database, monkeypatch):
    """Без CMDB_ADMIN_PASSWORD первая запись создаётся с пустым паролем."""
    monkeypatch.delenv("CMDB_ADMIN_PASSWORD", raising=False)
    auth = _auth(database)
    assert auth.ensure_bootstrap() is True
    assert auth.ensure_bootstrap() is False
    assert auth.count_users() == 1
    row = auth.row_of("admin")
    assert row is not None
    assert row["password_hash"] == ""
    assert row["must_change_password"] == 1
    user = auth.authenticate("admin", "")
    assert user is not None
    assert auth.password_state(user)["must_change_password"] is True
    assert auth.authenticate("admin", "not-the-empty-password") is None
    new_password = "New-" + secrets.token_hex(8) + "!aA1"
    auth.change_own_password("admin", "", new_password, force=True)
    assert auth.authenticate("admin", "") is None
    assert auth.authenticate("admin", new_password) is not None


def test_bootstrap_with_password_requires_change(database, monkeypatch):
    """С CMDB_ADMIN_PASSWORD админ создаётся и обязан сменить пароль."""
    password = "Adm-" + secrets.token_urlsafe(18)
    monkeypatch.setenv("CMDB_ADMIN_PASSWORD", password)
    auth = _auth(database)
    assert auth.ensure_bootstrap() is True
    assert auth.ensure_bootstrap() is False

    user = auth.authenticate("admin", password)
    assert user is not None
    assert auth.password_state(user)["must_change_password"] is True
    assert auth.authenticate("admin", "") is None
    assert auth.authenticate("admin", "wrong-password") is None

    new_password = "New-" + secrets.token_hex(8) + "!aA1"
    auth.change_own_password("admin", password, new_password, force=True)
    user = auth.authenticate("admin", new_password)
    assert user is not None
    assert auth.password_state(user)["must_change_password"] is False
    assert auth.authenticate("admin", password) is None


def test_add_rejects_empty_password(database):
    """Новую учётную запись нельзя создать с пустым паролем."""
    auth = _auth(database)
    with pytest.raises(Exception) as info:
        auth.add("ivan", "", "editor")
    assert "парол" in str(info.value).lower()
    assert auth.count_users() == 0


def test_web_secret_from_env_has_priority(caplog):
    """CMDB_WEB_SECRET важнее web.secret из config.json."""
    env_secret = secrets.token_urlsafe(32)
    config_secret = secrets.token_urlsafe(32)
    cfg = _Config({"secret": config_secret})
    with caplog.at_level(logging.WARNING, logger="web.security"):
        settings = load_settings(cfg, environ={"CMDB_WEB_SECRET": env_secret})
    assert settings.secret == env_secret
    assert "CMDB_WEB_SECRET не задана" not in caplog.text


def test_web_secret_fallback_logs_warning(caplog):
    """Без переменной ключ читается из config.json с предупреждением."""
    config_secret = secrets.token_urlsafe(32)
    cfg = _Config({"secret": config_secret})
    with caplog.at_level(logging.WARNING, logger="web.security"):
        settings = load_settings(cfg, environ={})
    assert settings.secret == config_secret
    assert "CMDB_WEB_SECRET" in caplog.text
    assert config_secret not in caplog.text


def test_web_secret_missing_still_rejected():
    with pytest.raises(SecurityConfigError):
        load_settings(_Config({}), environ={})


def test_server_secret_key_uses_env_and_warns_on_config(tmp_path, monkeypatch,
                                                        caplog):
    """WebServerController: окружение важнее config.json."""
    from web.server import WebServerController

    env_secret = secrets.token_urlsafe(32)
    config_secret = secrets.token_urlsafe(32)
    config_path = tmp_path / "config.json"
    config_path.write_text(
        '{"web": {"secret": "' + config_secret + '"}}', encoding="utf-8"
    )

    from utils.config import load_config

    monkeypatch.setattr(
        "web.server.load_config",
        lambda: load_config(config_path),
    )
    controller = WebServerController(root=tmp_path,
                                     db_path=tmp_path / "cmdb.db")

    monkeypatch.setenv("CMDB_WEB_SECRET", env_secret)
    assert controller.secret_key() == env_secret

    monkeypatch.delenv("CMDB_WEB_SECRET", raising=False)
    with caplog.at_level(logging.WARNING, logger="web.server"):
        assert controller.secret_key() == config_secret
    assert "CMDB_WEB_SECRET" in caplog.text


def test_backup_key_from_env_has_priority(tmp_path, caplog):
    """CMDB_BACKUP_KEY важнее файла backup.key."""
    key_path = tmp_path / "backup.key"
    old_key = secrets.token_bytes(32)
    import base64

    key_path.write_text(base64.b64encode(old_key).decode("ascii") + "\n",
                        encoding="utf-8")
    env_value = "Env-" + secrets.token_urlsafe(24)
    with caplog.at_level(logging.WARNING, logger="utils.backup_crypto"):
        key = backup_crypto.load_key(key_path,
                                     environ={backup_crypto.KEY_ENV: env_value})
    assert key == backup_crypto._decode_key(env_value)
    assert key != old_key
    assert "CMDB_BACKUP_KEY" not in caplog.text


def test_backup_key_fallback_logs_warning(tmp_path, caplog):
    """Без переменной ключ копий читается из файла с предупреждением."""
    key_path = tmp_path / "backup.key"
    saved_key = secrets.token_bytes(32)
    import base64

    key_path.write_text(base64.b64encode(saved_key).decode("ascii") + "\n",
                        encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="utils.backup_crypto"):
        key = backup_crypto.load_key(key_path, environ={})
    assert key == saved_key
    assert "CMDB_BACKUP_KEY" in caplog.text
    assert saved_key.hex() not in caplog.text
