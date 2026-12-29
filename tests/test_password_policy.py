"""Парольная политика: правила, повтор, первый вход и обновление хеша.

Требования ИБ: 12 символов, регистры, цифры, спецсимволы, запрет логина и
частых паролей, запрет последних трёх паролей, обязательная смена при первом
входе, подъём числа повторов без сброса паролей.
"""
from __future__ import annotations

import secrets

import pytest

from services import password_policy as policy
from services.auth_service import (
    ITERATIONS,
    LEGACY_ITERATIONS,
    AuthService,
    check_password,
    hash_password,
)
from utils.errors import ValidationError

GOOD = "Str-" + secrets.token_hex(8) + "!aA1"
SECOND = "Sec-" + secrets.token_hex(8) + "!aA1"
THIRD = "Thi-" + secrets.token_hex(8) + "!aA1"
FOURTH = "Fou-" + secrets.token_hex(8) + "!aA1"
IVAN_BAD = "Ivan-" + secrets.token_hex(4) + "!aA1"
PETROV_BAD = "Petrov-" + secrets.token_hex(4) + "!aA1"


def test_good_password_passes():
    assert policy.errors(GOOD, "ivan") == []
    assert policy.validate(GOOD, "ivan") == GOOD


@pytest.mark.parametrize(
    "password, expected",
    [
        ("Short-1!", "короче"),
        ("alllowercase-2026!", "прописная"),
        ("ALLUPPERCASE-2026!", "строчная"),
        ("NoDigits-Pass!", "цифра"),
        ("NoSpecial2026Pass", "спецсимвол"),
        ("ivan", "логин"),
        ("password123", "частых"),
    ],
)
def test_rules_are_reported(password, expected):
    problems = " ".join(policy.errors(password, "ivan"))
    assert expected in problems


def test_password_with_login_part_is_rejected():
    """Пароль не содержит логин и его части."""
    assert any("логин" in item for item in policy.errors(IVAN_BAD, "ivan"))
    assert any("логин" in item for item in policy.errors(PETROV_BAD,
                                                         "petrov.a"))


def test_validate_raises():
    with pytest.raises(ValidationError):
        policy.validate("short", "ivan")


def test_expiry_and_warning():
    from utils.timeutil import now_utc
    from datetime import datetime, timedelta, timezone

    fresh = now_utc()
    assert policy.is_expired(fresh) is False
    assert policy.days_left(fresh) >= policy.PASSWORD_LIFETIME_DAYS - 1
    old = (datetime.now(timezone.utc) - timedelta(days=179)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    assert policy.needs_warning(old) is True
    expired = (datetime.now(timezone.utc) - timedelta(days=200)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    assert policy.is_expired(expired) is True


def test_first_login_requires_change(database):
    """Учётная запись с must_change_password требует смены при первом входе."""
    auth = AuthService(database, iterations=1000)
    auth.add("ivan", GOOD, "editor", must_change_password=True)
    user = auth.authenticate("ivan", GOOD)
    assert user is not None
    assert auth.password_state(user)["must_change_password"] is True
    new_password = "New-" + secrets.token_hex(8) + "!aA1"
    auth.change_own_password("ivan", GOOD, new_password, force=True)
    assert auth.authenticate("ivan", GOOD) is None
    user = auth.authenticate("ivan", new_password)
    assert user is not None
    assert auth.password_state(user)["must_change_password"] is False


def test_last_three_passwords_are_forbidden(database):
    """Повтор последних трёх паролей запрещён."""
    auth = AuthService(database, iterations=1000)
    auth.add("ivan", GOOD, "editor")
    auth.change_own_password("ivan", GOOD, SECOND, force=True)
    auth.change_own_password("ivan", SECOND, THIRD, force=True)
    with pytest.raises(ValidationError):
        auth.change_own_password("ivan", THIRD, GOOD, force=True)
    # Совсем новый пароль подходит.
    auth.change_own_password("ivan", THIRD, FOURTH, force=True)


def test_change_is_limited_to_once_a_day(database):
    """Смена не чаще раза в сутки, кроме принудительной."""
    auth = AuthService(database, iterations=1000)
    auth.add("ivan", GOOD, "editor")
    auth.change_own_password("ivan", GOOD, SECOND)
    with pytest.raises(ValidationError):
        auth.change_own_password("ivan", SECOND, THIRD)


def test_rehash_from_legacy_iterations(database):
    """Старый хеш 120 000 проверяется и заменяется новым числом повторов."""
    auth = AuthService(database, iterations=200_000)
    digest, salt = hash_password(GOOD, iterations=LEGACY_ITERATIONS)
    auth.add("ivan", GOOD, "editor")
    database.execute(
        "UPDATE app_users SET password_hash = ?, password_salt = ?,"
        " password_iterations = ? WHERE login = 'ivan'",
        (digest, salt, LEGACY_ITERATIONS),
    )
    user = auth.authenticate("ivan", GOOD)
    assert user is not None
    row = auth.row_of("ivan")
    assert int(row["password_iterations"]) == 200_000
    assert check_password(GOOD, str(row["password_salt"]),
                          str(row["password_hash"]), 200_000)
    assert ITERATIONS >= 600_000


def test_password_is_not_stored_as_text(database):
    """В записи только хеш и соль, не сам пароль."""
    auth = AuthService(database, iterations=1000)
    auth.add("ivan", GOOD, "editor")
    row = auth.row_of("ivan")
    assert GOOD not in str(row["password_hash"])
    assert row["password_salt"] and len(str(row["password_salt"])) >= 32
