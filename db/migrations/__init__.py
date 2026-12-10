"""
Миграции схемы.

Версия 1 — исходная схема (РМ, ПК, принтеры, мониторы, связи).
Версия 2 — справочник пользователей, ноутбуки, телефоны, выдача техники
пользователям, разрешено несколько устройств одного типа на РМ.

Каждый шаг — либо SQL-текст, либо функция(conn). Функции нужны там, где
решение зависит от состояния БД: добавить колонку только при её отсутствии,
пересобрать таблицу только при старом CHECK-ограничении.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Callable

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2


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
    if "user_login" not in _columns(conn, "workplaces"):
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


MIGRATIONS: dict[int, str | Callable[[sqlite3.Connection], None]] = {
    2: _migrate_v2,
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
