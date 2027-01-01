"""
Миграции схемы.

Версия 1 — исходная схема (РМ, ПК, принтеры, мониторы, связи).
Версия 2 — справочник пользователей, ноутбуки, телефоны, выдача техники
пользователям, разрешено несколько устройств одного типа на РМ.
Версия 3 — справочник статусов с областью применения (редактируется в GUI).
Версия 4 — справочник значений атрибутов (кнопка «…» в формах).
Версия 5 — колонка «Комментарий» у всех записей и у статусов.
Версия 6 — служебный статус «Удалён» и пометка удалённых строк справочника.
Версия 7 — реквизиты учётных таблиц: серийный номер у всей техники, кабинет,
ФИО, КЕ, профиль, даты и вывод из эксплуатации; MAC-адрес убран.
Версия 8 — комплект техники: аксессуары закрепляются за системным блоком.
Версия 9 — склад и гарантия в реквизитах техники, журнал обслуживания,
инвентаризация (сессии и отметки проверки), список активных пользователей.
Версия 10 — нормализованный слой атрибутов: таблица attr_<код> на каждый
атрибут, применимость значений (attr_applies) и статусов (status_applies),
реестр полей attr_registry. Данные переносятся автоматически при запуске.
Версия 11 — старые справочники по сущностям (dict_<сущность>_<поле>,
`dictionaries`, `attribute_values`) удаляются: значения живут в общих
таблицах attr_<код> без привязки к типу устройства.
Версия 16 — память фильтров: последние условия поиска по разделу и логину.
Версия 17 — безопасность: сеансы веб-версии, ограничение подбора пароля,
журнал входов и событий учётных записей, история паролей, обязательная
смена пароля и параметры хеша в записи.
Версия 18 — статус антивирусной проверки вложений.
Версия 19 — картриджи принтеров (таблица cartridges), замена картриджа и
признак «исполнитель — сотрудник» в журнале обслуживания, ключевое слово
для сброса забытого пароля у учётной записи.
Версия 20 — совместимые картриджи принтера (таблица printer_cartridges) и
настройка «разрешён сброс пароля администратором» у учётной записи.
Версия 21 — убрана таблица attr_cartridge_model: принтер ссылается на
модель картриджа из cartridges; у картриджей мягкое удаление, появилась
таблица сохранённых условий поиска saved_filters (по пользователю).
Версия 22 — триггеры SQLite: журналы auth_events и login_attempts только
дополняются, правка и удаление запрещены на уровне базы.
Версия 23 — дополнительные поля значений справочников: комментарий,
производитель, оператор, тип собственности.
Версия 24 — MAC у ПК, черновики (is_draft) и дата производства только
месяц и год.
Версия 25 — device_id в журнале действий.
Версия 26 — граф связей между КЕ: ci_relation_types, ci_relationships_data.
Версия 27 — иерархия подразделений и локаций: departments, locations.
Версия 28 — ITSM-контур: рабочие группы, SLA, тикеты HD/INC/CHG.
Версия 29 — роль заявителя requester, привязка к users_data и шаблоны портала.
Версия 36 — MAC-адрес у всей техники: единый формат хранения AA:BB:CC:DD:EE:FF.
Версия 37 — справочник моделей device_models и совместимые картриджи модели
принтера device_model_cartridges.
Версия 40 — ITSM-таблицы исключены из схемы новых БД; в существующих БД
они остаются архивом и не удаляются.

Каждый шаг — либо SQL-текст, либо функция(conn). Функции нужны там, где
решение зависит от состояния БД: добавить колонку только при её отсутствии,
пересобрать таблицу только при старом CHECK-ограничении.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from typing import Callable

from utils.timeutil import next_after

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 41


def current_version(conn: sqlite3.Connection) -> int:
    """Максимальная применённая версия схемы (0 — таблицы ещё нет)."""
    try:
        row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    except sqlite3.Error:
        return 0
    return int(row[0]) if row and row[0] is not None else 0


def set_version(conn: sqlite3.Connection, version: int) -> None:
    """Записывает применённую версию схемы."""
    conn.execute("INSERT INTO schema_version(version) VALUES (?)", (version,))


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """Имена колонок таблицы (пустое множество, если таблицы нет)."""
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    except sqlite3.Error:
        return set()
    return {str(row[1]) for row in rows}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    """Есть ли таблица в базе."""
    return bool(_table_sql(conn, table))


def _table_sql(conn: sqlite3.Connection, table: str) -> str:
    """SQL-определение таблицы из sqlite_master (для проверки CHECK)."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return str(row[0] or "") if row else ""


#: Пересоздание workplace_equipment под новый перечень типов.
#: SQLite не умеет менять CHECK, поэтому таблица собирается заново с теми же
#: данными; индексы создаются после переименования.
_REBUILD_WORKPLACE_EQUIPMENT = """
CREATE TABLE workplace_equipment_new (
    row_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    workplace_code  TEXT NOT NULL,
    equipment_type  TEXT NOT NULL
                    CHECK (equipment_type IN ('pc','laptop','printer','monitor','phone')),
    equipment_no    TEXT NOT NULL,
    valid_from      TEXT NOT NULL,
    valid_to        TEXT,
    comment         TEXT,
    created_by      TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
INSERT INTO workplace_equipment_new
    (row_id, workplace_code, equipment_type, equipment_no, valid_from,
     valid_to, comment, created_by)
SELECT row_id, workplace_code, equipment_type, equipment_no, valid_from,
       valid_to, comment, created_by
FROM workplace_equipment;
DROP TABLE workplace_equipment;
ALTER TABLE workplace_equipment_new RENAME TO workplace_equipment;
CREATE UNIQUE INDEX IF NOT EXISTS ux_wp_equipment_pair
    ON workplace_equipment(workplace_code, equipment_type, equipment_no)
    WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_equipment_active_owner
    ON workplace_equipment(equipment_type, equipment_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_wp_equipment_history
    ON workplace_equipment(workplace_code, equipment_type, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_wp_equipment_device
    ON workplace_equipment(equipment_type, equipment_no, valid_from DESC);
"""


def _migrate_v2(conn: sqlite3.Connection) -> None:
    """Справочник пользователей и множественные устройства."""
    # 1. Колонка «ответственный пользователь» на рабочем месте.
    if _table_exists(conn, "workplaces") and "user_login" not in _columns(conn, "workplaces"):
        logger.info("Миграция v2: добавляю workplaces.user_login")
        conn.execute("ALTER TABLE workplaces ADD COLUMN user_login TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_workplaces_user"
            " ON workplaces(user_login) WHERE valid_to IS NULL"
        )

    # 2. Старое ограничение типов техники не знает ноутбуков и телефонов.
    table_sql = _table_sql(conn, "workplace_equipment")
    if table_sql and "'phone'" not in table_sql:
        logger.info("Миграция v2: пересобираю workplace_equipment")
        conn.executescript(_REBUILD_WORKPLACE_EQUIPMENT)

    # 3. Старый уникальный индекс запрещал второй монитор на РМ.
    conn.execute("DROP INDEX IF EXISTS ux_wp_equipment_active")

    # 4. Новые связи пользователь — техника.
    if _table_exists(conn, "user_equipment"):
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_user_equipment_pair"
            " ON user_equipment(user_login, equipment_type, equipment_no)"
            " WHERE valid_to IS NULL"
        )


def repair_partial_migration(conn: sqlite3.Connection) -> list[str]:
    """Доводит прерванную миграцию до целого состояния.

    Если прошлый запуск упал посреди пересборки workplace_equipment, в базе
    остаётся таблица workplace_equipment_new без основной. Возвращаем данные
    на место, чтобы они не потерялись.
    """
    actions: list[str] = []
    tables = {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    new_table, main_table = "workplace_equipment_new", "workplace_equipment"
    if new_table not in tables:
        return actions
    if main_table not in tables:
        conn.execute(f"ALTER TABLE {new_table} RENAME TO {main_table}")
        actions.append(f"{new_table} восстановлена как {main_table}")
    else:
        conn.execute(f"INSERT OR IGNORE INTO {main_table} SELECT * FROM {new_table}")
        conn.execute(f"DROP TABLE {new_table}")
        actions.append(f"данные {new_table} перенесены в {main_table}")
    return actions


#: Справочник статусов: таблица, индекс и начальное заполнение.
#: INSERT OR IGNORE не трогает статусы, которые пользователь уже правил.
_SCHEMA_V3_STATUSES = """
CREATE TABLE IF NOT EXISTS statuses (
    status_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT NOT NULL UNIQUE,
    label         TEXT NOT NULL,
    applies_to    TEXT NOT NULL DEFAULT 'all'
                  CHECK (applies_to IN ('equipment','user','workplace','all')),
    sort_order    INTEGER NOT NULL DEFAULT 0,
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_statuses_scope
    ON statuses(applies_to, sort_order);
INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order) VALUES
    ('active',      'Активен',   'all',       10),
    ('repair',      'В ремонте', 'equipment', 20),
    ('storage',     'На складе', 'equipment', 30),
    ('written_off', 'Списан',    'equipment', 40),
    ('works',       'Работает',  'user',      50),
    ('fired',       'Уволен',    'user',      60);
"""


#: Справочник значений атрибутов: значения, добавленные кнопкой «…» в форме.
_SCHEMA_V4_ATTRIBUTE_VALUES = """
CREATE TABLE IF NOT EXISTS attribute_values (
    value_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    entity        TEXT NOT NULL,
    field         TEXT NOT NULL,
    value         TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attribute_values
    ON attribute_values(entity, field, value);
"""


#: Таблицы, которым нужен комментарий: записи учёта и статусы.
_COMMENT_TABLES = (
    "workplaces",
    "users",
    "computers",
    "laptops",
    "printers",
    "monitors",
    "phones",
    "statuses",
)


def _migrate_v5(conn: sqlite3.Connection) -> None:
    """Добавляет колонку «Комментарий» только там, где её ещё нет."""
    for table in _COMMENT_TABLES:
        if not _table_exists(conn, table):
            continue
        if "comment" in _columns(conn, table):
            continue
        logger.info("Миграция v5: добавляю %s.comment", table)
        conn.execute(f"ALTER TABLE {table} ADD COLUMN comment TEXT")


def _migrate_v6(conn: sqlite3.Connection) -> None:
    """Служебный статус «Удалён» и пометка удалённых строк справочника."""
    columns = _columns(conn, "statuses")
    if "is_system" not in columns:
        logger.info("Миграция v6: добавляю statuses.is_system")
        conn.execute(
            "ALTER TABLE statuses ADD COLUMN is_system INTEGER NOT NULL DEFAULT 0"
        )
    if "deleted" not in columns:
        logger.info("Миграция v6: добавляю statuses.deleted")
        conn.execute(
            "ALTER TABLE statuses ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0"
        )
    conn.execute(
        "INSERT OR IGNORE INTO statuses"
        "(code, label, applies_to, sort_order, is_system)"
        " VALUES ('deleted', 'Удалён', 'all', 900, 1)"
    )


#: Новые реквизиты версии 7: таблица → (колонка, тип SQL).
_V7_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "computers": (
        ("name", "TEXT"),
        ("serial_no", "TEXT"),
        ("owner", "TEXT"),
        ("cabinet", "TEXT"),
        ("profile_url", "TEXT"),
        ("manufacture_date", "TEXT"),
        ("inventory_date", "TEXT"),
        ("ke", "TEXT"),
        ("decommissioned_on", "TEXT"),
    ),
    "laptops": (
        ("name", "TEXT"),
        ("owner", "TEXT"),
        ("cabinet", "TEXT"),
        ("profile_url", "TEXT"),
        ("manufacture_date", "TEXT"),
        ("inventory_date", "TEXT"),
        ("ke", "TEXT"),
        ("decommissioned_on", "TEXT"),
    ),
    "printers": (
        ("name", "TEXT"),
        ("host_name", "TEXT"),
        ("manufacture_date", "TEXT"),
        ("location", "TEXT"),
        ("cabinet", "TEXT"),
        ("web_url", "TEXT"),
        ("serial_no", "TEXT"),
        ("page_count", "INTEGER"),
        ("inventory_date", "TEXT"),
        ("decommissioned_on", "TEXT"),
    ),
    "monitors": (
        ("cabinet", "TEXT"),
        ("manufacture_date", "TEXT"),
        ("owner", "TEXT"),
        ("ke", "TEXT"),
        ("decommissioned_on", "TEXT"),
    ),
    "phones": (
        ("serial_no", "TEXT"),
        ("cabinet", "TEXT"),
        ("decommissioned_on", "TEXT"),
    ),
    "users": (
        ("cabinet", "TEXT"),
        ("ke", "TEXT"),
        ("profile_url", "TEXT"),
    ),
}


def _migrate_v7(conn: sqlite3.Connection) -> None:
    """Новые реквизиты учётных таблиц; MAC-адрес убирается из техники."""
    for table, columns in _V7_COLUMNS.items():
        if not _table_exists(conn, table):
            continue
        existing = _columns(conn, table)
        for name, kind in columns:
            if name in existing:
                continue
            logger.info("Миграция v7: добавляю %s.%s", table, name)
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    # MAC-адрес больше не ведётся. Старая версия SQLite не умеет DROP COLUMN:
    # тогда колонка остаётся пустой и просто не используется.
    for table in ("computers", "laptops"):
        if "mac" not in _columns(conn, table):
            continue
        try:
            conn.execute(f"ALTER TABLE {table} DROP COLUMN mac")
        except sqlite3.Error:
            logger.warning(
                "Миграция v7: не удалось удалить %s.mac, колонка останется неиспользуемой",
                table,
            )


#: Комплект техники (аксессуары основного устройства).
_SCHEMA_V8_KIT = """
CREATE TABLE IF NOT EXISTS equipment_kit (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_type   TEXT NOT NULL
                  CHECK (device_type IN ('pc','laptop','printer','monitor','phone')),
    device_no     TEXT NOT NULL,
    part_type     TEXT NOT NULL
                  CHECK (part_type IN ('pc','laptop','printer','monitor','phone')),
    part_no       TEXT NOT NULL,
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_kit_part
    ON equipment_kit(part_type, part_no) WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_kit_pair
    ON equipment_kit(device_type, device_no, part_type, part_no)
    WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_kit_device
    ON equipment_kit(device_type, device_no, valid_from DESC);
"""


#: Версия 9: склад, гарантия, обслуживание и инвентаризация.
_V9_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    table: (
        ("warranty_until", "TEXT"),
        ("storage_place", "TEXT"),
        ("reserved_for", "TEXT"),
    )
    for table in ("computers", "laptops", "printers", "monitors", "phones")
}


def _migrate_v9(conn: sqlite3.Connection) -> None:
    """Новые колонки техники и таблицы обслуживания и инвентаризации."""
    for table, columns in _V9_COLUMNS.items():
        if not _table_exists(conn, table):
            continue
        existing = _columns(conn, table)
        for name, kind in columns:
            if name in existing:
                continue
            logger.info("Миграция v9: добавляю %s.%s", table, name)
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    conn.executescript(_SCHEMA_V9)
    _migrate_v9_dictionaries(conn)


#: Реестр справочников и SQL-шаблон таблицы одного атрибута.
_SCHEMA_V9_DICT_REGISTRY = """
CREATE TABLE IF NOT EXISTS dictionaries (
    dict_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    entity      TEXT NOT NULL,
    field       TEXT NOT NULL,
    table_name  TEXT NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    created_by  TEXT NOT NULL DEFAULT '',
    UNIQUE (entity, field)
);
"""


def _migrate_v9_dictionaries(conn: sqlite3.Connection) -> None:
    """Своя таблица-справочник для каждого атрибута.

    Раньше значения всех атрибутов лежали в одной таблице attribute_values.
    Теперь у каждого поля своя таблица (dict_computers_model,
    dict_users_department…), а реестр dictionaries говорит, какая таблица
    к какому полю относится. Старые значения переносятся в новые таблицы.
    """
    # Ленивый импорт: utils.fields не зависит от БД.
    from utils.fields import FIELDS as ALL_FIELDS
    from utils.fields import dictionary_fields, dictionary_table

    conn.executescript(_SCHEMA_V9_DICT_REGISTRY)
    now = "2026-01-01T00:00:00Z"
    for entity in ALL_FIELDS:
        for field in dictionary_fields(entity):
            table = dictionary_table(entity, field.name)
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {table} ("
                " value TEXT PRIMARY KEY,"
                " label TEXT,"
                " sort_order INTEGER NOT NULL DEFAULT 0,"
                " created_at TEXT NOT NULL,"
                " created_by TEXT NOT NULL DEFAULT '')"
            )
            conn.execute(
                "INSERT OR IGNORE INTO dictionaries"
                "(entity, field, table_name, title, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (entity, field.name, table, f"{field.label} ({entity})", now),
            )

    # Перенос старых значений, если таблица прошлой версии есть.
    if "attribute_values" not in {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }:
        return
    for row in conn.execute(
        "SELECT entity, field, value, created_by, created_at FROM attribute_values"
    ).fetchall():
        entity, field, value, author, created_at = row
        try:
            from utils.fields import field_map

            if entity not in ALL_FIELDS or field not in field_map(entity):
                continue
            table = dictionary_table(str(entity), str(field))
            conn.execute(
                f"INSERT OR IGNORE INTO {table}"
                "(value, label, sort_order, created_at, created_by)"
                " VALUES (?, ?, 0, ?, ?)",
                (str(value), str(value), str(created_at or now), str(author or "")),
            )
        except sqlite3.Error:
            logger.warning(
                "Миграция v9: значение %s.%s=%s не перенесено", entity, field, value
            )


#: Журнал обслуживания, сессии инвентаризации и активные пользователи.
_SCHEMA_V9 = """
CREATE TABLE IF NOT EXISTS service_jobs (
    job_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_type   TEXT NOT NULL
                  CHECK (device_type IN ('pc','laptop','printer','monitor','phone')),
    device_no     TEXT NOT NULL,
    job_date      TEXT NOT NULL,
    kind          TEXT NOT NULL DEFAULT 'repair',
    description   TEXT,
    cost          REAL,
    performed_by  TEXT,
    created_at    TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_service_jobs_device
    ON service_jobs(device_type, device_no, job_date DESC);

CREATE TABLE IF NOT EXISTS inventory_sessions (
    session_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT NOT NULL,
    scope         TEXT,
    started_at    TEXT NOT NULL,
    closed_at     TEXT,
    created_by    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS inventory_checks (
    check_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id     INTEGER NOT NULL,
    equipment_type TEXT NOT NULL
                   CHECK (equipment_type IN ('pc','laptop','printer','monitor','phone')),
    equipment_no   TEXT NOT NULL,
    workplace_code TEXT,
    result         TEXT NOT NULL DEFAULT 'ok'
                   CHECK (result IN ('ok','missing','extra')),
    checked_at     TEXT NOT NULL,
    checked_by     TEXT NOT NULL DEFAULT '',
    comment        TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_inventory_check
    ON inventory_checks(session_id, equipment_type, equipment_no);
CREATE INDEX IF NOT EXISTS ix_inventory_checks_session
    ON inventory_checks(session_id, result);

CREATE TABLE IF NOT EXISTS app_sessions (
    session_id  TEXT PRIMARY KEY,
    user_login  TEXT NOT NULL,
    host_name   TEXT NOT NULL DEFAULT '',
    started_at  TEXT NOT NULL,
    heartbeat   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_app_sessions_heartbeat
    ON app_sessions(heartbeat DESC);
"""


def _migrate_v10(conn: sqlite3.Connection) -> None:
    """Слой атрибутов: таблицы, реестр полей и применимость.

    Значения из колонок сущностей переносит `db.attrs.ensure_attribute_layer`
    при каждом запуске: она дописывает только новые значения.
    """
    from db.attrs import create_schema, refresh_registry, refresh_status_applies

    create_schema(conn)
    refresh_registry(conn)
    refresh_status_applies(conn)


def _migrate_v11(conn: sqlite3.Connection) -> None:
    """Удаляет справочники по сущностям: остаются общие таблицы attr_<код>.

    Сначала значения старых таблиц переносятся в attr_<код>, потом таблицы
    `dict_<сущность>_<поле>`, реестр `dictionaries` и `attribute_values`
    удаляются. Имена таблиц берутся из sqlite_master, а не из кода: в старой
    базе их набор зависит от версии.
    """
    from db.attrs import sync_legacy_dictionaries

    moved = sync_legacy_dictionaries(conn)
    if moved:
        logger.info("Миграция v11: перенесено значений из старых справочников: %s", moved)
    names = [
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND (name LIKE 'dict\\_%' ESCAPE '\\' OR name IN"
            " ('dictionaries', 'attribute_values'))"
        )
    ]
    for name in names:
        conn.execute(f'DROP TABLE IF EXISTS "{name}"')
    if names:
        logger.info("Миграция v11: удалено таблиц справочников: %s", len(names))


_SCHEMA_V12_DEVICES = """
CREATE TABLE IF NOT EXISTS devices (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_type   TEXT NOT NULL
                  CHECK (device_type IN ('pc','laptop','printer','monitor','phone')),
    inventory_no  TEXT NOT NULL,
    name          TEXT,
    model         TEXT,
    cpu           TEXT,
    ram_gb        INTEGER,
    disk_gb       INTEGER,
    os            TEXT,
    ip            TEXT,
    serial_no     TEXT,
    owner         TEXT,
    cabinet       TEXT,
    profile_url   TEXT,
    host_name     TEXT,
    manufacture_date TEXT,
    inventory_date   TEXT,
    ke            TEXT,
    decommissioned_on TEXT,
    location      TEXT,
    web_url       TEXT,
    page_count    INTEGER,
    cartridge_model TEXT,
    diagonal      REAL,
    phone_number  TEXT,
    imei          TEXT,
    warranty_until TEXT,
    storage_place  TEXT,
    reserved_for   TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (ram_gb IS NULL OR ram_gb > 0),
    CHECK (disk_gb IS NULL OR disk_gb > 0),
    CHECK (diagonal IS NULL OR diagonal > 0),
    CHECK (page_count IS NULL OR page_count >= 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_devices_current
    ON devices(inventory_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_devices_history
    ON devices(inventory_no, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_devices_valid_to
    ON devices(inventory_no, valid_to);
CREATE INDEX IF NOT EXISTS ix_devices_type
    ON devices(device_type, valid_to);
"""

#: Код вида устройства → сущность с описанием полей (и имя старой таблицы).
DEVICE_ENTITY_TABLES: dict[str, str] = {
    "pc": "computers",
    "laptop": "laptops",
    "printer": "printers",
    "monitor": "monitors",
    "phone": "phones",
}

#: Старые таблицы техники → код вида устройства в devices.
LEGACY_DEVICE_TABLES: dict[str, str] = {
    table: code for code, table in DEVICE_ENTITY_TABLES.items()
}

#: Колонки таблицы devices (без row_id и device_type).
DEVICE_COLUMNS: tuple[str, ...] = (
    "inventory_no", "name", "model", "cpu", "ram_gb", "disk_gb", "os", "ip",
    "serial_no", "owner", "cabinet", "profile_url", "host_name",
    "manufacture_date", "inventory_date", "ke", "decommissioned_on",
    "location", "web_url", "page_count", "cartridge_model", "diagonal",
    "phone_number", "imei", "warranty_until", "storage_place", "reserved_for",
    "status", "comment", "valid_from", "valid_to", "created_by",
)


def _migrate_v12(conn: sqlite3.Connection) -> None:
    """Сводит пять таблиц техники в одну таблицу devices.

    Строки переносятся как есть: valid_from/valid_to сохраняются, история
    не меняется. Связи хранят инвентарный номер, поэтому row_id выдаются
    заново. Свежая база создана по новой схеме: старых таблиц нет, шаг
    пропускается. Повторный запуск безопасен.
    """
    if not any(_table_exists(conn, name) for name in LEGACY_DEVICE_TABLES):
        return
    conn.executescript(_SCHEMA_V12_DEVICES)
    for table, device_type in LEGACY_DEVICE_TABLES.items():
        if not _table_exists(conn, table):
            continue
        present = {
            str(item[1])
            for item in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        columns = [name for name in DEVICE_COLUMNS if name in present]
        names = ", ".join(["device_type"] + columns)
        values = ", ".join(columns)
        conn.execute(
            f"INSERT INTO devices ({names}) SELECT ?, {values} FROM {table}",
            (device_type,),
        )
        conn.execute(f"DROP TABLE {table}")
        logger.info("Миграция v12: %s перенесена в devices", table)


def _ids_by_key(
    conn: sqlite3.Connection, table: str, key: str,
    where: str = "", params: tuple = (),
) -> dict[str, int]:
    """Стабильный номер записи: минимальный row_id среди версий ключа."""
    sql = f"SELECT {key}, MIN(row_id) FROM {table} WHERE {key} IS NOT NULL"
    if where:
        sql += f" AND {where}"
    sql += f" GROUP BY {key}"
    return {str(value): int(mid) for value, mid in conn.execute(sql, params)}


def _legacy_cartridge_id(
    conn: sqlite3.Connection, model: str, author: str, moment: str
) -> int | None:
    """Модель картриджа старой базы → номер в таблице cartridges."""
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
        " created_by, deleted) VALUES (?, '', 'Перенесено из старой базы',"
        " ?, ?, 0)",
        (text, moment, author),
    )
    return int(cursor.lastrowid)


def _convert_rows(
    conn: sqlite3.Connection,
    entity: str,
    old_table: str,
    new_table: str,
    id_column: str,
    key_field: str,
    device_type: str = "",
    where: str = "",
    params: tuple = (),
    drop: bool = True,
) -> int:
    """Переносит строки старой таблицы в новую: текст → номера значений.

    Правило одно для пользователей, РМ и всех видов техники: ключ записи
    даёт постоянный номер, реквизит — номер значения attr-таблицы, ссылка
    на пользователя — номер пользователя.
    """
    if not _table_exists(conn, old_table):
        return 0
    from db.attrs import ENTITY_TYPE, FIELD_ATTRS, REF_FIELDS, resolve_value
    from db.keys import user_id
    from utils.fields import FIELDS

    attr_map = FIELD_ATTRS.get(entity, {})
    ref_map = REF_FIELDS.get(entity, {})
    type_code = ENTITY_TYPE.get(entity, "")
    ids = _ids_by_key(conn, old_table, key_field, where, params)
    sql = f"SELECT * FROM {old_table}" + (f" WHERE {where}" if where else "")
    rows = conn.execute(sql, params).fetchall()
    copied = 0
    for row in rows:
        data = dict(row)
        key = str(data.get(key_field) or "")
        if key not in ids:
            continue
        made = str(data.get("valid_from") or "2026-01-01T00:00:00Z")
        author = str(data.get("created_by") or "")
        columns: list[str] = ["row_id", id_column]
        values: list = [int(data["row_id"]), ids[key]]
        if device_type:
            columns.append("device_type")
            values.append(device_type)
        for field in FIELDS[entity]:
            name = field.name
            text = data.get(name)
            if name in ref_map:
                columns.append(ref_map[name])
                values.append(user_id(conn, str(text or ""), required=False))
            elif name in attr_map:
                note = str(text or "").strip()
                columns.append(f"{name}_attr_id")
                values.append(
                    resolve_value(conn, attr_map[name], note, type_code,
                                  author, made)
                    if note else None
                )
            elif name == "cartridge_model" and entity == "printers":
                # Старый текст картриджа принтера — сразу в cartridges.
                note = str(text or "").strip()
                columns.append("cartridge_id")
                values.append(
                    _legacy_cartridge_id(conn, note, author, made)
                    if note else None
                )
            elif name in data:
                columns.append(name)
                values.append(data[name])
        # Служебные колонки, которых нет в описании полей.
        for name in ("status", "comment", "valid_from", "valid_to", "created_by"):
            if name in data and name not in columns:
                columns.append(name)
                values.append(data[name])
        marks = ", ".join("?" for _ in columns)
        conn.execute(
            f"INSERT INTO {new_table} ({', '.join(columns)}) VALUES ({marks})"
            " ON CONFLICT(row_id) DO NOTHING",
            values,
        )
        copied += 1
    if drop:
        conn.execute(f"DROP TABLE {old_table}")
    logger.info("Миграция v13: %s → %s, записей %s", old_table, new_table, copied)
    return copied


def _link_map(conn: sqlite3.Connection, sql: str) -> dict[str, int]:
    """Карта «текстовый ключ → номер записи»."""
    return {str(key): int(value) for key, value in conn.execute(sql).fetchall()}


def _convert_links(conn: sqlite3.Connection) -> None:
    """Переводит связи на номера устройств, пользователей и РМ.

    Старые таблицы связей могли создать ещё прошлые миграции (на свежей
    базе они пустые): каждая обрабатывается отдельно и удаляется.
    """
    wp_ids = _link_map(
        conn,
        "SELECT v.value_text, w.workplace_id FROM workplaces_data w"
        " JOIN attr_workplace_code v ON v.id = w.code_attr_id"
        " WHERE w.valid_to IS NULL",
    )
    dev_ids = _link_map(
        conn,
        "SELECT v.value_text, d.device_id FROM devices_data d"
        " JOIN attr_inv_no v ON v.id = d.inventory_no_attr_id"
        " WHERE d.valid_to IS NULL",
    )
    user_ids = _link_map(
        conn,
        "SELECT v.value_text, u.user_id FROM users_data u"
        " JOIN attr_login v ON v.id = u.login_attr_id"
        " WHERE u.valid_to IS NULL",
    )

    if _table_exists(conn, "workplace_equipment"):
        rows = conn.execute("SELECT * FROM workplace_equipment").fetchall()
        for row in rows:
            data = dict(row)
            wp = wp_ids.get(str(data.get("workplace_code") or ""))
            dev = dev_ids.get(str(data.get("equipment_no") or ""))
            if wp is None or dev is None:
                logger.warning(
                    "Миграция v13: размещение %s/%s не найдено, строка пропущена",
                    data.get("workplace_code"), data.get("equipment_no"),
                )
                continue
            conn.execute(
                "INSERT INTO workplace_equipment_data(row_id, workplace_id,"
                " device_id, valid_from, valid_to, comment, created_by)"
                " VALUES (?,?,?,?,?,?,?)",
                (int(data["row_id"]), wp, dev, data.get("valid_from"),
                 data.get("valid_to"), data.get("comment"), data.get("created_by") or ""),
            )
        conn.execute("DROP TABLE workplace_equipment")
        logger.info("Миграция v13: размещений перенесено %s", len(rows))

    if _table_exists(conn, "user_equipment"):
        rows = conn.execute("SELECT * FROM user_equipment").fetchall()
        for row in rows:
            data = dict(row)
            user = user_ids.get(str(data.get("user_login") or ""))
            dev = dev_ids.get(str(data.get("equipment_no") or ""))
            if user is None or dev is None:
                logger.warning(
                    "Миграция v13: выдача %s/%s не найдена, строка пропущена",
                    data.get("user_login"), data.get("equipment_no"),
                )
                continue
            conn.execute(
                "INSERT INTO user_equipment_data(row_id, user_id, device_id,"
                " relation, valid_from, valid_to, comment, created_by)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (int(data["row_id"]), user, dev, data.get("relation") or "owner",
                 data.get("valid_from"), data.get("valid_to"),
                 data.get("comment"), data.get("created_by") or ""),
            )
        conn.execute("DROP TABLE user_equipment")
        logger.info("Миграция v13: выдач перенесено %s", len(rows))

    if _table_exists(conn, "equipment_kit"):
        rows = conn.execute("SELECT * FROM equipment_kit").fetchall()
        for row in rows:
            data = dict(row)
            dev = dev_ids.get(str(data.get("device_no") or ""))
            part = dev_ids.get(str(data.get("part_no") or ""))
            if dev is None or part is None:
                continue
            conn.execute(
                "INSERT INTO equipment_kit_data(row_id, device_id, part_id,"
                " comment, valid_from, valid_to, created_by)"
                " VALUES (?,?,?,?,?,?,?)",
                (int(data["row_id"]), dev, part, data.get("comment"),
                 data.get("valid_from"), data.get("valid_to"),
                 data.get("created_by") or ""),
            )
        conn.execute("DROP TABLE equipment_kit")
        logger.info("Миграция v13: комплектов перенесено %s", len(rows))

    if _table_exists(conn, "service_jobs"):
        rows = conn.execute("SELECT * FROM service_jobs").fetchall()
        for row in rows:
            data = dict(row)
            dev = dev_ids.get(str(data.get("device_no") or ""))
            if dev is None:
                continue
            conn.execute(
                "INSERT INTO service_jobs_data(job_id, device_id, job_date, kind,"
                " description, cost, performed_by, created_at, created_by)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (int(data["job_id"]), dev, data.get("job_date"),
                 data.get("kind") or "repair", data.get("description"),
                 data.get("cost"), data.get("performed_by"),
                 data.get("created_at"), data.get("created_by") or ""),
            )
        conn.execute("DROP TABLE service_jobs")
        logger.info("Миграция v13: работ перенесено %s", len(rows))

    if _table_exists(conn, "inventory_checks"):
        rows = conn.execute("SELECT * FROM inventory_checks").fetchall()
        for row in rows:
            data = dict(row)
            dev = dev_ids.get(str(data.get("equipment_no") or ""))
            if dev is None:
                continue
            wp = wp_ids.get(str(data.get("workplace_code") or ""))
            conn.execute(
                "INSERT INTO inventory_checks_data(check_id, session_id,"
                " device_id, workplace_id, result, checked_at, checked_by, comment)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (int(data["check_id"]), int(data["session_id"]), dev, wp,
                 data.get("result") or "ok", data.get("checked_at"),
                 data.get("checked_by") or "", data.get("comment")),
            )
        conn.execute("DROP TABLE inventory_checks")
        logger.info("Миграция v13: отметок инвентаризации %s", len(rows))


def _migrate_v13(conn: sqlite3.Connection) -> None:
    """Нормализация: реквизиты — номера значений, связи — номера записей.

    Свежая база уже создана по новой схеме: старых таблиц нет, остаётся
    только создать недостающие attr-таблицы.
    """
    from db.attrs import ensure_attr_tables

    ensure_attr_tables(conn)
    _convert_rows(conn, "users", "users", "users_data", "user_id", "login")
    _convert_rows(
        conn, "workplaces", "workplaces", "workplaces_data",
        "workplace_id", "code",
    )
    if _table_exists(conn, "devices"):
        for device_type, entity in DEVICE_ENTITY_TABLES.items():
            _convert_rows(
                conn, entity, "devices", "devices_data", "device_id",
                "inventory_no", device_type=device_type,
                where="device_type = ?", params=(device_type,), drop=False,
            )
        conn.execute("DROP TABLE devices")
    _convert_links(conn)


def _migrate_v14(conn: sqlite3.Connection) -> None:
    """Описания всех таблиц, колонок и представлений — в таблицу schema_docs."""
    from db.schema_docs import ensure_schema_docs

    count = ensure_schema_docs(conn)
    logger.info("Миграция v14: описаний схемы записано %s", count)


#: Учётные записи, вложения и учёт программ с лицензиями.
#: Роль и пароль теперь в базе: config.json её больше не задаёт.
_SCHEMA_V15_ACCOUNTS = """
CREATE TABLE IF NOT EXISTS app_users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT NOT NULL UNIQUE,
    full_name     TEXT,
    department    TEXT,
    role          TEXT NOT NULL DEFAULT 'viewer'
                  CHECK (role IN ('admin','editor','viewer')),
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    last_login    TEXT
);

CREATE TABLE IF NOT EXISTS attachments (
    attachment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity        TEXT NOT NULL,
    entity_key    TEXT NOT NULL,
    file_name     TEXT NOT NULL,
    stored_name   TEXT NOT NULL UNIQUE,
    caption       TEXT,
    size          INTEGER,
    created_at    TEXT NOT NULL,
    created_by    TEXT
);
CREATE INDEX IF NOT EXISTS ix_attachments_entity
    ON attachments(entity, entity_key);

CREATE TABLE IF NOT EXISTS software (
    software_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    vendor      TEXT,
    kind        TEXT,
    notes       TEXT,
    is_active   INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    created_by  TEXT,
    UNIQUE (name, vendor)
);

CREATE TABLE IF NOT EXISTS licenses (
    license_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    software_id   INTEGER NOT NULL
                  REFERENCES software(software_id) ON DELETE CASCADE,
    license_key   TEXT,
    seats         INTEGER NOT NULL DEFAULT 1
                  CHECK (seats >= 0),
    valid_until   TEXT,
    purchase_date TEXT,
    notes         TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    created_by    TEXT
);
CREATE INDEX IF NOT EXISTS ix_licenses_software
    ON licenses(software_id);

CREATE TABLE IF NOT EXISTS license_devices (
    license_device_id INTEGER PRIMARY KEY AUTOINCREMENT,
    license_id        INTEGER NOT NULL
                      REFERENCES licenses(license_id) ON DELETE CASCADE,
    device_type       TEXT NOT NULL
                      CHECK (device_type IN
                        ('pc','laptop','printer','monitor','phone')),
    inventory_no      TEXT NOT NULL,
    assigned_at       TEXT NOT NULL,
    created_by        TEXT,
    UNIQUE (license_id, device_type, inventory_no)
);
CREATE INDEX IF NOT EXISTS ix_license_devices_license
    ON license_devices(license_id);
"""


def _migrate_v15(conn: sqlite3.Connection) -> None:
    """Вход по паролю (роль в базе), вложения и учёт лицензий."""
    conn.executescript(_SCHEMA_V15_ACCOUNTS)
    logger.info("Миграция v15: таблицы учётных записей, вложений и лицензий")


_SCHEMA_V16_FILTER_STATE = """
CREATE TABLE IF NOT EXISTS filter_state (
    entity      TEXT NOT NULL,
    login       TEXT NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (entity, login)
);
"""


def _migrate_v16(conn: sqlite3.Connection) -> None:
    """Память фильтров: последние условия поиска по разделу и логину."""
    conn.executescript(_SCHEMA_V16_FILTER_STATE)
    logger.info("Миграция v16: таблица filter_state")


#: Версия 17: сеансы веб-версии, журнал входов и событий учётных записей,
#: история паролей и поля парольной политики в app_users.
_SCHEMA_V17_SECURITY = """
CREATE TABLE IF NOT EXISTS web_sessions (
    session_id  TEXT PRIMARY KEY,
    login       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    address     TEXT,
    user_agent  TEXT,
    csrf_token  TEXT NOT NULL DEFAULT '',
    revoked     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_web_sessions_login
    ON web_sessions(login);
CREATE INDEX IF NOT EXISTS ix_web_sessions_expires
    ON web_sessions(expires_at);

CREATE TABLE IF NOT EXISTS login_attempts (
    attempt_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    login        TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    address      TEXT,
    result       TEXT NOT NULL,
    reason       TEXT
);
CREATE INDEX IF NOT EXISTS ix_login_attempts_login
    ON login_attempts(login, attempted_at DESC);

CREATE TABLE IF NOT EXISTS auth_events (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    event_type  TEXT NOT NULL,
    actor       TEXT,
    target      TEXT,
    address     TEXT,
    details     TEXT
);
CREATE INDEX IF NOT EXISTS ix_auth_events_time
    ON auth_events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_auth_events_target
    ON auth_events(target, occurred_at DESC);

CREATE TABLE IF NOT EXISTS password_history (
    history_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    algorithm     TEXT NOT NULL DEFAULT 'pbkdf2_sha256',
    iterations    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_password_history_login
    ON password_history(login, created_at DESC);
"""

#: Новые поля учётной записи: обязательная смена пароля, срок, блокировка,
#: параметры хеша. Добавляются по одному: колонки может уже не быть.
_V17_USER_COLUMNS: tuple[tuple[str, str], ...] = (
    ("must_change_password", "INTEGER NOT NULL DEFAULT 0"),
    ("password_changed_at", "TEXT"),
    ("failed_count", "INTEGER NOT NULL DEFAULT 0"),
    ("locked_until", "TEXT"),
    ("password_algo", "TEXT NOT NULL DEFAULT 'pbkdf2_sha256'"),
    ("password_iterations", "INTEGER NOT NULL DEFAULT 0"),
)


def _migrate_v17(conn: sqlite3.Connection) -> None:
    """Безопасность: сеансы, блокировка, журнал входов, история паролей."""
    conn.executescript(_SCHEMA_V17_SECURITY)
    existing = _columns(conn, "app_users")
    for name, definition in _V17_USER_COLUMNS:
        if name not in existing:
            conn.execute(f"ALTER TABLE app_users ADD COLUMN {name} {definition}")
    # Действующим паролям срок отсчитывается от обновления: иначе после
    # миграции все пароли сразу считались бы просроченными.
    conn.execute(
        "UPDATE app_users SET password_changed_at = created_at"
        " WHERE password_changed_at IS NULL"
    )
    logger.info("Миграция v17: сеансы, журнал входов, история паролей")


#: Версия 18: статус антивирусной проверки вложений.
_V18_ATTACHMENT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("av_status", "TEXT NOT NULL DEFAULT 'pending'"),
    ("av_checked_at", "TEXT"),
    ("av_details", "TEXT"),
)


def _migrate_v18(conn: sqlite3.Connection) -> None:
    """Антивирусная проверка вложений: статус, время и подробности."""
    existing = _columns(conn, "attachments")
    for name, definition in _V18_ATTACHMENT_COLUMNS:
        if name not in existing:
            conn.execute(f"ALTER TABLE attachments ADD COLUMN {name} {definition}")
    logger.info("Миграция v18: статус проверки вложений")


def _migrate_v19(conn: sqlite3.Connection) -> None:
    """Картриджи, замена картриджа в обслуживании и ключевое слово сброса."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS cartridges (
            cartridge_id  INTEGER PRIMARY KEY AUTOINCREMENT,
            model         TEXT NOT NULL UNIQUE,
            printer_model TEXT,
            comment       TEXT,
            created_at    TEXT NOT NULL DEFAULT '',
            created_by    TEXT
        );
        """
    )
    job_columns = _columns(conn, "service_jobs_data")
    for name, definition in (
        ("cartridge_model", "TEXT"),
        ("performed_by_employee", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in job_columns:
            conn.execute(
                f"ALTER TABLE service_jobs_data ADD COLUMN {name} {definition}"
            )
    account_columns = _columns(conn, "app_users")
    for name, definition in (
        ("reset_keyword_hash", "TEXT"),
        ("reset_keyword_salt", "TEXT"),
    ):
        if name not in account_columns:
            conn.execute(f"ALTER TABLE app_users ADD COLUMN {name} {definition}")
    if _table_exists(conn, "attr_cartridge_model"):
        conn.execute(
            "INSERT OR IGNORE INTO cartridges(model, printer_model, comment,"
            " created_at, created_by)"
            " SELECT value_text, '', 'Перенесено из справочника',"
            " COALESCE(valid_from, ''), COALESCE(created_by, '')"
            " FROM attr_cartridge_model a WHERE valid_to IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM cartridges c"
            "   WHERE c.model = a.value_text)"
        )
    logger.info("Миграция v19: картриджи, обслуживание и ключевое слово")


def _migrate_v20(conn: sqlite3.Connection) -> None:
    """Совместимые картриджи принтеров и разрешение сброса пароля админом."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS printer_cartridges (
            link_id       INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id     INTEGER NOT NULL,
            cartridge_id  INTEGER NOT NULL,
            created_at    TEXT NOT NULL DEFAULT '',
            created_by    TEXT,
            UNIQUE (device_id, cartridge_id)
        );
        CREATE INDEX IF NOT EXISTS ix_printer_cartridges_device
            ON printer_cartridges(device_id);
        CREATE INDEX IF NOT EXISTS ix_printer_cartridges_cartridge
            ON printer_cartridges(cartridge_id);
        """
    )
    account_columns = _columns(conn, "app_users")
    if "allow_admin_reset" not in account_columns:
        conn.execute(
            "ALTER TABLE app_users ADD COLUMN allow_admin_reset"
            " INTEGER NOT NULL DEFAULT 1"
        )
    # Уже указанная у принтера модель картриджа становится совместимой.
    if _table_exists(conn, "attr_cartridge_model"):
        conn.execute(
            "INSERT OR IGNORE INTO cartridges(model, printer_model, comment,"
            " created_at, created_by)"
            " SELECT DISTINCT car.value_text, '', 'Перенесено из карточки',"
            " COALESCE(car.valid_from, ''), COALESCE(car.created_by, '')"
            " FROM devices_data d"
            " JOIN attr_cartridge_model car"
            "   ON car.id = d.cartridge_model_attr_id"
            " WHERE d.device_type = 'printer' AND d.valid_to IS NULL"
            "   AND length(trim(car.value_text)) > 0"
            "   AND NOT EXISTS (SELECT 1 FROM cartridges c"
            "     WHERE c.model = car.value_text)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO printer_cartridges(device_id, cartridge_id,"
            " created_at, created_by)"
            " SELECT DISTINCT d.device_id, c.cartridge_id,"
            " COALESCE(d.valid_from, ''), COALESCE(d.created_by, '')"
            " FROM devices_data d"
            " JOIN attr_cartridge_model car"
            "   ON car.id = d.cartridge_model_attr_id"
            " JOIN cartridges c ON c.model = car.value_text"
            " WHERE d.device_type = 'printer' AND d.valid_to IS NULL"
        )
    # Связь по модели принтера из справочника картриджей.
    if _table_exists(conn, "attr_model"):
        conn.execute(
            "INSERT OR IGNORE INTO printer_cartridges(device_id, cartridge_id,"
            " created_at, created_by)"
            " SELECT DISTINCT d.device_id, c.cartridge_id,"
            " COALESCE(d.valid_from, ''), COALESCE(d.created_by, '')"
            " FROM devices_data d"
            " JOIN attr_model md ON md.id = d.model_attr_id"
            " JOIN cartridges c ON c.printer_model = md.value_text"
            " WHERE d.device_type = 'printer' AND d.valid_to IS NULL"
            "   AND length(trim(COALESCE(c.printer_model, ''))) > 0"
        )
    logger.info("Миграция v20: совместимые картриджи и сброс пароля")


#: Версия 21: картриджи без attr_cartridge_model и сохранённые фильтры.
_SCHEMA_V21_CARTRIDGES = """
CREATE TABLE IF NOT EXISTS cartridges (
    cartridge_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    model         TEXT NOT NULL,
    printer_model TEXT,
    comment       TEXT,
    created_at    TEXT NOT NULL DEFAULT '',
    created_by    TEXT,
    deleted       INTEGER NOT NULL DEFAULT 0
);
"""

_SCHEMA_V21_SAVED_FILTERS = """
CREATE TABLE IF NOT EXISTS saved_filters (
    filter_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    entity      TEXT NOT NULL,
    login       TEXT NOT NULL,
    name        TEXT NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (entity, login, name)
);
CREATE INDEX IF NOT EXISTS ix_saved_filters_owner
    ON saved_filters(entity, login);
"""


def _migrate_v21(conn: sqlite3.Connection) -> None:
    """Удаляет attr_cartridge_model, привязывает принтер к cartridges.

    Данные справочника картриджей переносятся в таблицу cartridges, ссылки
    принтеров — в devices_data.cartridge_id и printer_cartridges. Удалённые
    картриджи получают пометку deleted = 1 и не показываются в интерфейсе.
    """
    cart_sql = _table_sql(conn, "cartridges").upper()
    cart_columns = _columns(conn, "cartridges")
    if not cart_sql:
        conn.executescript(_SCHEMA_V21_CARTRIDGES)
    elif "DELETED" not in cart_columns or "UNIQUE" in cart_sql:
        # Старая таблица имела UNIQUE(model) и не знала про удаление.
        conn.executescript(
            """
            ALTER TABLE cartridges RENAME TO cartridges_old_v21;
            CREATE TABLE cartridges (
                cartridge_id  INTEGER PRIMARY KEY AUTOINCREMENT,
                model         TEXT NOT NULL,
                printer_model TEXT,
                comment       TEXT,
                created_at    TEXT NOT NULL DEFAULT '',
                created_by    TEXT,
                deleted       INTEGER NOT NULL DEFAULT 0
            );
            INSERT INTO cartridges(cartridge_id, model, printer_model,
                                   comment, created_at, created_by, deleted)
                SELECT cartridge_id, model, printer_model, comment,
                       COALESCE(created_at, ''), created_by, 0
                FROM cartridges_old_v21
                WHERE cartridge_id IN (
                    SELECT MIN(cartridge_id) FROM cartridges_old_v21
                    GROUP BY model)
                ORDER BY cartridge_id;
            DROP TABLE cartridges_old_v21;
            """
        )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_cartridges_model_current"
        " ON cartridges(model) WHERE deleted = 0"
    )

    # Модели из старого справочника атрибутов переносим в cartridges.
    if _table_exists(conn, "attr_cartridge_model"):
        conn.execute(
            "INSERT INTO cartridges(model, printer_model, comment, created_at,"
            " created_by, deleted)"
            " SELECT a.value_text, '', 'Перенесено из справочника',"
            " COALESCE(MIN(a.valid_from), ''), COALESCE(MIN(a.created_by), ''), 0"
            " FROM attr_cartridge_model a"
            " WHERE length(trim(a.value_text)) > 0"
            "   AND NOT EXISTS (SELECT 1 FROM cartridges c"
            "     WHERE c.model = a.value_text AND c.deleted = 0)"
            " GROUP BY a.value_text"
        )

    dev_columns = _columns(conn, "devices_data")
    if "cartridge_id" not in dev_columns:
        conn.execute("ALTER TABLE devices_data ADD COLUMN cartridge_id INTEGER")
    if "cartridge_model_attr_id" in dev_columns and _table_exists(
        conn, "attr_cartridge_model"
    ):
        conn.execute(
            "UPDATE devices_data SET cartridge_id = ("
            "  SELECT c.cartridge_id FROM attr_cartridge_model a"
            "  JOIN cartridges c ON c.model = a.value_text AND c.deleted = 0"
            "  WHERE a.id = devices_data.cartridge_model_attr_id"
            "  ORDER BY c.cartridge_id LIMIT 1)"
            " WHERE cartridge_id IS NULL"
            "   AND cartridge_model_attr_id IS NOT NULL"
        )

    if _table_exists(conn, "printer_cartridges"):
        conn.execute(
            "INSERT OR IGNORE INTO printer_cartridges(device_id, cartridge_id,"
            " created_at, created_by)"
            " SELECT d.device_id, d.cartridge_id, COALESCE(d.valid_from, ''),"
            " COALESCE(d.created_by, '')"
            " FROM devices_data d"
            " WHERE d.device_type = 'printer' AND d.valid_to IS NULL"
            "   AND d.cartridge_id IS NOT NULL"
        )

    if "cartridge_model_attr_id" in dev_columns:
        conn.execute(
            "ALTER TABLE devices_data DROP COLUMN cartridge_model_attr_id"
        )
    if _table_exists(conn, "attr_cartridge_model"):
        conn.execute("DROP TABLE attr_cartridge_model")
    conn.execute(
        "DELETE FROM attr_applies WHERE attr_table = 'attr_cartridge_model'"
    )
    conn.execute(
        "DELETE FROM attr_registry WHERE attr_table = 'attr_cartridge_model'"
    )
    conn.executescript(_SCHEMA_V21_SAVED_FILTERS)
    logger.info("Миграция v21: картриджи привязаны к cartridges, слой атрибутов очищен")


#: Версия 22: журналы только дополняются. Запрет живёт в самой базе, а не
#: только в коде приложения: правка и удаление строки обрываются триггером.
_APPEND_ONLY_TABLES = ("auth_events", "login_attempts")


def _migrate_v22(conn: sqlite3.Connection) -> None:
    """Триггеры BEFORE UPDATE/DELETE на таблицы журналов."""
    for table in _APPEND_ONLY_TABLES:
        if not _table_exists(conn, table):
            continue
        for action in ("UPDATE", "DELETE"):
            conn.execute(
                f"CREATE TRIGGER IF NOT EXISTS trg_{table}_no_{action.lower()}"
                f" BEFORE {action} ON {table} "
                "BEGIN SELECT RAISE(ABORT, "
                f"'Журнал {table} только дополняется: {action} запрещён'); END"
            )
    logger.info("Миграция v22: триггеры запрета правки журналов")


def _migrate_v23(conn: sqlite3.Connection) -> None:
    """Дополнительные поля значений справочников в таблицах attr_<код>."""
    from db.attrs import ATTR_EXTRA_COLUMNS, ATTRS, attr_table

    added = 0
    for code in ATTRS:
        table = attr_table(code)
        if not _table_exists(conn, table):
            continue
        existing = _columns(conn, table)
        for column in ATTR_EXTRA_COLUMNS:
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
                added += 1
    logger.info("Миграция v23: добавлено колонок справочников %s", added)


def _migrate_v24(conn: sqlite3.Connection) -> None:
    """MAC у ПК, признак черновика и дата производства «месяц.год»."""
    additions = {
        "devices_data": (
            ("mac_attr_id", "INTEGER"),
            ("is_draft", "INTEGER NOT NULL DEFAULT 0"),
        ),
        "workplaces_data": (("is_draft", "INTEGER NOT NULL DEFAULT 0"),),
        "users_data": (("is_draft", "INTEGER NOT NULL DEFAULT 0"),),
    }
    for table, columns in additions.items():
        if not _table_exists(conn, table):
            continue
        existing = _columns(conn, table)
        for name, decl in columns:
            if name in existing:
                continue
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    if _table_exists(conn, "devices_data"):
        # 2021-12-10 -> 2021-12: у даты производства остаются месяц и год.
        conn.execute(
            "UPDATE devices_data SET manufacture_date = substr(manufacture_date, 1, 7)"
            " WHERE manufacture_date IS NOT NULL"
            " AND length(manufacture_date) > 7"
            " AND manufacture_date LIKE '____-__%'"
        )
    logger.info("Миграция v24: MAC, черновики, дата производства месяц.год")


def _migrate_v25(conn: sqlite3.Connection) -> None:
    """Фильтр журнала по device_id: колонка и заполнение старых записей."""
    if _table_exists(conn, "audit_log"):
        existing = _columns(conn, "audit_log")
        if "device_id" not in existing:
            conn.execute("ALTER TABLE audit_log ADD COLUMN device_id INTEGER")
        if _table_exists(conn, "devices"):
            conn.execute(
                "UPDATE audit_log SET device_id = ("
                " SELECT d.device_id FROM devices d"
                " WHERE d.inventory_no = audit_log.business_key)"
                " WHERE device_id IS NULL"
                " AND table_name IN ('devices','computers','laptops',"
                " 'printers','monitors','phones')"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_audit_device"
            " ON audit_log(device_id, changed_at DESC)"
        )
    logger.info("Миграция v25: device_id в журнале действий")


def _migrate_v26(conn: sqlite3.Connection) -> None:
    """Граф связей КЕ: базовые типы связей уже в схеме, проверяем наличие."""
    if _table_exists(conn, "ci_relation_types"):
        conn.execute(
            "INSERT OR IGNORE INTO ci_relation_types(code, name, reverse_name)"
            " VALUES ('connected_to', 'Подключено к', 'Связано с')"
        )
    logger.info("Миграция v26: граф связей между КЕ")


def _migrate_v27(conn: sqlite3.Connection) -> None:
    """Перенос плоских справочников подразделений и помещений в иерархию."""
    if _table_exists(conn, "departments") and _table_exists(conn, "attr_department"):
        rows = conn.execute(
            "SELECT id, value_text FROM attr_department ORDER BY id"
        ).fetchall()
        for row in rows:
            ident = int(row[0])
            name = str(row[1] or "").strip() or f"Подразделение {ident}"
            conn.execute(
                "INSERT OR IGNORE INTO departments"
                " (department_id, parent_id, code, name, deleted)"
                " VALUES (?, NULL, ?, ?, 0)",
                (ident, f"DEP-{ident:04d}", name),
            )
    if _table_exists(conn, "locations") and _table_exists(conn, "attr_room"):
        rows = conn.execute(
            "SELECT id, value_text FROM attr_room ORDER BY id"
        ).fetchall()
        for row in rows:
            ident = int(row[0])
            name = str(row[1] or "").strip() or f"Локация {ident}"
            conn.execute(
                "INSERT OR IGNORE INTO locations"
                " (location_id, parent_id, location_type, name, deleted)"
                " VALUES (?, NULL, 'room', ?, 0)",
                (ident, name),
            )
    logger.info("Миграция v27: иерархия подразделений и локаций")


def _migrate_v28(conn: sqlite3.Connection) -> None:
    """ITSM: нормативы SLA и перенос старых записей обслуживания в тикеты."""
    if _table_exists(conn, "sla_rules"):
        conn.execute(
            "INSERT OR IGNORE INTO sla_rules"
            " (ticket_type, priority, response_minutes, resolution_minutes, active)"
            " VALUES ('incident','critical',240,240,1),"
            " ('incident','medium',480,1440,1),"
            " ('interaction','medium',120,480,1),"
            " ('change','medium',240,4320,1)"
        )
    if not (_table_exists(conn, "service_jobs_data")
            and _table_exists(conn, "tickets_data")):
        logger.info("Миграция v28: ITSM-контур")
        return
    rows = conn.execute(
        "SELECT job_id, device_id, job_date, kind, description, created_at,"
        " created_by FROM service_jobs_data ORDER BY job_id"
    ).fetchall()
    max_number = 0
    for row in rows:
        ticket_id = int(row[0])
        exists = conn.execute(
            "SELECT 1 FROM tickets_data WHERE ticket_id = ? AND valid_to IS NULL",
            (ticket_id,),
        ).fetchone()
        if exists:
            continue
        max_number += 1
        number = f"CHG-{max_number:05d}"
        title = str(row[3] or "Обслуживание").strip() or "Обслуживание"
        description = str(row[4] or "").strip()
        moment = str(row[5] or row[2] or "")
        author = str(row[6] or "system")
        conn.execute(
            "INSERT INTO tickets_data"
            " (ticket_id, ticket_number, ticket_type, title, description,"
            "  status, priority, resolution_summary, created_by, valid_from,"
            "  valid_to) VALUES (?,?,?,?,?,'closed','medium',?,?,?,NULL)",
            (ticket_id, number, "change", title, description,
             description, author, moment),
        )
        conn.execute(
            "INSERT OR IGNORE INTO ticket_devices_data"
            " (ticket_id, device_id, valid_from, valid_to) VALUES (?,?,?,NULL)",
            (ticket_id, int(row[1]), moment),
        )
    if max_number:
        conn.execute(
            "INSERT INTO ticket_counters(ticket_type, last_number) VALUES"
            " ('change', ?) ON CONFLICT(ticket_type) DO UPDATE SET"
            " last_number = MAX(last_number, excluded.last_number)",
            (max_number,),
        )
    logger.info("Миграция v28: перенесено записей обслуживания: %s", max_number)


def _migrate_v29(conn: sqlite3.Connection) -> None:
    """Роль requester и привязка учётной записи к пользователю CMDB."""
    if _table_exists(conn, "app_users"):
        existing = _columns(conn, "app_users")
        if "user_id" not in existing:
            conn.execute("ALTER TABLE app_users ADD COLUMN user_id INTEGER")
        sql = _table_sql(conn, "app_users")
        if "'requester'" not in sql:
            names = [
                "id", "login", "full_name", "department", "role",
                "password_hash", "password_salt", "is_active", "created_at",
                "last_login", "must_change_password", "password_changed_at",
                "failed_count", "locked_until", "password_algo",
                "password_iterations", "reset_keyword_hash",
                "reset_keyword_salt", "allow_admin_reset", "user_id",
            ]
            present = [name for name in names if name in _columns(conn, "app_users")]
            conn.executescript(
                "CREATE TABLE app_users_v29 ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " login TEXT NOT NULL UNIQUE,"
                " full_name TEXT,"
                " department TEXT,"
                " role TEXT NOT NULL DEFAULT 'viewer'"
                " CHECK (role IN ('admin','editor','viewer','requester')),"
                " password_hash TEXT NOT NULL,"
                " password_salt TEXT NOT NULL,"
                " is_active INTEGER NOT NULL DEFAULT 1,"
                " created_at TEXT NOT NULL,"
                " last_login TEXT,"
                " must_change_password INTEGER NOT NULL DEFAULT 0,"
                " password_changed_at TEXT,"
                " failed_count INTEGER NOT NULL DEFAULT 0,"
                " locked_until TEXT,"
                " password_algo TEXT NOT NULL DEFAULT 'pbkdf2_sha256',"
                " password_iterations INTEGER NOT NULL DEFAULT 0,"
                " reset_keyword_hash TEXT,"
                " reset_keyword_salt TEXT,"
                " allow_admin_reset INTEGER NOT NULL DEFAULT 1,"
                " user_id INTEGER"
                ");"
            )
            cols = ", ".join(present)
            conn.execute(
                f"INSERT INTO app_users_v29 ({cols}) SELECT {cols} FROM app_users"  # sql-safe: cols — имена колонок
            )
            conn.execute("DROP TABLE app_users")
            conn.execute("ALTER TABLE app_users_v29 RENAME TO app_users")
    if _table_exists(conn, "service_catalog_items"):
        conn.execute(
            "INSERT OR IGNORE INTO service_catalog_items"
            " (code, name, category, description, priority,"
            "  auto_escalate_to_incident, active) VALUES"
            " ('request','Заявка на обслуживание','Общие',"
            "  'Вопрос или заявка на работу с техникой','medium',0,1),"
            " ('incident','Не работает техника','Инциденты',"
            "  'Оборудование или программа не работают','high',1,1)"
        )
    logger.info("Миграция v29: роль заявителя и шаблоны портала")


def _migrate_v30(conn: sqlite3.Connection) -> None:
    """Акты приёма-передачи: таблица истории и счётчик номеров по году."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS device_acts (
            act_id      INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id   INTEGER NOT NULL,
            act_type    TEXT NOT NULL
                        CHECK (act_type IN ('issue', 'return')),
            act_no      TEXT NOT NULL,
            act_date    TEXT NOT NULL,
            created_at  TEXT NOT NULL,
            created_by  TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_device_acts_device
            ON device_acts(device_id, act_type, created_at DESC);
        CREATE INDEX IF NOT EXISTS ix_device_acts_no
            ON device_acts(act_no);

        CREATE TABLE IF NOT EXISTS act_sequence (
            year         INTEGER PRIMARY KEY,
            last_number  INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    logger.info("Миграция v30: таблицы актов приёма-передачи")


SLA_DEFAULT_DESCRIPTIONS: dict[tuple[str, str], str] = {
    ("incident", "critical"):
        "Критический инцидент: полная недоступность сервиса или массовый "
        "сбой; реакция и решение 4 ч.",
    ("incident", "high"):
        "Высокий инцидент: важный сервис сильно нарушен; реакция 4 ч, "
        "решение 8 ч.",
    ("incident", "medium"):
        "Средний инцидент: сбой у одного пользователя или некритичной "
        "функции; реакция 8 ч, решение 24 ч.",
    ("incident", "low"):
        "Низкий инцидент: неудобство без потери работы; реакция 24 ч, "
        "решение 48 ч.",
    ("interaction", "critical"):
        "Критическое обращение: срочная заявка с остановкой работы; "
        "реакция 2 ч, решение 8 ч.",
    ("interaction", "high"):
        "Высокое обращение: срочная заявка; реакция 2 ч, решение 8 ч.",
    ("interaction", "medium"):
        "Обычное обращение: плановая заявка или вопрос; реакция 2 ч, "
        "решение 8 ч.",
    ("interaction", "low"):
        "Низкое обращение: несрочный запрос; реакция 4 ч, решение 8 ч.",
    ("change", "critical"):
        "Критическое изменение: аварийные работы с максимальным риском; "
        "согласование 4 ч, решение 72 ч.",
    ("change", "high"):
        "Высокое изменение: работы с высоким риском; согласование 4 ч, "
        "решение 72 ч.",
    ("change", "medium"):
        "Среднее изменение: плановые работы; согласование 4 ч, решение 72 ч.",
    ("change", "low"):
        "Низкое изменение: безопасные работы; согласование 8 ч, решение 72 ч.",
}


def _migrate_v31(conn: sqlite3.Connection) -> None:
    """Описания правил SLA для каждого типа и приоритета."""
    if _table_exists(conn, "sla_rules"):
        columns = _columns(conn, "sla_rules")
        if "description" not in columns:
            conn.execute(
                "ALTER TABLE sla_rules ADD COLUMN description TEXT NOT NULL"
                " DEFAULT ''"
            )
        for (ticket_type, priority), text in SLA_DEFAULT_DESCRIPTIONS.items():
            conn.execute(
                "UPDATE sla_rules SET description = ?"
                " WHERE ticket_type = ? AND priority = ?"
                " AND (description IS NULL OR description = '')",
                (text, ticket_type, priority),
            )
    logger.info("Миграция v31: описания правил SLA")



def _migrate_v32(conn: sqlite3.Connection) -> None:
    """Мягкое удаление лицензий."""
    if _table_exists(conn, "licenses"):
        columns = _columns(conn, "licenses")
        if "deleted" not in columns:
            conn.execute(
                "ALTER TABLE licenses ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0"
            )
    logger.info("Миграция v32: поле deleted в licenses")




def _migrate_v35(conn: sqlite3.Connection) -> None:
    """Пользователи рабочего места: несколько человек на одном РМ."""
    if not _table_exists(conn, "workplace_users"):
        conn.execute(
            "CREATE TABLE workplace_users ("
            " workplace_code TEXT NOT NULL,"
            " user_id INTEGER NOT NULL,"
            " created_at TEXT NOT NULL DEFAULT (datetime('now')),"
            " PRIMARY KEY (workplace_code, user_id))"
        )
        conn.execute(
            "CREATE INDEX ix_workplace_users_code ON workplace_users(workplace_code)"
        )
        conn.execute(
            "CREATE INDEX ix_workplace_users_user ON workplace_users(user_id)"
        )
    logger.info("Миграция v35: пользователи рабочего места")


def _migrate_v34(conn: sqlite3.Connection) -> None:
    """Группы портала: линия поддержки и SLA по умолчанию."""
    if _table_exists(conn, "assignment_groups"):
        columns = _columns(conn, "assignment_groups")
        if "support_line" not in columns:
            conn.execute(
                "ALTER TABLE assignment_groups ADD COLUMN support_line TEXT "
                "NOT NULL DEFAULT ''"
            )
        if "default_sla_rule_id" not in columns:
            conn.execute(
                "ALTER TABLE assignment_groups ADD COLUMN default_sla_rule_id INTEGER"
            )
    logger.info("Миграция v34: линии и SLA групп портала")


def _migrate_v36(conn: sqlite3.Connection) -> None:
    """MAC-адрес у всей техники и единый формат его хранения."""
    if _table_exists(conn, "devices_data"):
        columns = _columns(conn, "devices_data")
        if "mac_attr_id" not in columns:
            conn.execute("ALTER TABLE devices_data ADD COLUMN mac_attr_id INTEGER")
    if not _table_exists(conn, "attr_mac"):
        return
    # Приводим корректные MAC-адреса к виду AA:BB:CC:DD:EE:FF. Некорректные
    # старые значения не трогаем: они могли быть свободным текстом.
    rows = conn.execute(
        "SELECT id, value_text, valid_from FROM attr_mac WHERE valid_to IS NULL"
    ).fetchall()
    for row in rows:
        attr_id = int(row[0])
        raw = str(row[1] or "").strip()
        candidate = raw.upper().replace("-", ":")
        if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", candidate):
            continue
        if candidate == row[1]:
            continue
        duplicate = conn.execute(
            "SELECT id FROM attr_mac WHERE value_text = ? AND valid_to IS NULL"
            " AND id <> ?",
            (candidate, attr_id),
        ).fetchone()
        if duplicate is not None:
            existing_id = int(duplicate[0])
            if _table_exists(conn, "devices_data"):
                conn.execute(
                    "UPDATE devices_data SET mac_attr_id = ?"
                    " WHERE mac_attr_id = ?",
                    (existing_id, attr_id),
                )
            moment = next_after(str(row[2] or ""))
            conn.execute(
                "UPDATE attr_mac SET valid_to = ? WHERE id = ?",
                (moment, attr_id),
            )
        else:
            conn.execute(
                "UPDATE attr_mac SET value_text = ? WHERE id = ?",
                (candidate, attr_id),
            )
    logger.info("Миграция v36: MAC-адрес техники")


def _migrate_v37(conn: sqlite3.Connection) -> None:
    """Справочник моделей техники и совместимые картриджи моделей принтеров."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS device_models (
            model_id       INTEGER PRIMARY KEY AUTOINCREMENT,
            model          TEXT NOT NULL,
            device_type    TEXT NOT NULL
                           CHECK (device_type IN ('pc','laptop','printer','monitor','phone')),
            diagonal       REAL,
            cpu            TEXT,
            disk_gb        INTEGER,
            manufacture_date TEXT,
            warranty_months INTEGER NOT NULL DEFAULT 12,
            comment        TEXT,
            created_at     TEXT NOT NULL DEFAULT '',
            created_by     TEXT,
            deleted        INTEGER NOT NULL DEFAULT 0,
            CHECK (diagonal IS NULL OR diagonal > 0),
            CHECK (disk_gb IS NULL OR disk_gb > 0),
            CHECK (warranty_months IS NULL OR warranty_months >= 0)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_device_models_active
            ON device_models(model) WHERE deleted = 0;
        CREATE INDEX IF NOT EXISTS ix_device_models_type
            ON device_models(device_type, deleted);

        CREATE TABLE IF NOT EXISTS device_model_cartridges (
            model_id      INTEGER NOT NULL,
            cartridge_id  INTEGER NOT NULL,
            created_at    TEXT NOT NULL DEFAULT '',
            created_by    TEXT,
            PRIMARY KEY (model_id, cartridge_id)
        );
        CREATE INDEX IF NOT EXISTS ix_device_model_cartridges_cartridge
            ON device_model_cartridges(cartridge_id);
        """
    )
    logger.info("Миграция v37: справочник моделей и совместимые картриджи")


def _migrate_v33(conn: sqlite3.Connection) -> None:
    """Шаблоны портала заявителя: сброс пароля, неработоспособность, картридж."""
    if _table_exists(conn, "service_catalog_items"):
        conn.execute(
            "INSERT OR IGNORE INTO service_catalog_items"
            " (code, name, category, description, priority,"
            "  auto_escalate_to_incident, active) VALUES"
            " ('password-reset','Сброс пароля','Доступ',"
            "  'Сброс или восстановление пароля учётной записи','medium',0,1),"
            " ('hardware-failure','Неработоспособность техники','Инциденты',"
            "  'Техника или программа не работает','high',1,1),"
            " ('cartridge-replacement','Замена картриджа','Расходные материалы',"
            "  'Замена картриджа в принтере','medium',0,1)"
        )
    if _table_exists(conn, "tickets_data"):
        columns = _columns(conn, "tickets_data")
        if "cartridge_id" not in columns:
            conn.execute("ALTER TABLE tickets_data ADD COLUMN cartridge_id INTEGER")
    logger.info("Миграция v33: шаблоны портала и привязка картриджа")




def _migrate_v38(conn: sqlite3.Connection) -> None:
    """Двухфакторная аутентификация TOTP: поля и таблицы."""
    if _table_exists(conn, "app_users"):
        cols = _columns(conn, "app_users")
        for name, ddl in (
            ("totp_enabled", "INTEGER NOT NULL DEFAULT 0"),
            ("totp_secret", "TEXT"),
            ("totp_confirmed_at", "TEXT"),
            ("totp_failed_count", "INTEGER NOT NULL DEFAULT 0"),
            ("totp_locked_until", "TEXT"),
        ):
            if name not in cols:
                conn.execute(f"ALTER TABLE app_users ADD COLUMN {name} {ddl}")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS user_recovery_codes (
            code_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            login      TEXT NOT NULL,
            code_hash  TEXT NOT NULL,
            used       INTEGER NOT NULL DEFAULT 0,
            used_at    TEXT,
            created_at TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_user_recovery_codes_login
            ON user_recovery_codes(login, used);
        """
    )
    logger.info("Миграция v38: 2FA TOTP")


def _migrate_v39(conn: sqlite3.Connection) -> None:
    """Ручное поле «Бывший ответственный» у техники."""
    if _table_exists(conn, "devices_data"):
        cols = _columns(conn, "devices_data")
        if "former_owner_attr_id" not in cols:
            conn.execute(
                "ALTER TABLE devices_data ADD COLUMN former_owner_attr_id INTEGER"
            )
    logger.info("Миграция v39: former_owner_attr_id")


def _migrate_v40(conn: sqlite3.Connection) -> None:
    """ITSM вынесен в отдельный продукт.

    В существующих базах таблицы ITSM остаются архивом: данные не удаляются.
    В новых базах их создаёт только schema.sql, где ITSM-таблиц уже нет.
    """
    logger.info("Миграция v40: ITSM-таблицы остаются архивом")


def _migrate_v41(conn: sqlite3.Connection) -> None:
    """Приходы и замены картриджей с историей без правки записей."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS cartridge_receipts (
            receipt_id      INTEGER PRIMARY KEY AUTOINCREMENT,
            cartridge_id    INTEGER NOT NULL,
            cartridge_model TEXT NOT NULL,
            quantity        INTEGER NOT NULL CHECK (quantity > 0),
            received_at     TEXT NOT NULL,
            received_by     TEXT NOT NULL,
            basis           TEXT NOT NULL DEFAULT '',
            comment         TEXT NOT NULL DEFAULT '',
            created_at      TEXT NOT NULL,
            created_by      TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_cartridge_receipts_model_date
            ON cartridge_receipts(cartridge_id, received_at DESC);

        CREATE TABLE IF NOT EXISTS cartridge_replacements (
            replacement_id      INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id           INTEGER NOT NULL,
            printer_inventory_no TEXT NOT NULL,
            printer_model       TEXT NOT NULL DEFAULT '',
            cartridge_id        INTEGER NOT NULL,
            cartridge_model     TEXT NOT NULL,
            replaced_at         TEXT NOT NULL,
            replaced_by         TEXT NOT NULL,
            comment             TEXT NOT NULL DEFAULT '',
            created_at          TEXT NOT NULL,
            created_by          TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_cartridge_replacements_model_date
            ON cartridge_replacements(cartridge_id, replaced_at DESC);
        CREATE INDEX IF NOT EXISTS ix_cartridge_replacements_device_date
            ON cartridge_replacements(device_id, replaced_at DESC);
        """
    )
    logger.info("Миграция v41: движение картриджей")


MIGRATIONS: dict[int, str | Callable[[sqlite3.Connection], None]] = {
    2: _migrate_v2,
    3: _SCHEMA_V3_STATUSES,
    4: _SCHEMA_V4_ATTRIBUTE_VALUES,
    5: _migrate_v5,
    6: _migrate_v6,
    7: _migrate_v7,
    8: _SCHEMA_V8_KIT,
    9: _migrate_v9,
    10: _migrate_v10,
    11: _migrate_v11,
    12: _migrate_v12,
    13: _migrate_v13,
    14: _migrate_v14,
    15: _migrate_v15,
    16: _migrate_v16,
    17: _migrate_v17,
    18: _migrate_v18,
    19: _migrate_v19,
    20: _migrate_v20,
    21: _migrate_v21,
    22: _migrate_v22,
    23: _migrate_v23,
    24: _migrate_v24,
    25: _migrate_v25,
    26: _migrate_v26,
    27: _migrate_v27,
    28: _migrate_v28,
    29: _migrate_v29,
    30: _migrate_v30,
    31: _migrate_v31,
    32: _migrate_v32,
    33: _migrate_v33,
    34: _migrate_v34,
    35: _migrate_v35,
    36: _migrate_v36,
    37: _migrate_v37,
    38: _migrate_v38,
    39: _migrate_v39,
    40: _migrate_v40,
    41: _migrate_v41,
}



def apply_migrations(conn: sqlite3.Connection) -> list[int]:
    """Применяет недостающие миграции, возвращает список применённых версий."""
    applied: list[int] = []
    for version in sorted(MIGRATIONS):
        if version <= current_version(conn):
            continue
        step = MIGRATIONS[version]
        logger.info("Применяю миграцию схемы v%s", version)
        if callable(step):
            step(conn)
        else:
            conn.executescript(str(step))
        set_version(conn, version)
        applied.append(version)
    return applied


def ensure_version_record(conn: sqlite3.Connection) -> None:
    """Проставляет версию 1 для свежей схемы, если её никто не записал."""
    if current_version(conn) == 0:
        set_version(conn, 1)
