"""
Парольная политика: правила проверяются на сервере, а не в форме.

Правила одинаковы для программы и веб-версии, потому что живут в сервисе, а
не в интерфейсе. Список частых паролей лежит в репозитории
(`assets/common_passwords.txt`): проверка не ходит в интернет.

Правила (требования ИБ):
  * не меньше 12 символов;
  * строчная и прописная буквы, цифра, спецсимвол;
  * пароль не равен логину и не содержит его частей;
  * пароль не из списка частых;
  * срок действия 180 дней, предупреждение за 14 дней.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from utils.errors import ValidationError
from utils.timeutil import parse_iso

#: Минимальная длина пароля.
MIN_LENGTH = 12
#: Максимальная длина: длинный пароль не должен замедлять вход бесконечно.
MAX_LENGTH = 128
#: Сколько дней действует пароль.
PASSWORD_LIFETIME_DAYS = 180
#: За сколько дней до конца срока показывать предупреждение.
PASSWORD_WARN_DAYS = 14
#: Сколько последних паролей нельзя повторять.
HISTORY_DEPTH = 3
#: Смена пароля не чаще раза в сутки (принудительная смена — можно).
MIN_CHANGE_INTERVAL_HOURS = 24

_SPECIAL = re.compile(r"[^0-9A-Za-zА-Яа-яЁё]")
_LOWER = re.compile(r"[a-zа-яё]")
_UPPER = re.compile(r"[A-ZА-ЯЁ]")
_DIGIT = re.compile(r"[0-9]")

_COMMON_CACHE: set[str] | None = None


def _common_path() -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "common_passwords.txt"


def common_passwords() -> set[str]:
    """Список частых паролей в нижнем регистре (читается один раз)."""
    global _COMMON_CACHE
    if _COMMON_CACHE is None:
        values: set[str] = set()
        try:
            text = _common_path().read_text(encoding="utf-8")
        except OSError:
            text = ""
        for line in text.splitlines():
            item = line.strip().lower()
            if item and not item.startswith("#"):
                values.add(item)
        _COMMON_CACHE = values
    return _COMMON_CACHE


def _login_parts(login: str) -> list[str]:
    """Части логина: сам логин и куски длиной от 3 символов."""
    text = str(login or "").strip().lower()
    if not text:
        return []
    parts = {text}
    for piece in re.split(r"[^0-9a-zа-яё]+", text):
        if len(piece) >= 3:
            parts.add(piece)
    return sorted(parts, key=len, reverse=True)


def errors(password: str, login: str = "") -> list[str]:
    """Все нарушения правил: пустой список — пароль подходит."""
    text = str(password or "")
    problems: list[str] = []
    if len(text) < MIN_LENGTH:
        problems.append(f"Пароль короче {MIN_LENGTH} символов")
    if len(text) > MAX_LENGTH:
        problems.append(f"Пароль длиннее {MAX_LENGTH} символов")
    if not _LOWER.search(text):
        problems.append("Нужна строчная буква")
    if not _UPPER.search(text):
        problems.append("Нужна прописная буква")
    if not _DIGIT.search(text):
        problems.append("Нужна цифра")
    if not _SPECIAL.search(text):
        problems.append("Нужен спецсимвол: например ! @ # $ %")
    lowered = text.lower()
    for part in _login_parts(login):
        if part == lowered:
            problems.append("Пароль совпадает с логином")
            break
        if len(part) >= 3 and part in lowered:
            problems.append("Пароль содержит логин или его часть")
            break
    if lowered in common_passwords():
        problems.append("Такой пароль есть в списке частых: выберите другой")
    return problems


def validate(password: str, login: str = "") -> str:
    """Проверяет пароль и возвращает его. Нарушение — ValidationError."""
    problems = errors(password, login)
    if problems:
        raise ValidationError("password", "; ".join(problems) + ".")
    return str(password)


def expires_at(changed_at: str) -> datetime | None:
    """Когда пароль перестанет действовать (None — дата неизвестна)."""
    try:
        moment = parse_iso(changed_at)
    except (ValueError, TypeError):
        return None
    return moment + timedelta(days=PASSWORD_LIFETIME_DAYS)


def is_expired(changed_at: str) -> bool:
    """Просрочен ли пароль (неизвестная дата — не просрочен)."""
    limit = expires_at(changed_at)
    if limit is None:
        return False
    return limit <= datetime.now(timezone.utc)


def days_left(changed_at: str) -> int | None:
    """Сколько дней осталось до конца срока (None — дата неизвестна)."""
    limit = expires_at(changed_at)
    if limit is None:
        return None
    return int((limit - datetime.now(timezone.utc)).total_seconds() // 86400)


def needs_warning(changed_at: str) -> bool:
    """Пора предупредить о скорой смене пароля."""
    left = days_left(changed_at)
    return left is not None and 0 <= left <= PASSWORD_WARN_DAYS


def too_soon(changed_at: str) -> bool:
    """Пароль меняли меньше суток назад."""
    try:
        moment = parse_iso(changed_at)
    except (ValueError, TypeError):
        return False
    return datetime.now(timezone.utc) - moment < timedelta(
        hours=MIN_CHANGE_INTERVAL_HOURS
    )


__all__ = [
    "HISTORY_DEPTH",
    "MAX_LENGTH",
    "MIN_CHANGE_INTERVAL_HOURS",
    "MIN_LENGTH",
    "PASSWORD_LIFETIME_DAYS",
    "PASSWORD_WARN_DAYS",
    "common_passwords",
    "days_left",
    "errors",
    "expires_at",
    "is_expired",
    "needs_warning",
    "too_soon",
    "validate",
]
