"""
Нормализованный слой атрибутов: одна таблица на атрибут.

Каждый атрибут (модель, серийный номер, штрихкод, кабинет…) хранится в своей
таблице `attr_<код>` с версиями SCD Type 2: `valid_to IS NULL` — актуальное
значение. Применимость значения к типу сущности лежит в `attr_applies`
(attr_table, attr_id, entity_type), применимость статуса — в `status_applies`.
Реестр `attr_registry` описывает поля формы: заголовок, тип, обязательность.

Слой создаётся и наполняется автоматически при каждом запуске приложения:
`ensure_attribute_layer()` вызывается из `db.connection.ensure_database`
после миграций. Повторный вызов безопасен: он только дописывает новые
значения и пересобирает применимость.

Таблицы учёта (`computers`, `users`…) пока хранят значения в своих колонках:
формы и представления читают их. Слой атрибутов даёт общий справочник
значений, поиск по штрихкоду и применимость по типам сущностей.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from typing import Iterator

from utils.fields import FIELDS
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

__all__ = [
    "ATTRS",
    "ENTITY_TYPES",
    "FIELD_ATTRS",
    "applies",
    "attr_table",
    "ensure_attribute_layer",
    "migrate_attribute_layer",
    "resolve_value",
    "values_for",
]

#: Типы сущностей: код и подпись.
ENTITY_TYPES: tuple[tuple[str, str], ...] = (
    ("pc", "ПК"),
    ("laptop", "Ноутбук"),
    ("printer", "Принтер"),
    ("monitor", "Монитор"),
    ("phone", "Телефон"),
    ("user", "Пользователь"),
    ("workplace", "Рабочее место"),
)

#: Код атрибута и его подпись.
ATTRS: dict[str, str] = {
    "model": "Модель",
    "inv_no": "Инв. номер",
    "serial": "Серийный",
    "barcode": "Штрихкод",
    "ip": "IP",
    "mac": "MAC",
    "hostname": "Hostname",
    "imei": "IMEI",
    "phone_number": "Телефон",
    "login": "Логин",
    "fio": "ФИО",
    "email": "Почта",
    "workplace_code": "Код РМ",
    "workplace_name": "Наименование РМ",
    "room": "Помещение",
}

#: Тип сущности для каждой таблицы учёта.
ENTITY_TYPE: dict[str, str] = {
    "workplaces": "workplace",
    "users": "user",
    "computers": "pc",
    "laptops": "laptop",
    "printers": "printer",
    "monitors": "monitor",
    "phones": "phone",
}

#: Поле сущности → код атрибута. Только поля, у которых есть общий смысл.
FIELD_ATTRS: dict[str, dict[str, str]] = {
    "workplaces": {"code": "workplace_code", "location": "room"},
    "users": {
        "login": "login",
        "fio": "fio",
        "email": "email",
        "phone": "phone_number",
        "cabinet": "room",
    },
    "computers": {
        "inventory_no": "inv_no",
        "serial_no": "serial",
        "model": "model",
        "ip": "ip",
        "name": "hostname",
        "owner": "fio",
        "cabinet": "room",
    },
    "laptops": {
        "inventory_no": "inv_no",
        "serial_no": "serial",
        "model": "model",
        "ip": "ip",
        "name": "hostname",
        "owner": "fio",
        "cabinet": "room",
    },
    "printers": {
        "inventory_no": "inv_no",
        "serial_no": "serial",
        "model": "model",
        "ip": "ip",
        "host_name": "hostname",
        "cabinet": "room",
    },
    "monitors": {
        "inventory_no": "inv_no",
        "serial_no": "serial",
        "model": "model",
        "owner": "fio",
        "cabinet": "room",
    },
    "phones": {
        "serial_no": "serial",
        "model": "model",
        "imei": "imei",
        "phone_number": "phone_number",
        "cabinet": "room",
    },
}

#: Область применения статуса → типы сущностей.
STATUS_SCOPE: dict[str, tuple[str, ...]] = {
    "equipment": ("pc", "laptop", "printer", "monitor", "phone"),
    "user": ("user",),
    "workplace": ("workplace",),
    "all": tuple(code for code, _title in ENTITY_TYPES),
}

#: Имя колонки в сущности (для реестра полей формы).
_COLUMN_NAMES = {"workplace_code": "code_attr_id", "workplace_name": "name_attr_id"}

#: Тип данных атрибута для валидации.
_DATA_TYPES = {"ip": "ip", "mac": "mac", "email": "email", "imei": "imei",
               "phone_number": "phone"}


def attr_table(code: str) -> str:
    """Имя таблицы атрибута: attr_model, attr_barcode…"""
    if code not in ATTRS:
        raise ValueError(f"Неизвестный атрибут: {code}")
    return f"attr_{code}"


def _attr_ddl(code: str) -> str:
    """DDL одной таблицы атрибута с индексами."""
    table = attr_table(code)
    return f"""
CREATE TABLE IF NOT EXISTS {table} (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_{table}_current_value
    ON {table}(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_{table}_valid
    ON {table}(valid_from, valid_to);
"""


#: Общие таблицы слоя: типы сущностей, применимость, реестр полей.
_COMMON_DDL = """
CREATE TABLE IF NOT EXISTS entity_types (
    code  TEXT PRIMARY KEY,
    title TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS status_applies (
    status_id   INTEGER NOT NULL REFERENCES statuses(status_id) ON DELETE CASCADE,
    entity_type TEXT    NOT NULL REFERENCES entity_types(code),
    PRIMARY KEY (status_id, entity_type)
);
CREATE INDEX IF NOT EXISTS ix_status_applies_entity
    ON status_applies(entity_type);

CREATE TABLE IF NOT EXISTS attr_applies (
    attr_table  TEXT    NOT NULL,
    attr_id     INTEGER NOT NULL,
    entity_type TEXT    NOT NULL REFERENCES entity_types(code),
    PRIMARY KEY (attr_table, attr_id, entity_type)
);
CREATE INDEX IF NOT EXISTS ix_attr_applies_entity
    ON attr_applies(entity_type, attr_table);
CREATE INDEX IF NOT EXISTS ix_attr_applies_attr
    ON attr_applies(attr_table, attr_id);

CREATE TABLE IF NOT EXISTS attr_registry (
    attr_table   TEXT NOT NULL,
    entity_type  TEXT NOT NULL REFERENCES entity_types(code),
    column_name  TEXT NOT NULL,
    title        TEXT NOT NULL,
    data_type    TEXT NOT NULL,
    is_required  INTEGER NOT NULL DEFAULT 0,
    validator    TEXT,
    sort_order   INTEGER NOT NULL DEFAULT 100,
    PRIMARY KEY (attr_table, entity_type)
);
"""


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """Имена колонок таблицы (пустое множество, если таблицы нет)."""
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    except sqlite3.Error:
        return set()
    return {str(row[1]) for row in rows}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


@contextmanager
def _transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Транзакция на одну сущность; при ошибке всё откатывается."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def create_schema(conn: sqlite3.Connection) -> None:
    """Создаёт таблицы слоя атрибутов (без переноса данных)."""
    conn.executescript(_COMMON_DDL)
    conn.executemany(
        "INSERT OR IGNORE INTO entity_types(code, title) VALUES (?, ?)",
        ENTITY_TYPES,
    )
    for code in ATTRS:
        conn.executescript(_attr_ddl(code))


def _attr_column(code: str) -> str:
    return _COLUMN_NAMES.get(code, f"{code}_attr_id")


def refresh_registry(conn: sqlite3.Connection) -> int:
    """Пересобирает реестр полей по описанию полей (utils.fields)."""
    rows: list[tuple] = []
    for entity, fields in FIELDS.items():
        entity_type = ENTITY_TYPE.get(entity)
        mapping = FIELD_ATTRS.get(entity, {})
        if not entity_type or not mapping:
            continue
        for order, field in enumerate(fields, start=1):
            code = mapping.get(field.name)
            if not code:
                continue
            rows.append(
                (
                    attr_table(code),
                    entity_type,
                    _attr_column(code),
                    ATTRS[code],
                    _DATA_TYPES.get(code, "int" if field.kind == "int" else "text"),
                    1 if field.required else 0,
                    field.kind if field.kind in ("ip", "mac") else None,
                    order * 10,
                )
            )
    conn.executemany(
        "INSERT INTO attr_registry"
        "(attr_table, entity_type, column_name, title, data_type,"
        " is_required, validator, sort_order)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(attr_table, entity_type) DO UPDATE SET"
        " column_name=excluded.column_name, title=excluded.title,"
        " data_type=excluded.data_type, is_required=excluded.is_required,"
        " validator=excluded.validator, sort_order=excluded.sort_order",
        rows,
    )
    return len(rows)


def refresh_status_applies(conn: sqlite3.Connection) -> int:
    """Строит применимость статусов по их области применения."""
    conn.execute("DELETE FROM status_applies")
    rows: list[tuple[int, str]] = []
    for row in conn.execute(
        "SELECT status_id, COALESCE(applies_to, 'all') FROM statuses"
        " WHERE COALESCE(deleted, 0) = 0"
    ).fetchall():
        for entity_type in STATUS_SCOPE.get(str(row[1]), STATUS_SCOPE["all"]):
            rows.append((int(row[0]), entity_type))
    conn.executemany(
        "INSERT OR IGNORE INTO status_applies(status_id, entity_type) VALUES (?, ?)",
        rows,
    )
    return len(rows)


def _value_id(
    conn: sqlite3.Connection, table: str, value: str, valid_from: str,
    user: str = "",
) -> int:
    """Номер актуальной версии значения; создаёт её при отсутствии."""
    row = conn.execute(
        f"SELECT id FROM {table} WHERE value_text = ? AND valid_to IS NULL",
        (value,),
    ).fetchone()
    if row is not None:
        return int(row[0])
    cursor = conn.execute(
        f"INSERT INTO {table}(value_text, valid_from, created_by)"
        " VALUES (?, ?, ?)",
        (value, valid_from, user or None),
    )
    return int(cursor.lastrowid)


def _link(conn: sqlite3.Connection, table: str, attr_id: int, entity_type: str) -> None:
    """Отмечает значение как применимое к типу сущности."""
    conn.execute(
        "INSERT OR IGNORE INTO attr_applies(attr_table, attr_id, entity_type)"
        " VALUES (?, ?, ?)",
        (table, attr_id, entity_type),
    )


def sync_entity_values(conn: sqlite3.Connection) -> dict[str, int]:
    """Переносит значения из колонок сущностей в таблицы атрибутов.

    Одна транзакция на сущность. История версий сохраняется: значение
    получает самую раннюю дату начала из своих записей.
    """
    counts: dict[str, int] = {}
    for entity, mapping in FIELD_ATTRS.items():
        entity_type = ENTITY_TYPE[entity]
        columns = _columns(conn, entity)
        if not columns:
            continue
        added = 0
        with _transaction(conn):
            for field, code in mapping.items():
                if field not in columns:
                    continue
                table = attr_table(code)
                rows = conn.execute(
                    f"SELECT {field}, MIN(valid_from), MIN(created_by)"
                    f" FROM {entity}"
                    f" WHERE {field} IS NOT NULL AND length(trim({field})) > 0"
                    f" GROUP BY {field}"
                ).fetchall()
                for value, valid_from, author in rows:
                    started = str(valid_from or now_utc())
                    attr_id = _value_id(
                        conn, table, str(value).strip(), started, str(author or "")
                    )
                    _link(conn, table, attr_id, entity_type)
                    added += 1
        counts[entity] = added
    return counts


def sync_legacy_dictionaries(conn: sqlite3.Connection) -> int:
    """Переносит значения старых справочников `dict_*` в таблицы атрибутов."""
    if not _table_exists(conn, "dictionaries"):
        return 0
    added = 0
    for row in conn.execute(
        "SELECT entity, field, table_name FROM dictionaries"
    ).fetchall():
        entity, field, table = str(row[0]), str(row[1]), str(row[2])
        code = FIELD_ATTRS.get(entity, {}).get(field)
        entity_type = ENTITY_TYPE.get(entity)
        if not code or not entity_type or not table.startswith("dict_"):
            continue
        if not _table_exists(conn, table):
            continue
        attr = attr_table(code)
        values = conn.execute(
            f"SELECT value, created_at, created_by FROM {table}"
        ).fetchall()
        if not values:
            continue
        with _transaction(conn):
            for value, created_at, author in values:
                text = str(value or "").strip()
                if not text:
                    continue
                attr_id = _value_id(
                    conn, attr, text, str(created_at or now_utc()), str(author or "")
                )
                _link(conn, attr, attr_id, entity_type)
                added += 1
    return added


def ensure_attribute_layer(conn: sqlite3.Connection) -> dict[str, int]:
    """Создаёт слой атрибутов и дополняет его данными. Безопасно повторять."""
    create_schema(conn)
    registry = refresh_registry(conn)
    statuses = refresh_status_applies(conn)
    counts = sync_entity_values(conn)
    counts["legacy"] = sync_legacy_dictionaries(conn)
    counts["registry"] = registry
    counts["status_applies"] = statuses
    return counts


def migrate_attribute_layer(conn: sqlite3.Connection) -> dict[str, int]:
    """Шаг миграции схемы: тот же слой, с записью в журнал."""
    counts = ensure_attribute_layer(conn)
    logger.info(
        "Слой атрибутов: %s значений, реестр %s, применимость статусов %s",
        sum(value for key, value in counts.items() if key not in
            ("registry", "status_applies")),
        counts["registry"],
        counts["status_applies"],
    )
    return counts


# --- API для чтения и записи справочников ---------------------------------
def resolve_value(
    conn: sqlite3.Connection,
    code: str,
    value: str,
    entity_type: str,
    user: str = "",
    moment: str | None = None,
) -> int:
    """Возвращает номер значения и отмечает применимость к типу сущности."""
    text = str(value or "").strip()
    if not text:
        raise ValueError("Значение не может быть пустым")
    table = attr_table(code)
    attr_id = _value_id(conn, table, text, moment or now_utc(), user)
    if entity_type:
        _link(conn, table, attr_id, entity_type)
    return attr_id


def values_for(
    conn: sqlite3.Connection, code: str, entity_type: str
) -> list[str]:
    """Актуальные значения атрибута, применимые к типу сущности."""
    table = attr_table(code)
    rows = conn.execute(
        f"SELECT a.value_text FROM {table} a"
        " JOIN attr_applies ap ON ap.attr_table = ? AND ap.attr_id = a.id"
        " WHERE ap.entity_type = ? AND a.valid_to IS NULL"
        " ORDER BY a.value_text",
        (table, entity_type),
    ).fetchall()
    return [str(row[0]) for row in rows]


def applies(
    conn: sqlite3.Connection, code: str, attr_id: int, entity_type: str
) -> bool:
    """Применимо ли значение атрибута к типу сущности."""
    row = conn.execute(
        "SELECT 1 FROM attr_applies"
        " WHERE attr_table = ? AND attr_id = ? AND entity_type = ?",
        (attr_table(code), int(attr_id), entity_type),
    ).fetchone()
    return row is not None
