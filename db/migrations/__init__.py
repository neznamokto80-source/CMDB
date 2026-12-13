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

Каждый шаг — либо SQL-текст, либо функция(conn). Функции нужны там, где
решение зависит от состояния БД: добавить колонку только при её отсутствии,
пересобрать таблицу только при старом CHECK-ограничении.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Callable

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 14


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

#: Старые таблицы техники → код вида устройства в devices.
LEGACY_DEVICE_TABLES: dict[str, str] = {
    "computers": "pc",
    "laptops": "laptop",
    "printers": "printer",
    "monitors": "monitor",
    "phones": "phone",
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

    Свежая база уже создана по новой схеме: старых таблиц нет, шаг пропускается.
    """
    legacy = [
        name for name in LEGACY_DEVICE_TABLES if _table_exists(conn, name)
    ]
    if not legacy:
        return
    _do_migrate_v12(conn)


def _do_migrate_v12(conn: sqlite3.Connection) -> None:
    """Сводит пять таблиц техники в одну таблицу devices.

    Строки переносятся как есть: valid_from/valid_to сохраняются, история
    не меняется. Номера row_id выдаются заново — на них никто не ссылается,
    связи хранят инвентарный номер. Повторный запуск безопасен: уже
    перенесённые таблицы отсутствуют.
    """
    conn.executescript(_SCHEMA_V12_DEVICES)
    for table, device_type in LEGACY_DEVICE_TABLES.items():
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if row is None:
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


#: Поля записи, которые в новой схеме хранятся номерами значений attr-таблиц.
_TARGET_KEYS: dict[str, tuple[str, str]] = {
    "users": ("users_data", "login"),
    "workplaces": ("workplaces_data", "code"),
}


def _lookup_ref(
    conn: sqlite3.Connection, table: str, key: str, column: str, text: str
) -> int | None:
    """Номер связанной записи по текстовому ключу (логин)."""
    if not text:
        return None
    code = "login" if key == "login" else "workplace_code"
    key_column = "login_attr_id" if key == "login" else "code_attr_id"
    row = conn.execute(
        f"SELECT d.{column} FROM {table} d"
        f" JOIN attr_{code} v ON v.id = d.{key_column}"
        " WHERE v.value_text = ? AND d.valid_to IS NULL",
        (str(text).strip(),),
    ).fetchone()
    return int(row[0]) if row else None


def _stable_ids(conn: sqlite3.Connection, table: str, key: str) -> dict[str, int]:
    """Стабильный номер записи: минимальный row_id среди версий ключа."""
    rows = conn.execute(
        f"SELECT {key}, MIN(row_id) FROM {table}"
        f" WHERE {key} IS NOT NULL GROUP BY {key}"
    ).fetchall()
    return {str(value): int(mid) for value, mid in rows}


def _convert_entity(
    conn: sqlite3.Connection, entity: str, old_table: str, new_table: str,
    id_column: str, key_field: str, device_type: str = "",
) -> int:
    """Переносит записи старой таблицы в новую: текст → номера значений."""
    from db.attrs import ENTITY_TYPE, FIELD_ATTRS, REF_FIELDS, resolve_value

    if not _table_exists(conn, old_table):
        return 0
    from utils.fields import FIELDS

    attr_map = FIELD_ATTRS.get(entity, {})
    ref_map = REF_FIELDS.get(entity, {})
    type_code = ENTITY_TYPE.get(entity, "")
    ids = _stable_ids(conn, old_table, key_field)
    fields = [field.name for field in FIELDS[entity]]
    rows = conn.execute(f"SELECT * FROM {old_table}").fetchall()
    copied = 0
    for row in rows:
        data = dict(row)
        key = str(data.get(key_field) or "")
        if not key or key not in ids:
            continue
        made = data.get("valid_from") or "2026-01-01T00:00:00Z"
        author = str(data.get("created_by") or "")
        columns: list[str] = ["row_id", id_column]
        params: list = [int(data["row_id"]), ids[key]]
        for name in fields:
            text = data.get(name)
            if name in ref_map:
                table, ref_key, ref_column = ref_map[name]
                ref_value = _lookup_ref(
                    conn, table, ref_key, ref_column, str(text or "")
                )
                columns.append(ref_column)
                params.append(ref_value)
            elif name in attr_map:
                value = None
                if text is not None and str(text).strip():
                    value = resolve_value(
                        conn, attr_map[name], str(text).strip(), type_code,
                        author, str(made),
                    )
                columns.append(f"{name}_attr_id")
                params.append(value)
            elif name in data:
                columns.append(name)
                params.append(data[name])
        for name in ("status", "comment", "valid_from", "valid_to", "created_by"):
            if name in data and name not in columns:
                columns.append(name)
                params.append(data[name])
        if device_type:
            columns.append("device_type")
            params.append(device_type)
        marks = ", ".join("?" for _ in columns)
        conn.execute(
            f"INSERT INTO {new_table} ({', '.join(columns)}) VALUES ({marks})"
            " ON CONFLICT(row_id) DO NOTHING",
            params,
        )
        copied += 1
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
    if _table_exists(conn, "users"):
        _convert_entity(conn, "users", "users", "users_data", "user_id", "login")
    if _table_exists(conn, "workplaces"):
        _convert_entity(
            conn, "workplaces", "workplaces", "workplaces_data",
            "workplace_id", "code",
        )
    if _table_exists(conn, "devices"):
        for device_type in ("pc", "laptop", "printer", "monitor", "phone"):
            _convert_device_type(conn, device_type)
        conn.execute("DROP TABLE devices")
    _convert_links(conn)


def _convert_device_type(conn: sqlite3.Connection, device_type: str) -> int:
    """Переносит строки одного вида устройств из devices в devices_data."""
    from db.attrs import ENTITY_TYPE, FIELD_ATTRS, REF_FIELDS, resolve_value

    entity = {
        "pc": "computers",
        "laptop": "laptops",
        "printer": "printers",
        "monitor": "monitors",
        "phone": "phones",
    }[device_type]
    from utils.fields import FIELDS

    def ids_map(table: str, key_column: str) -> dict[str, int]:
        rows = conn.execute(
            f"SELECT {key_column}, MIN(row_id) FROM {table}"
            f" WHERE device_type = ? AND {key_column} IS NOT NULL"
            " GROUP BY " + key_column,
            (device_type,),
        ).fetchall()
        return {str(value): int(mid) for value, mid in rows}

    device_ids = ids_map("devices", "inventory_no")
    attr_map = FIELD_ATTRS.get(entity, {})
    ref_map = REF_FIELDS.get(entity, {})
    type_code = ENTITY_TYPE.get(entity, "")
    rows = conn.execute(
        "SELECT * FROM devices WHERE device_type = ?", (device_type,)
    ).fetchall()
    copied = 0
    for row in rows:
        data = dict(row)
        key = str(data.get("inventory_no") or "")
        if not key:
            continue
        made = str(data.get("valid_from") or "2026-01-01T00:00:00Z")
        author = str(data.get("created_by") or "")
        columns: list[str] = ["row_id", "device_id", "device_type"]
        params: list = [int(data["row_id"]), device_ids[key], device_type]
        for field in FIELDS[entity]:
            name = field.name
            text = data.get(name)
            if name in ref_map:
                table, ref_key, ref_column = ref_map[name]
                ref_value = _lookup_ref(
                    conn, table, ref_key, ref_column, str(text or "")
                )
                columns.append(ref_column)
                params.append(ref_value)
            elif name in attr_map:
                value = None
                if text is not None and str(text).strip():
                    value = resolve_value(
                        conn, attr_map[name], str(text).strip(), type_code,
                        author, made,
                    )
                columns.append(f"{name}_attr_id")
                params.append(value)
            elif name in data:
                columns.append(name)
                params.append(data[name])
        for name in ("status", "comment", "valid_from", "valid_to", "created_by"):
            if name in data and name not in columns:
                columns.append(name)
                params.append(data[name])
        marks = ", ".join("?" for _ in columns)
        conn.execute(
            f"INSERT INTO devices_data ({', '.join(columns)}) VALUES ({marks})",
            params,
        )
        copied += 1
    logger.info("Миграция v13: %s → devices_data, записей %s", device_type, copied)
    return copied


def _migrate_v14(conn: sqlite3.Connection) -> None:
    """Описания всех таблиц, колонок и представлений — в таблицу schema_docs."""
    from db.schema_docs import ensure_schema_docs

    count = ensure_schema_docs(conn)
    logger.info("Миграция v14: описаний схемы записано %s", count)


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
