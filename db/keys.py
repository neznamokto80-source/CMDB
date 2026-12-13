"""
Поиск номера записи по текстовому ключу.

Связи и журналы хранят номера: устройства (`device_id`), пользователя
(`user_id`) и рабочего места (`workplace_id`). Формы и файлы работают с
привычными номерами и логинами, поэтому на входе записи их надо перевести
в номер.
"""
from __future__ import annotations

import sqlite3

from utils.errors import ValidationError

__all__ = ["device_id", "user_id", "workplace_id"]


def device_id(
    conn: sqlite3.Connection, equipment_type: str, equipment_no: str,
    required: bool = True,
) -> int | None:
    """Номер устройства по виду и инвентарному номеру."""
    row = conn.execute(
        "SELECT d.device_id FROM devices_data d"
        " JOIN attr_inv_no v ON v.id = d.inventory_no_attr_id"
        " WHERE v.value_text = ? AND d.device_type = ? AND d.valid_to IS NULL",
        ((equipment_no or "").strip().upper(), equipment_type),
    ).fetchone()
    if row is not None:
        return int(row[0])
    if required:
        raise ValidationError(
            "equipment_no", f"Устройство «{equipment_no}» не найдено"
        )
    return None


def user_id(
    conn: sqlite3.Connection, login: str, required: bool = True
) -> int | None:
    """Номер пользователя по логину."""
    row = conn.execute(
        "SELECT u.user_id FROM users_data u"
        " JOIN attr_login v ON v.id = u.login_attr_id"
        " WHERE v.value_text = ? AND u.valid_to IS NULL",
        ((login or "").strip().lower(),),
    ).fetchone()
    if row is not None:
        return int(row[0])
    if required:
        raise ValidationError("user_login", f"Пользователь «{login}» не найден")
    return None


def workplace_id(
    conn: sqlite3.Connection, code: str, required: bool = True
) -> int | None:
    """Номер рабочего места по коду."""
    row = conn.execute(
        "SELECT w.workplace_id FROM workplaces_data w"
        " JOIN attr_workplace_code v ON v.id = w.code_attr_id"
        " WHERE v.value_text = ? AND w.valid_to IS NULL",
        ((code or "").strip().upper(),),
    ).fetchone()
    if row is not None:
        return int(row[0])
    if required:
        raise ValidationError("workplace_code", f"Рабочее место «{code}» не найдено")
    return None
