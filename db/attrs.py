"""
Нормализованный слой атрибутов: одна таблица на атрибут.

Каждый атрибут (модель, серийный номер, штрихкод, кабинет…) хранится в своей
таблице `attr_<код>`. Таблица общая для всех типов сущностей: привязки к типу
в имени таблицы нет. Применимость значения к типу сущности лежит в
`attr_applies` (attr_table, attr_id, entity_type), применимость статуса — в
`status_applies`. Реестр `attr_registry` описывает поля формы.

Таблицы слоя описаны в `db/schema.sql` (разделы 18–21). Данные переносятся
автоматически при каждом запуске: `ensure_database` вызывает
`ensure_attribute_layer`. Повторный вызов безопасен: он только дописывает
новые значения и пересобирает применимость.

Таблицы учёта (`devices_data`, `users_data`, `workplaces_data`) хранят номера
значений, а не текст: `model_attr_id` указывает на строку `attr_model`.
Представления (`devices`, `users`, `workplaces`) собирают из номеров
привычные текстовые колонки, поэтому формы, отчёты и поиск читают текст.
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
    "ATTR_EXTRA_COLUMNS",
    "ATTR_EXTRA_FIELDS",
    "ATTR_EXTRA_LABELS",
    "DICT_MENU_CODES",
    "DICT_MENU_HIDDEN",
    "DICT_TITLES",
    "ENTITY_TYPES",
    "FIELD_ATTRS",
    "attr_column",
    "resolve_cartridge",
    "applies",
    "attr_table",
    "create_schema",
    "ensure_attribute_layer",
    "link_value",
    "migrate_attribute_layer",
    "refresh_registry",
    "refresh_status_applies",
    "resolve_value",
    "store_record",
    "sync_entity_values",
    "sync_legacy_dictionaries",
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

#: Код атрибута и его подпись. Одна таблица на атрибут для всех сущностей.
ATTRS: dict[str, str] = {
    "model": "Модель",
    "inv_no": "Инв. номер",
    "serial": "Серийный",
    "barcode": "Штрихкод",
    "ip": "IP",
    "mac": "MAC",
    "hostname": "Hostname",
    "imei": "IMEI",
    "phone_number": "Телефонный номер",
    "login": "Логин",
    "fio": "ФИО",
    "email": "Почта",
    "workplace_code": "Код РМ",
    "workplace_name": "Наименование РМ",
    "room": "Помещение",
    # Реквизиты, которые раньше хранились только колонками записи.
    "name": "Название",
    "cpu": "Процессор",
    "os": "ОС",
    "position": "Должность",
    "department": "Подразделение",
    "ke": "КЕ",
    "profile_url": "Профиль",
    "storage_place": "Место хранения",
    "web_url": "Веб-интерфейс",
}

#: Названия справочников для меню «Справочники» (множественное число).
DICT_TITLES: dict[str, str] = {
    "model": "Модели",
    "inv_no": "Инвентарные номера",
    "serial": "Серийные номера",
    "barcode": "Штрихкоды",
    "ip": "IP-адреса",
    "mac": "MAC-адреса",
    "hostname": "Hostname",
    "imei": "IMEI",
    "phone_number": "Телефонные номера",
    "login": "Логины",
    "fio": "ФИО",
    "email": "Почта",
    "workplace_code": "Коды РМ",
    "workplace_name": "Наименования РМ",
    "room": "Помещения",
    "name": "Названия",
    "cpu": "Процессоры",
    "os": "ОС",
    "position": "Должности",
    "department": "Подразделения",
    "ke": "КЕ",
    "profile_url": "Профили",
    "storage_place": "Места хранения",
    "web_url": "Веб-интерфейсы",
}

#: Атрибуты без отдельного пункта в меню «Справочники».
#: Логин, ФИО и почта правятся в справочнике «Пользователи»; названия,
#: инвентарные и серийные номера, штрихкоды, hostname, MAC, IMEI, КЕ,
#: профили, наименование РМ и веб-интерфейсы — в карточках техники и
#: пользователей, где они используются. Значения при этом остаются в
#: своих таблицах `attr_<код>` и подсказываются в формах.
DICT_MENU_HIDDEN: frozenset[str] = frozenset({
    "login",
    "fio",
    "email",
    "workplace_name",
    "name",
    "inv_no",
    "serial",
    "barcode",
    "ip",
    "workplace_code",
    "hostname",
    "mac",
    "imei",
    "ke",
    "profile_url",
    "web_url",
})

#: Дополнительные поля значений справочника: код атрибута → поля.
ATTR_EXTRA_FIELDS: dict[str, tuple[str, ...]] = {
    "model": ("comment", "manufacturer"),
    "cpu": ("comment", "manufacturer"),
    "os": ("comment", "manufacturer"),
    "phone_number": ("comment", "operator"),
    "room": ("comment", "ownership_type"),
    "position": ("comment",),
    "department": ("comment",),
    "storage_place": ("comment",),
}

#: Подписи дополнительных полей значения справочника.
ATTR_EXTRA_LABELS: dict[str, str] = {
    "comment": "Комментарий",
    "manufacturer": "Производитель",
    "operator": "Оператор",
    "ownership_type": "Тип собственности",
}

#: Дополнительные колонки значений справочников.
ATTR_EXTRA_COLUMNS: tuple[str, ...] = tuple(ATTR_EXTRA_LABELS)

#: Справочники атрибутов, у которых есть пункт в меню «Справочники».
DICT_MENU_CODES: tuple[str, ...] = tuple(
    code for code in ATTRS if code not in DICT_MENU_HIDDEN
)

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
        "position": "position",
        "department": "department",
        "phone": "phone_number",
        "email": "email",
        "cabinet": "room",
        "ke": "ke",
        "profile_url": "profile_url",
    },
    "computers": {
        "inventory_no": "inv_no",
        "name": "name",
        "model": "model",
        "cpu": "cpu",
        "os": "os",
        "serial_no": "serial",
        "ip": "ip",
        "mac": "mac",
        "owner": "fio",
        "former_owner": "fio",
        "cabinet": "room",
        "profile_url": "profile_url",
        "ke": "ke",
        "storage_place": "storage_place",
    },
    "laptops": {
        "inventory_no": "inv_no",
        "name": "name",
        "model": "model",
        "cpu": "cpu",
        "os": "os",
        "serial_no": "serial",
        "ip": "ip",
        "mac": "mac",
        "owner": "fio",
        "former_owner": "fio",
        "cabinet": "room",
        "profile_url": "profile_url",
        "ke": "ke",
        "storage_place": "storage_place",
    },
    "printers": {
        "inventory_no": "inv_no",
        "name": "name",
        "model": "model",
        "host_name": "hostname",
        "serial_no": "serial",
        "ip": "ip",
        "mac": "mac",
        "web_url": "web_url",
        "cabinet": "room",
        "location": "room",
        "former_owner": "fio",
        "storage_place": "storage_place",
    },
    "monitors": {
        "inventory_no": "inv_no",
        "name": "name",
        "model": "model",
        "serial_no": "serial",
        "mac": "mac",
        "owner": "fio",
        "former_owner": "fio",
        "cabinet": "room",
        "ke": "ke",
        "storage_place": "storage_place",
    },
    "phones": {
        "inventory_no": "inv_no",
        "serial_no": "serial",
        "model": "model",
        "imei": "imei",
        "mac": "mac",
        "phone_number": "phone_number",
        "cabinet": "room",
        "former_owner": "fio",
        "storage_place": "storage_place",
    },
}

#: Поля-ссылки: поле → (таблица, ключ, колонка номера записи).
REF_FIELDS: dict[str, dict[str, str]] = {
    "workplaces": {"user_login": "user_id"},
    "computers": {"reserved_for": "reserved_for_id"},
    "laptops": {"reserved_for": "reserved_for_id"},
    "printers": {"reserved_for": "reserved_for_id"},
    "monitors": {"reserved_for": "reserved_for_id"},
    "phones": {"reserved_for": "reserved_for_id"},
}


#: Колонки attr-таблицы: значение и служебные поля версии.
_ATTR_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {table} (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_{table}_current_value
    ON {table}(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_{table}_valid
    ON {table}(valid_from, valid_to);
"""


def ensure_attr_tables(conn: sqlite3.Connection) -> list[str]:
    """Создаёт отсутствующие таблицы `attr_<код>`.

    Состав берётся из ATTRS. Старые базы получают новые таблицы при первом
    запуске, свежие — при установке схемы.
    """
    created: list[str] = []
    for code in ATTRS:
        table = attr_table(code)
        if _table_exists(conn, table):
            existing = _columns(conn, table)
            for column in ATTR_EXTRA_COLUMNS:
                if column not in existing:
                    conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} TEXT"
                    )
            continue
        conn.executescript(_ATTR_TABLE_SQL.format(table=table))
        created.append(table)
    return created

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


def attr_column(code: str) -> str:
    """Имя колонки-ссылки на значение атрибута в таблице записи."""
    return _attr_column(code)


def resolve_cartridge(
    conn: sqlite3.Connection,
    model: str,
    user: str = "",
    moment: str | None = None,
) -> int | None:
    """Номер активной модели картриджа; новая строка — если её ещё нет."""
    text = str(model or "").strip()[:100]
    if not text:
        return None
    row = conn.execute(
        "SELECT cartridge_id FROM cartridges"
        " WHERE model = ? AND deleted = 0 ORDER BY cartridge_id LIMIT 1",
        (text,),
    ).fetchone()
    if row is not None:
        return int(row[0])
    cursor = conn.execute(
        "INSERT INTO cartridges(model, printer_model, comment, created_at,"
        " created_by, deleted) VALUES (?, '', '', ?, ?, 0)",
        (text, moment or now_utc(), user),
    )
    return int(cursor.lastrowid)


def code_for(entity: str, field: str) -> str | None:
    """Код атрибута для поля сущности (None — общего атрибута нет)."""
    return FIELD_ATTRS.get(str(entity), {}).get(str(field))


def entities_for(code: str) -> list[str]:
    """Сущности, у которых есть поле с этим атрибутом."""
    return [
        entity
        for entity, mapping in FIELD_ATTRS.items()
        if code in mapping.values()
    ]


def _columns(conn, table: str) -> set[str]:
    """Имена колонок таблицы (пустое множество, если таблицы нет)."""
    from db.introspect import table_columns

    return table_columns(conn, table)


def _table_exists(conn, table: str) -> bool:
    from db.introspect import table_exists

    return table_exists(conn, table)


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
    """Проверяет таблицы слоя и создаёт недостающие attr-таблицы."""
    ensure_attr_tables(conn)
    missing = [
        attr_table(code) for code in ATTRS
        if not _table_exists(conn, attr_table(code))
    ]
    if missing:
        raise sqlite3.OperationalError(
            "Нет таблиц атрибутов: " + ", ".join(missing)
        )


def _attr_column(code: str) -> str:
    return _COLUMN_NAMES.get(code, f"{code}_attr_id")


def refresh_registry(conn: sqlite3.Connection) -> int:
    """Дополняет реестр полей по описанию полей (utils.fields).

    Строки из db/schema.sql остаются как есть: их подписи и порядок —
    основные. Добавляются только недостающие пары «атрибут — тип».
    """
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
                    f"{field.name}_attr_id",
                    ATTRS[code],
                    _DATA_TYPES.get(code, "int" if field.kind == "int" else "text"),
                    1 if field.required else 0,
                    field.kind if field.kind in ("ip", "mac") else None,
                    order * 10,
                )
            )
    conn.executemany(
        "INSERT OR IGNORE INTO attr_registry"
        "(attr_table, entity_type, column_name, title, data_type,"
        " is_required, validator, sort_order)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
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


def link_value(
    conn: sqlite3.Connection, code: str, attr_id: int, entity_type: str
) -> None:
    """Отмечает значение как применимое к типу сущности."""
    conn.execute(
        "INSERT OR IGNORE INTO attr_applies(attr_table, attr_id, entity_type)"
        " VALUES (?, ?, ?)",
        (attr_table(code), int(attr_id), entity_type),
    )


def applies_types(conn: sqlite3.Connection, code: str, attr_id: int) -> list[str]:
    """Типы сущностей, к которым применимо значение."""
    rows = conn.execute(
        "SELECT entity_type FROM attr_applies"
        " WHERE attr_table = ? AND attr_id = ? ORDER BY entity_type",
        (attr_table(code), int(attr_id)),
    ).fetchall()
    return [str(row[0]) for row in rows]


def current_values(conn: sqlite3.Connection, code: str) -> list[tuple[int, str]]:
    """Актуальные версии значений атрибута: (id, значение)."""
    rows = conn.execute(
        f"SELECT id, value_text FROM {attr_table(code)}"
        " WHERE valid_to IS NULL ORDER BY value_text"
    ).fetchall()
    return [(int(row[0]), str(row[1])) for row in rows]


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
                    text = str(value).strip()
                    active = conn.execute(
                        f"SELECT id FROM {table}"
                        " WHERE value_text = ? AND valid_to IS NULL",
                        (text,),
                    ).fetchone()
                    if active is None:
                        # Значение удалено из справочника: не возвращаем его.
                        closed = conn.execute(
                            f"SELECT 1 FROM {table} WHERE value_text = ? LIMIT 1",
                            (text,),
                        ).fetchone()
                        if closed is not None:
                            continue
                    started = str(valid_from or now_utc())
                    attr_id = _value_id(
                        conn, table, text, started, str(author or "")
                    )
                    link_value(conn, code, attr_id, entity_type)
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
                link_value(conn, code, attr_id, entity_type)
                added += 1
    return added


def sync_cartridges(conn: sqlite3.Connection) -> int:
    """Совместимость: картриджи теперь живут только в таблице cartridges."""
    return 0


def ensure_attribute_layer(conn: sqlite3.Connection) -> dict[str, int]:
    """Создаёт слой атрибутов и дополняет его данными. Безопасно повторять."""
    for table in ensure_attr_tables(conn):
        logger.info("Создана таблица атрибута: %s", table)
    create_schema(conn)
    registry = refresh_registry(conn)
    statuses = refresh_status_applies(conn)
    counts = sync_entity_values(conn)
    counts["legacy"] = sync_legacy_dictionaries(conn)
    counts["cartridges"] = sync_cartridges(conn)
    counts["registry"] = registry
    counts["status_applies"] = statuses
    return counts


def migrate_attribute_layer(conn: sqlite3.Connection) -> dict[str, int]:
    """Шаг миграции схемы: тот же слой, с записью в журнал."""
    counts = ensure_attribute_layer(conn)
    logger.info(
        "Слой атрибутов: реестр %s, применимость статусов %s",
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
        link_value(conn, code, attr_id, entity_type)
    return attr_id


def store_record(
    conn: sqlite3.Connection,
    entity: str,
    values: dict,
    user: str = "",
    moment: str | None = None,
) -> int:
    """Записывает реквизиты записи в таблицы атрибутов.

    Вызывается из репозитория в той же транзакции, что и сохранение записи.
    Каждое непустое значение попадает в свою таблицу `attr_<код>` и получает
    применимость к типу сущности. Возвращает число записанных атрибутов.
    """
    mapping = FIELD_ATTRS.get(str(entity), {})
    entity_type = ENTITY_TYPE.get(str(entity), "")
    if not mapping or not entity_type:
        return 0
    if not _table_exists(conn, attr_table("model")):
        # Слой атрибутов ещё не создан: запись не должна падать.
        return 0
    stored = 0
    for field, code in mapping.items():
        text = str(values.get(field) or "").strip()
        if not text:
            continue
        resolve_value(conn, code, text, entity_type, user, moment)
        stored += 1
    return stored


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
