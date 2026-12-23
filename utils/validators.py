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
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

from utils.errors import ValidationError
from utils.timeutil import parse_iso, to_utc_iso

# Статусы записей.
#
# Справочник статусов хранится в БД (таблица statuses) и правится из
# интерфейса. Здесь — значения по умолчанию (ими заполняется новый файл БД)
# и рабочий кэш подписей: set_status_catalog() обновляет его после чтения
# справочника из БД. Область применения задаёт, к какому объекту относится
# статус: equipment — техника, user — пользователь, workplace — рабочее место,
# all — любой объект.
DEFAULT_STATUSES = (
    ("active", "Активен", "all"),
    ("repair", "В ремонте", "equipment"),
    ("storage", "На складе", "equipment"),
    ("written_off", "Списан", "equipment"),
    ("works", "Работает", "user"),
    ("fired", "Уволен", "user"),
)

#: Статус удалённой записи: ставится при удалении, в формах не выбирается.
STATUS_DELETED = "deleted"
#: Служебные статусы: их нельзя выбрать, изменить или удалить.
STATUS_SYSTEM: set[str] = {STATUS_DELETED}

STATUS_SCOPES = ("equipment", "user", "workplace", "all")
STATUS_SCOPE_LABELS = {
    "equipment": "Техника",
    "user": "Пользователь",
    "workplace": "Рабочее место",
    "all": "Любой объект",
}

# Статусы по умолчанию: коды, подписи и область применения.
STATUSES = tuple(code for code, _label, _scope in DEFAULT_STATUSES)
# Кэш справочника: словари меняются на месте, чтобы ссылки в других модулях
# видели актуальные подписи.
STATUS_LABELS: dict[str, str] = {
    code: label for code, label, _scope in DEFAULT_STATUSES
}
STATUS_SCOPES_BY_CODE: dict[str, str] = {
    code: scope for code, _label, scope in DEFAULT_STATUSES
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
# Код статуса: латиница в нижнем регистре, цифры, дефис, подчёркивание.
_STATUS_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,31}$")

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
    if not any(char.isdigit() for char in text):
        # Форма подставляет только префикс: без номера запись не создаётся.
        raise ValidationError(
            "inventory_no", "Инвентарный номер: введите номер после префикса"
        )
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
    """ФИО пользователя: 2–100 символов, буквы, пробел, дефис, точка."""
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
    if any(ord(char) < 32 and char not in "\t\n\r" for char in text):
        raise ValidationError(
            field, f"{label}: недопустимые управляющие символы"
        )
    return text


def normalize_date(value: str, field: str, label: str) -> str | None:
    """Дата в едином виде: год «2021» или «2021-12-10».

    Принимаются записи «2021», «2021-12-10» и «10.12.2021». Так даты
    сортируются и фильтруются одинаково, а старые данные не портятся.
    """
    text = (value or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d{4}", text):
        return text
    match = re.fullmatch(r"(\d{2})[.\-](\d{2})[.\-](\d{4})", text)
    if match:
        day, month, year = match.groups()
        try:
            datetime(int(year), int(month), int(day))
        except ValueError as exc:
            raise ValidationError(
                field, f"{label}: такой даты нет — проверьте день и месяц"
            ) from exc
        return f"{year}-{month}-{day}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            datetime.strptime(text, "%Y-%m-%d")
        except ValueError as exc:
            raise ValidationError(
                field, f"{label}: такой даты нет — проверьте день и месяц"
            ) from exc
        return text
    raise ValidationError(
        field, f"{label}: укажите год (2021) или дату (10.12.2021)"
    )


def normalize_month(value: str, field: str, label: str) -> str | None:
    """Месяц и год в едином виде: «2026-12».

    Принимаются записи «12.2026», «12-2026», «2026-12», «2026-12-10».
    Год без месяца («2021») остаётся как есть — старые данные не портятся.
    """
    text = (value or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d{4}", text):
        return text
    match = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{2})?", text)
    if match:
        year, month = match.groups()
        if 1 <= int(month) <= 12:
            return f"{year}-{int(month):02d}"
    match = re.fullmatch(r"(\d{1,2})[.\-/](\d{4})", text)
    if match:
        month, year = match.groups()
        if 1 <= int(month) <= 12:
            return f"{year}-{int(month):02d}"
    raise ValidationError(
        field, f"{label}: укажите месяц и год, например 12.2026"
    )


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
            field,
            "MAC-адрес: шесть групп по две шестнадцатеричные цифры "
            "(AA:BB:CC:DD:EE:FF)",
        )
    return text


def warranty_until_from(manufacture_date: str | None,
                        warranty_months) -> str | None:
    """Дата гарантии: дата производства плюс срок гарантии в месяцах.

    Дата производства хранится как месяц и год (2026-12). День берётся
    первым числом месяца: 2026-12 + 12 месяцев → 2027-12-01.
    """
    text = str(manufacture_date or "").strip()
    if not text or warranty_months in (None, ""):
        return None
    try:
        months = int(warranty_months)
    except (TypeError, ValueError):
        return None
    if months < 0:
        return None
    if re.fullmatch(r"\d{4}", text):
        year, month, day = int(text), 1, 1
    else:
        match = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", text)
        if not match:
            return None
        year, month = int(match.group(1)), int(match.group(2))
        day = int(match.group(3) or 1)
    if not 1 <= month <= 12:
        return None
    total = year * 12 + (month - 1) + months
    new_year, new_month = divmod(total, 12)
    new_month += 1
    last_day = monthrange(new_year, new_month)[1]
    try:
        return date(new_year, new_month, min(day, last_day)).isoformat()
    except ValueError:
        return None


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


def normalize_status_code(value: str) -> str:
    """Код статуса для справочника: нижний регистр без пробелов по краям."""
    return (value or "").strip().lower()


def status_codes() -> set[str]:
    """Допустимые коды статусов из текущего кэша справочника."""
    return set(STATUS_LABELS)


def status_label(code: str) -> str:
    """Подпись статуса; для неизвестного кода возвращается сам код."""
    return STATUS_LABELS.get(str(code or ""), str(code or ""))


def status_scope(code: str) -> str:
    """Область применения статуса: equipment | user | workplace | all."""
    return STATUS_SCOPES_BY_CODE.get(str(code or ""), "all")


def set_status_catalog(items) -> None:
    """Обновляет кэш справочника: [(код, подпись, область, служебный)].

    Служебный статус («Удалён») остаётся в подписях, чтобы история читалась,
    но в списках выбора он не появляется. Пустой список оставляет значения
    по умолчанию: без статусов приложение не может записать ни одной
    сущности.
    """
    prepared: list[tuple[str, str, str, bool]] = []
    for item in items:
        values = list(item)
        if len(values) < 3:
            continue
        code = str(values[0] or "").strip()
        label = str(values[1] or "").strip()
        scope = str(values[2] or "").strip()
        system = bool(values[3]) if len(values) > 3 else False
        if not code or not label:
            continue
        prepared.append((code, label, scope, system))
    if not prepared:
        return
    STATUS_LABELS.clear()
    STATUS_SCOPES_BY_CODE.clear()
    STATUS_SYSTEM.clear()
    for code, label, scope, system in prepared:
        STATUS_LABELS[code] = label
        STATUS_SCOPES_BY_CODE[code] = scope if scope in STATUS_SCOPES else "all"
        if system:
            STATUS_SYSTEM.add(code)


def validate_status(value: str, field: str = "status",
                    allowed: set[str] | None = None) -> str:
    """Статус записи: код или название из справочника.

    В файлах импорта и в CSV часто стоит название («Активен»,
    «В эксплуатации»), а в базе хранится код. Оба варианта дают код.
    Регистр и пробелы по краям не важны.
    """
    text = (value or "").strip()
    if not text:
        return "active"
    codes = status_codes() if allowed is None else set(allowed)
    folded = text.casefold()
    for code in codes:
        if code.casefold() == folded:
            return code
    for code, label in STATUS_LABELS.items():
        if code in codes and label.strip().casefold() == folded:
            return code
    labels = sorted((status_label(code) for code in codes), key=str.casefold)
    raise ValidationError(
        field,
        f"Статус «{text}» нет в справочнике статусов. Сначала создайте его "
        "в разделе «Справочники → Статусы», затем повторите импорт. Сейчас "
        "в справочнике: " + ", ".join(labels),
    )


def validate_status_code(value: str, field: str = "code") -> str:
    """Код нового статуса для справочника."""
    text = normalize_status_code(value)
    if not text:
        raise ValidationError(field, "Код статуса обязателен")
    if not _STATUS_CODE_RE.match(text):
        raise ValidationError(
            field,
            "Код статуса: 2–32 символа — латинские буквы, цифры, дефис, "
            "подчёркивание",
        )
    return text


def validate_status_scope(value: str, field: str = "applies_to") -> str:
    """Область применения статуса: equipment | user | workplace | all."""
    text = (value or "").strip().lower() or "all"
    if text not in STATUS_SCOPES:
        raise ValidationError(
            field,
            "Область применения: " + ", ".join(STATUS_SCOPES),
        )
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
    sql = (
        f"SELECT row_id FROM {table} "
        f"WHERE LOWER(TRIM(COALESCE({column}, ''))) = LOWER(TRIM(?)) "
        f"AND valid_to IS NULL"
    )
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
