"""
Валидаторы предметной области.

Каждый валидатор либо возвращает нормализованное значение, либо бросает
ValidationError(field, message) — UI подсвечивает поле, сервис откатывает
транзакцию. Проверки уникальности работают по актуальным версиям:
историчные строки не мешают повторно использовать код или номер.
"""
from __future__ import annotations

import ipaddress
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from utils.errors import ValidationError
from utils.timeutil import parse_iso, to_utc_iso

# Статусы записей и их подписи в интерфейсе.
STATUSES = ("active", "repair", "storage", "written_off")
STATUS_LABELS = {
    "active": "Активен",
    "repair": "В ремонте",
    "storage": "На складе",
    "written_off": "Списан",
}

# Типы оборудования, таблицы и подписи.
EQUIPMENT_TYPES = ("pc", "laptop", "printer", "monitor", "phone")
EQUIPMENT_LABELS = {
    "pc": "ПК",
    "laptop": "Ноутбук",
    "printer": "Принтер",
    "monitor": "Монитор",
    "phone": "Телефон",
}
EQUIPMENT_TABLES = {
    "pc": "computers",
    "laptop": "laptops",
    "printer": "printers",
    "monitor": "monitors",
    "phone": "phones",
}

# Связь «пользователь — техника»: роль пользователя.
RELATIONS = ("owner", "shared", "responsible")
RELATION_LABELS = {
    "owner": "Основной",
    "shared": "Совместный доступ",
    "responsible": "Ответственный",
}

# Код РМ: 2–32 символа, заглавные буквы, цифры, дефис.
_CODE_RE = re.compile(r"^[А-ЯЁA-Z0-9\-]{2,32}$")
_CODE_LENIENT_RE = re.compile(r"^[А-ЯЁA-Z0-9._/\-]{2,64}$")
# Инвентарный номер: 3–32 символа.
_INV_RE = re.compile(r"^[A-Z0-9\-]{3,32}$")
_INV_LENIENT_RE = re.compile(r"^[A-Z0-9._/\-]{3,64}$")
# Логин пользователя: латиница, цифры, точка, дефис, подчёркивание.
_LOGIN_RE = re.compile(r"^[a-z0-9._\-]{2,32}$")
# ФИО: буквы, пробел, дефис, точка.
_FIO_RE = re.compile(r"^[А-ЯЁа-яёA-Za-z][А-ЯЁа-яёA-Za-z \-.]*$")
# MAC: шесть групп по две шестнадцатеричные цифры.
_MAC_RE = re.compile(r"^([0-9A-F]{2}[:-]){5}[0-9A-F]{2}$")
# Телефон: цифры и разделители, не меньше пяти цифр.
_PHONE_RE = re.compile(r"^[0-9+()\- ]{5,24}$")
# Простая проверка электронной почты.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-zА-Яа-я]{2,}$")
# IMEI: 15 цифр.
_IMEI_RE = re.compile(r"^[0-9]{15}$")

FUTURE_TOLERANCE = timedelta(minutes=5)


# --------------------------------------------------------------------------- #
#  Коды, номера, логины
# --------------------------------------------------------------------------- #
def validate_workplace_code(value: str, lenient: bool = False) -> str:
    """Код рабочего места: непустой, заглавный, по маске из ТЗ."""
    text = (value or "").strip().upper()
    if not text:
        raise ValidationError("code", "Код РМ обязателен")
    pattern = _CODE_LENIENT_RE if lenient else _CODE_RE
    if not pattern.match(text):
        raise ValidationError(
            "code",
            "Код РМ: 2–32 символа, заглавные буквы, цифры и дефис"
            + (", допускаются точка и косая черта" if lenient else ""),
        )
    return text


def validate_inventory_no(value: str, lenient: bool = False) -> str:
    """Инвентарный номер техники: непустой, заглавный, по маске из ТЗ."""
    text = (value or "").strip().upper()
    if not text:
        raise ValidationError("inventory_no", "Инвентарный номер обязателен")
    pattern = _INV_LENIENT_RE if lenient else _INV_RE
    if not pattern.match(text):
        raise ValidationError(
            "inventory_no",
            "Инвентарный номер: 3–32 символа, заглавные латинские буквы, цифры и дефис"
            + (", допускаются точка и косая черта" if lenient else ""),
        )
    return text


def validate_login(value: str) -> str:
    """Логин пользователя: нижний регистр, латиница, цифры, . - _"""
    text = (value or "").strip().lower()
    if not text:
        raise ValidationError("login", "Логин обязателен")
    if not _LOGIN_RE.match(text):
        raise ValidationError(
            "login", "Логин: 2–32 символа — латинские буквы, цифры, точка, дефис, подчёркивание"
        )
    return text


def validate_fio(value: str, field: str = "fio") -> str | None:
    """ФИО сотрудника: 2–100 символов, буквы, пробел, дефис, точка."""
    text = (value or "").strip()
    if not text:
        return None
    if not 2 <= len(text) <= 100:
        raise ValidationError(field, "ФИО: от 2 до 100 символов")
    if not _FIO_RE.match(text):
        raise ValidationError(
            field, "ФИО может содержать только буквы, пробел, дефис и точку"
        )
    return text


def validate_text(value: str, field: str, label: str, max_len: int = 200,
                  required: bool = False) -> str | None:
    """Произвольный текст с ограничением длины."""
    text = (value or "").strip()
    if not text:
        if required:
            raise ValidationError(field, f"{label}: поле обязательно")
        return None
    if len(text) > max_len:
        raise ValidationError(field, f"{label}: не длиннее {max_len} символов")
    return text


def validate_ip(value: str, field: str = "ip") -> str | None:
    """IPv4-адрес через ipaddress (пустое значение допустимо)."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        address = ipaddress.ip_address(text)
    except ValueError as exc:
        raise ValidationError(field, f"Некорректный IP-адрес: {text}") from exc
    if address.version != 4:
        raise ValidationError(field, "Поддерживается только IPv4")
    return str(address)


def validate_mac(value: str, field: str = "mac") -> str | None:
    """MAC-адрес: приводится к виду AA:BB:CC:DD:EE:FF."""
    text = (value or "").strip().upper().replace("-", ":")
    if not text:
        return None
    if not _MAC_RE.match(text):
        raise ValidationError(
            field, "MAC: шесть групп по две шестнадцатеричные цифры (AA:BB:CC:DD:EE:FF)"
        )
    return text


def validate_phone_number(value: str, field: str = "phone") -> str | None:
    """Номер телефона: цифры, +, (), дефис, пробел; минимум 5 цифр."""
    text = (value or "").strip()
    if not text:
        return None
    digits = re.sub(r"\D", "", text)
    if not _PHONE_RE.match(text) or len(digits) < 5:
        raise ValidationError(field, "Телефон: цифры, «+», скобки, дефис и пробел")
    return text


def validate_email(value: str, field: str = "email") -> str | None:
    """Электронная почта (пустое значение допустимо)."""
    text = (value or "").strip()
    if not text:
        return None
    if not _EMAIL_RE.match(text) or len(text) > 120:
        raise ValidationError(field, f"Некорректный адрес почты: {text}")
    return text


def validate_imei(value: str, field: str = "imei") -> str | None:
    """IMEI: ровно 15 цифр (пустое значение допустимо)."""
    text = (value or "").strip()
    if not text:
        return None
    if not _IMEI_RE.match(text):
        raise ValidationError(field, "IMEI: 15 цифр")
    return text


def validate_status(value: str, field: str = "status") -> str:
    """Статус записи из фиксированного перечня."""
    text = (value or "").strip().lower() or "active"
    if text not in STATUSES:
        raise ValidationError(field, "Статус должен быть одним из: " + ", ".join(STATUSES))
    return text


def validate_relation(value: str, field: str = "relation") -> str:
    """Роль пользователя в связи с техникой."""
    text = (value or "").strip().lower() or "owner"
    if text not in RELATIONS:
        raise ValidationError(
            field, "Связь должна быть одной из: " + ", ".join(RELATIONS)
        )
    return text


# --------------------------------------------------------------------------- #
#  Числа
# --------------------------------------------------------------------------- #
def validate_positive_int(value, field: str, label: str,
                          max_value: int = 1_000_000) -> int | None:
    """Целое положительное число (пустое значение допустимо)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = int(str(value).strip().replace(" ", ""))
    except (TypeError, ValueError) as exc:
        raise ValidationError(field, f"{label}: нужно целое число") from exc
    if number <= 0:
        raise ValidationError(field, f"{label}: значение должно быть больше нуля")
    if number > max_value:
        raise ValidationError(field, f"{label}: слишком большое значение")
    return number


def validate_positive_float(value, field: str, label: str,
                            max_value: float = 1_000_000.0) -> float | None:
    """Положительное дробное число (диагональ монитора)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise ValidationError(field, f"{label}: нужно число") from exc
    if number <= 0:
        raise ValidationError(field, f"{label}: значение должно быть больше нуля")
    if number > max_value:
        raise ValidationError(field, f"{label}: слишком большое значение")
    return round(number, 2)


# --------------------------------------------------------------------------- #
#  Даты и интервалы
# --------------------------------------------------------------------------- #
def validate_datetime(value: str, field: str = "valid_from",
                      allow_future: bool = False) -> str:
    """Проверяет ISO-8601 и возвращает нормализованную строку UTC."""
    text = (value or "").strip()
    if not text:
        raise ValidationError(field, "Дата обязательна")
    try:
        moment = parse_iso(text)
    except ValueError as exc:
        raise ValidationError(field, f"Некорректная дата ISO-8601: {text}") from exc
    if not allow_future and moment > datetime.now(timezone.utc) + FUTURE_TOLERANCE:
        raise ValidationError(field, "Дата не может быть в будущем")
    return to_utc_iso(moment)


def validate_validity(valid_from: str, valid_to: str | None,
                      field: str = "valid_to") -> None:
    """Интервал [valid_from, valid_to): конец позже начала."""
    if not valid_to:
        return
    try:
        start = parse_iso(valid_from)
        end = parse_iso(valid_to)
    except ValueError as exc:
        raise ValidationError(field, "Некорректный интервал действия версии") from exc
    if end <= start:
        raise ValidationError(field, "valid_to должен быть позже valid_from")


def validate_equipment_type(value: str) -> str:
    """Тип оборудования: pc, laptop, printer, monitor или phone."""
    text = (value or "").strip().lower()
    if text not in EQUIPMENT_TYPES:
        raise ValidationError(
            "equipment_type",
            "Тип оборудования: " + ", ".join(EQUIPMENT_TYPES),
        )
    return text


# --------------------------------------------------------------------------- #
#  Уникальность и связи (запросы к БД)
# --------------------------------------------------------------------------- #
def validate_unique_current(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    value: str,
    field: str | None = None,
    message: str | None = None,
    exclude_row_id: int | None = None,
) -> None:
    """Проверяет, что среди актуальных версий нет строки с таким значением.

    table/column берутся только из констант приложения, не из ввода
    пользователя, поэтому подстановка имён в SQL безопасна.
    """
    sql = f"SELECT row_id FROM {table} WHERE {column} = ? AND valid_to IS NULL"
    params: list = [value]
    if exclude_row_id is not None:
        sql += " AND row_id <> ?"
        params.append(int(exclude_row_id))
    if conn.execute(sql, params).fetchone() is not None:
        raise ValidationError(
            field or column,
            message or f"Значение «{value}» уже используется в актуальной версии",
        )


def validate_equipment_free(
    conn: sqlite3.Connection,
    equipment_type: str,
    equipment_no: str,
    exclude_row_id: int | None = None,
) -> None:
    """Устройство не размещено активно на другом рабочем месте."""
    sql = (
        "SELECT workplace_code FROM workplace_equipment "
        "WHERE equipment_type = ? AND equipment_no = ? AND valid_to IS NULL"
    )
    params: list = [equipment_type, equipment_no]
    if exclude_row_id is not None:
        sql += " AND row_id <> ?"
        params.append(int(exclude_row_id))
    row = conn.execute(sql, params).fetchone()
    if row is not None:
        raise ValidationError(
            "equipment_no",
            f"Оборудование {equipment_no} уже размещено на РМ {row[0]}",
        )


def validate_workplace_exists(conn: sqlite3.Connection, code: str) -> None:
    """Актуальная версия рабочего места должна существовать."""
    row = conn.execute(
        "SELECT row_id FROM workplaces WHERE code = ? AND valid_to IS NULL", (code,)
    ).fetchone()
    if row is None:
        raise ValidationError(
            "workplace_code", f"Рабочее место «{code}» не найдено среди актуальных"
        )


def validate_user_exists(conn: sqlite3.Connection, login: str) -> None:
    """Актуальная версия пользователя должна существовать."""
    row = conn.execute(
        "SELECT row_id FROM users WHERE login = ? AND valid_to IS NULL", (login,)
    ).fetchone()
    if row is None:
        raise ValidationError(
            "user_login", f"Пользователь «{login}» не найден в справочнике"
        )


def validate_equipment_exists(
    conn: sqlite3.Connection, equipment_type: str, equipment_no: str
) -> None:
    """Актуальная версия устройства должна существовать."""
    table = EQUIPMENT_TABLES[equipment_type]
    row = conn.execute(
        f"SELECT row_id FROM {table} WHERE inventory_no = ? AND valid_to IS NULL",
        (equipment_no,),
    ).fetchone()
    if row is None:
        label = EQUIPMENT_LABELS.get(equipment_type, equipment_type)
        raise ValidationError(
            "equipment_no", f"{label} «{equipment_no}» не найден среди актуальных"
        )


def validate_placement_pair(
    conn: sqlite3.Connection,
    workplace_code: str,
    equipment_type: str,
    equipment_no: str,
) -> None:
    """Такая пара «РМ — устройство» ещё не размещена."""
    row = conn.execute(
        "SELECT row_id FROM workplace_equipment WHERE workplace_code = ?"
        " AND equipment_type = ? AND equipment_no = ? AND valid_to IS NULL",
        (workplace_code, equipment_type, equipment_no),
    ).fetchone()
    if row is not None:
        raise ValidationError(
            "equipment_no",
            f"{equipment_no} уже размещён на РМ {workplace_code}",
        )


def validate_assignment_pair(
    conn: sqlite3.Connection,
    user_login: str,
    equipment_type: str,
    equipment_no: str,
) -> None:
    """Такая выдача «пользователь — устройство» ещё не активна."""
    row = conn.execute(
        "SELECT row_id FROM user_equipment WHERE user_login = ?"
        " AND equipment_type = ? AND equipment_no = ? AND valid_to IS NULL",
        (user_login, equipment_type, equipment_no),
    ).fetchone()
    if row is not None:
        raise ValidationError(
            "equipment_no",
            f"{equipment_no} уже выдана пользователю {user_login}",
        )
