"""Разовая и повторяемая миграция ITSM-таблиц из cmdb.db в itsm.db."""
from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

ITSM_TABLES = (
    "tickets_data",
    "ticket_devices_data",
    "ticket_activities",
    "service_catalog_items",
    "assignment_groups",
    "assignment_group_members",
    "sla_rules",
    "ticket_counters",
)


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return bool(row)


def _create_table_from_cmdb(cmdb: sqlite3.Connection, itsm: sqlite3.Connection,
                            table: str) -> None:
    if _table_exists(itsm, table):
        return
    row = cmdb.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not row or not row[0]:
        return
    itsm.execute(row[0])
    for (sql,) in cmdb.execute(
        "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL",
        (table,),
    ).fetchall():
        try:
            itsm.execute(sql)
        except sqlite3.Error:
            pass


def migrate_itsm(cmdb_path, itsm_path, *, verify: bool = True) -> dict:
    cmdb_path = Path(cmdb_path)
    itsm_path = Path(itsm_path)
    itsm_path.parent.mkdir(parents=True, exist_ok=True)

    cmdb = sqlite3.connect(str(cmdb_path))
    cmdb.row_factory = sqlite3.Row
    itsm = sqlite3.connect(str(itsm_path))
    itsm.row_factory = sqlite3.Row

    result = {}
    try:
        for table in ITSM_TABLES:
            if not _table_exists(cmdb, table):
                result[table] = (0, 0)
                continue
            _create_table_from_cmdb(cmdb, itsm, table)
            itsm.commit()

            before = cmdb.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            existing = itsm.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if existing == 0:
                cols = [r[1] for r in cmdb.execute(f"PRAGMA table_info({table})").fetchall()]
                placeholders = ",".join("?" for _ in cols)
                colnames = ",".join(cols)
                rows = cmdb.execute(f"SELECT {colnames} FROM {table}").fetchall()
                for r in rows:
                    try:
                        itsm.execute(
                            f"INSERT OR IGNORE INTO {table} ({colnames}) VALUES ({placeholders})",
                            tuple(r[c] for c in cols),
                        )
                    except sqlite3.Error as exc:
                        logger.warning("migrate %s row failed: %s", table, exc)
                itsm.commit()
            after = itsm.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            result[table] = (before, after)
            logger.info("migrate %s: cmdb=%s itsm=%s", table, before, after)
        itsm.commit()
    finally:
        cmdb.close()
        itsm.close()
    return result
