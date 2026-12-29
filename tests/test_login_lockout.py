"""Блокировка при подборе пароля.

5 неудач подряд — блокировка на 15 минут, отзыв сеансов, запись в журнал.
Разблокировка — по времени или кнопкой администратора. Себя блокировать
нельзя: иначе систему не открыть никому.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import pytest

from services.auth_service import (
    LOCK_MINUTES,
    MAX_FAILED_ATTEMPTS,
    AuthService,
)
from services.web_sessions import WebSessionService
from utils.errors import ConflictError

PASSWORD = "Str-" + secrets.token_hex(8) + "!aA1"
SECRET = secrets.token_urlsafe(32)


def _service(database) -> AuthService:
    return AuthService(database, iterations=1000)


def _add(auth: AuthService, login: str = "petr") -> int:
    return auth.add(login, PASSWORD, "editor")


def test_five_failures_lock_account(database):
    auth = _service(database)
    _add(auth)
    for _ in range(MAX_FAILED_ATTEMPTS):
        assert auth.authenticate("petr", "wrong-pass-1") is None
    row = auth.row_of("petr")
    assert auth.is_locked(row) is True
    # Даже верный пароль не пускает, пока блокировка действует.
    assert auth.authenticate("petr", PASSWORD) is None
    events = [item["event_type"] for item in auth.events.list(limit=50)]
    assert "locked" in events
    assert events.count("login_failed") >= MAX_FAILED_ATTEMPTS


def test_lock_expires_by_time(database):
    auth = _service(database)
    _add(auth)
    for _ in range(MAX_FAILED_ATTEMPTS):
        auth.authenticate("petr", "wrong-pass-1")
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    database.execute("UPDATE app_users SET locked_until = ? WHERE login = 'petr'",
                     (past,))
    assert auth.authenticate("petr", PASSWORD) is not None


def test_manual_unlock(database):
    auth = _service(database)
    user_id = _add(auth)
    auth.lock(user_id, actor="admin")
    assert auth.is_locked(auth.row_of("petr")) is True
    auth.unlock(user_id, actor="admin")
    assert auth.is_locked(auth.row_of("petr")) is False
    assert auth.authenticate("petr", PASSWORD) is not None
    events = [item["event_type"] for item in auth.events.list(limit=50)]
    assert "unlocked" in events


def test_lock_revokes_sessions(database):
    """При блокировке все сеансы учётной записи отзываются."""
    sessions = WebSessionService(database, SECRET)
    auth = AuthService(database, iterations=1000,
                       revoke_sessions=sessions.revoke_login)
    _add(auth)
    token, _row = sessions.create("petr", role="editor")
    assert sessions.get(token) is not None
    for _ in range(MAX_FAILED_ATTEMPTS):
        auth.authenticate("petr", "wrong-pass-1")
    assert sessions.get(token) is None


def test_admin_cannot_lock_self(database):
    auth = _service(database)
    user_id = auth.add("chief", PASSWORD, "admin")
    with pytest.raises(ConflictError):
        auth.lock(user_id, actor_id=user_id, actor="chief")
    assert auth.is_locked(auth.row_of("chief")) is False


def test_failed_count_resets_after_success(database):
    auth = _service(database)
    _add(auth)
    for _ in range(MAX_FAILED_ATTEMPTS - 1):
        auth.authenticate("petr", "wrong-pass-1")
    assert auth.authenticate("petr", PASSWORD) is not None
    assert int(auth.row_of("petr")["failed_count"]) == 0
    # После удачного входа счёт начинается заново: блокировки нет.
    for _ in range(MAX_FAILED_ATTEMPTS - 1):
        auth.authenticate("petr", "wrong-pass-1")
    assert auth.is_locked(auth.row_of("petr")) is False


def test_attempts_are_logged_with_address(database):
    auth = _service(database)
    _add(auth)
    auth.authenticate("petr", "wrong-pass-1", address="10.0.0.5")
    rows = auth.attempts.recent(limit=5)
    assert rows and rows[0]["address"] == "10.0.0.5"
    assert rows[0]["result"] == "fail"
    assert LOCK_MINUTES == 15
