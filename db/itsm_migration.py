"""Разовая и повторяемая миграция ITSM-таблиц из cmdb.db в itsm.db."""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone, timedelta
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
    "audit_log",
)

EXTRA_TABLES = (
    "attachments",
    "app_users",
)

DIRECTORY_TABLES_DDL = (
    """CREATE TABLE IF NOT EXISTS people (
        user_id INTEGER PRIMARY KEY,
        login TEXT,
        fio TEXT,
        department TEXT,
        position TEXT,
        updated_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS devices (
        device_id INTEGER PRIMARY KEY,
        device_type TEXT,
        model TEXT,
        serial_no TEXT,
        inventory_no TEXT,
        owner TEXT,
        workplace TEXT,
        updated_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS workplaces (
        id INTEGER PRIMARY KEY,
        name TEXT,
        department TEXT,
        location TEXT,
        updated_at TEXT
    )""",
)



STATS_TABLES_DDL = (
    """CREATE TABLE IF NOT EXISTS itsm_user_stats (
        user_id INTEGER PRIMARY KEY,
        total_tickets INTEGER NOT NULL DEFAULT 0,
        active_tickets INTEGER NOT NULL DEFAULT 0,
        past_tickets INTEGER NOT NULL DEFAULT 0,
        last_ticket_number TEXT,
        last_ticket_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS itsm_device_stats (
        device_id INTEGER PRIMARY KEY,
        total_tickets INTEGER NOT NULL DEFAULT 0,
        active_tickets INTEGER NOT NULL DEFAULT 0,
        last_ticket_number TEXT,
        last_ticket_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS itsm_group_stats (
        group_id INTEGER PRIMARY KEY,
        group_name TEXT,
        department TEXT,
        active_tickets INTEGER NOT NULL DEFAULT 0,
        closed_tickets INTEGER NOT NULL DEFAULT 0,
        overdue_tickets INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS itsm_period_stats (
        period TEXT PRIMARY KEY,
        created_count INTEGER NOT NULL DEFAULT 0,
        closed_count INTEGER NOT NULL DEFAULT 0,
        active_count INTEGER NOT NULL DEFAULT 0
    )""",
)

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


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


def _ensure_columns(conn: sqlite3.Connection, table: str,
                    columns: dict[str, str]) -> None:
    if not _table_exists(conn, table):
        return
    existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, decl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")



def _ensure_stats_tables(conn: sqlite3.Connection) -> None:
    for ddl in STATS_TABLES_DDL:
        conn.execute(ddl)


def _parse_iso(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def _recompute_all_stats(conn: sqlite3.Connection) -> None:
    _ensure_stats_tables(conn)
    conn.execute("DELETE FROM itsm_user_stats")
    conn.execute("DELETE FROM itsm_device_stats")
    conn.execute("DELETE FROM itsm_group_stats")
    conn.execute("DELETE FROM itsm_period_stats")

    now = datetime.now(timezone.utc)
    past_statuses = ("closed", "cancelled")

    user_ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT requester_user_id FROM tickets_data WHERE valid_to IS NULL AND requester_user_id IS NOT NULL"
    ).fetchall()]
    for uid in user_ids:
        rows = conn.execute(
            "SELECT ticket_number, status, valid_from FROM tickets_data WHERE valid_to IS NULL AND requester_user_id = ?",
            (uid,),
        ).fetchall()
        total = len(rows)
        active = sum(1 for r in rows if r["status"] not in past_statuses)
        past = total - active
        last = max(rows, key=lambda r: str(r["valid_from"] or ""))
        conn.execute(
            "INSERT INTO itsm_user_stats (user_id, total_tickets, active_tickets, past_tickets, last_ticket_number, last_ticket_at) VALUES (?,?,?,?,?,?)",
            (uid, total, active, past, last["ticket_number"], last["valid_from"]),
        )

    device_ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT td.device_id FROM ticket_devices_data td JOIN tickets_data t ON t.ticket_id = td.ticket_id AND t.valid_to IS NULL WHERE td.valid_to IS NULL"
    ).fetchall()]
    for did in device_ids:
        rows = conn.execute(
            "SELECT t.ticket_number, t.status, t.valid_from FROM tickets_data t JOIN ticket_devices_data td ON td.ticket_id = t.ticket_id AND td.valid_to IS NULL WHERE t.valid_to IS NULL AND td.device_id = ?",
            (did,),
        ).fetchall()
        total = len(rows)
        active = sum(1 for r in rows if r["status"] not in past_statuses)
        last = max(rows, key=lambda r: str(r["valid_from"] or "")) if rows else None
        conn.execute(
            "INSERT INTO itsm_device_stats (device_id, total_tickets, active_tickets, last_ticket_number, last_ticket_at) VALUES (?,?,?,?,?)",
            (did, total, active, last["ticket_number"] if last else None, last["valid_from"] if last else None),
        )

    group_ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT assignment_group_id FROM tickets_data WHERE valid_to IS NULL AND assignment_group_id IS NOT NULL"
    ).fetchall()]
    for gid in group_ids:
        gname = None
        g = conn.execute("SELECT name FROM assignment_groups WHERE group_id = ?", (gid,)).fetchone()
        if g is not None:
            gname = g["name"]
        rows = conn.execute(
            "SELECT status, sla_due_at FROM tickets_data WHERE valid_to IS NULL AND assignment_group_id = ?",
            (gid,),
        ).fetchall()
        active = sum(1 for r in rows if r["status"] not in past_statuses)
        closed = sum(1 for r in rows if r["status"] in ("closed", "cancelled"))
        overdue = 0
        for r in rows:
            if r["status"] in ("resolved", "closed", "cancelled"):
                continue
            due = r["sla_due_at"]
            if due:
                dt = _parse_iso(due)
                if dt is not None and dt < now:
                    overdue += 1
        conn.execute(
            "INSERT INTO itsm_group_stats (group_id, group_name, department, active_tickets, closed_tickets, overdue_tickets) VALUES (?,?,?,?,?,?)",
            (gid, gname, "", active, closed, overdue),
        )

    windows = {"day": timedelta(days=1), "week": timedelta(days=7), "month": timedelta(days=30)}
    for key, delta in windows.items():
        start = now - delta
        created = 0
        closed = 0
        active = 0
        for r in conn.execute("SELECT status, valid_from FROM tickets_data WHERE valid_to IS NULL").fetchall():
            dt = _parse_iso(r["valid_from"])
            if dt is None:
                continue
            if dt >= start:
                created += 1
                if r["status"] in past_statuses:
                    closed += 1
                else:
                    active += 1
        conn.execute(
            "INSERT INTO itsm_period_stats (period, created_count, closed_count, active_count) VALUES (?,?,?,?)",
            (key, created, closed, active),
        )
    conn.commit()

def _create_directory_tables(itsm: sqlite3.Connection) -> None:
    for ddl in DIRECTORY_TABLES_DDL:
        itsm.execute(ddl)


def _create_app_users_table(itsm: sqlite3.Connection) -> None:
    if _table_exists(itsm, "app_users"):
        cols = [r[1] for r in itsm.execute("PRAGMA table_info(app_users)").fetchall()]
        if "password_hash" in cols or "password" in cols:
            itsm.execute("DROP TABLE app_users")
        else:
            return
    itsm.execute(
        """CREATE TABLE app_users (
            id INTEGER PRIMARY KEY,
            login TEXT,
            full_name TEXT,
            role TEXT,
            department TEXT,
            is_active INTEGER,
            user_id INTEGER
        )"""
    )


def _copy_rows(cmdb: sqlite3.Connection, itsm: sqlite3.Connection,
               table: str, where: str = "") -> int:
    if not _table_exists(cmdb, table) or not _table_exists(itsm, table):
        return 0
    cols = [r[1] for r in cmdb.execute(f"PRAGMA table_info({table})").fetchall()]
    itsm_cols = {r[1] for r in itsm.execute(f"PRAGMA table_info({table})").fetchall()}
    common = [c for c in cols if c in itsm_cols]
    if not common:
        return 0
    colnames = ",".join(common)
    placeholders = ",".join("?" for _ in common)
    sql = f"SELECT {colnames} FROM {table}"  # sql-safe
    if where:
        sql += " WHERE " + where
    rows = cmdb.execute(sql).fetchall()
    inserted = 0
    for r in rows:
        try:
            itsm.execute(
                f"INSERT OR IGNORE INTO {table} ({colnames}) VALUES ({placeholders})",
                tuple(r[c] for c in common),
            )
            inserted += 1
        except sqlite3.Error as exc:
            logger.warning("copy %s row failed: %s", table, exc)
    return inserted


def refresh_directory_copies(cmdb_path, itsm_path) -> None:
    """Перечитывает справочники ядра в копии itsm.db."""
    cmdb = sqlite3.connect(str(cmdb_path))
    cmdb.row_factory = sqlite3.Row
    itsm = sqlite3.connect(str(itsm_path))
    itsm.row_factory = sqlite3.Row
    try:
        _create_directory_tables(itsm)
        itsm.commit()
        now = _now()
        # people
        itsm.execute("DELETE FROM people")
        rows = cmdb.execute(
            """SELECT u.user_id,
                      lg.value_text AS login,
                      f.value_text AS fio,
                      d.value_text AS department,
                      p.value_text AS position
               FROM users_data u
               LEFT JOIN attr_login lg ON lg.id = u.login_attr_id
               LEFT JOIN attr_fio f ON f.id = u.fio_attr_id
               LEFT JOIN attr_department d ON d.id = u.department_attr_id
               LEFT JOIN attr_position p ON p.id = u.position_attr_id
               WHERE u.valid_to IS NULL"""
        ).fetchall()
        for r in rows:
            itsm.execute(
                "INSERT INTO people (user_id, login, fio, department, position, updated_at) VALUES (?,?,?,?,?,?)",
                (r["user_id"], r["login"], r["fio"], r["department"], r["position"], now),
            )
        # devices
        itsm.execute("DELETE FROM devices")
        rows = cmdb.execute(
            """SELECT d.device_id, d.device_type, md.value_text AS model,
                      sn.value_text AS serial_no, inv.value_text AS inventory_no,
                      ow.value_text AS owner,
                      (SELECT awc.value_text
                         FROM workplace_equipment_data we
                         JOIN workplaces_data wd ON wd.workplace_id = we.workplace_id
                            AND wd.valid_to IS NULL
                         JOIN attr_workplace_code awc ON awc.id = wd.code_attr_id
                        WHERE we.device_id = d.device_id AND we.valid_to IS NULL
                        LIMIT 1) AS workplace
               FROM devices_data d
               LEFT JOIN attr_model md ON md.id = d.model_attr_id
               LEFT JOIN attr_serial sn ON sn.id = d.serial_no_attr_id
               LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id
               LEFT JOIN attr_fio ow ON ow.id = d.owner_attr_id
               WHERE d.valid_to IS NULL"""
        ).fetchall()
        for r in rows:
            itsm.execute(
                """INSERT INTO devices
                   (device_id, device_type, model, serial_no, inventory_no,
                    owner, workplace, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (r["device_id"], r["device_type"], r["model"], r["serial_no"],
                 r["inventory_no"], r["owner"], r["workplace"], now),
            )
        # workplaces
        itsm.execute("DELETE FROM workplaces")
        rows = cmdb.execute(
            """SELECT w.workplace_id AS id, c.value_text AS name,
                      u.department AS department, r.value_text AS location
               FROM workplaces_data w
               LEFT JOIN attr_workplace_code c ON c.id = w.code_attr_id
               LEFT JOIN attr_room r ON r.id = w.location_attr_id
               LEFT JOIN (SELECT ud.user_id, dep.value_text AS department
                          FROM users_data ud
                          LEFT JOIN attr_department dep ON dep.id = ud.department_attr_id
                          WHERE ud.valid_to IS NULL) u
                 ON u.user_id = w.user_id
               WHERE w.valid_to IS NULL"""
        ).fetchall()
        for r in rows:
            itsm.execute(
                "INSERT INTO workplaces (id, name, department, location, updated_at) VALUES (?,?,?,?,?)",
                (r["id"], r["name"], r["department"], r["location"], now),
            )
        itsm.commit()
    finally:
        cmdb.close()
        itsm.close()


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
            cols = [r[1] for r in cmdb.execute(f"PRAGMA table_info({table})").fetchall()]
            itsm_cols = {r[1] for r in itsm.execute(f"PRAGMA table_info({table})").fetchall()}
            common = [c for c in cols if c in itsm_cols]
            if common:
                colnames = ",".join(common)
                placeholders = ",".join("?" for _ in common)
                rows = cmdb.execute(f"SELECT {colnames} FROM {table}").fetchall()  # sql-safe
                for r in rows:
                    try:
                        itsm.execute(
                            f"INSERT OR IGNORE INTO {table} ({colnames}) VALUES ({placeholders})",
                            tuple(r[c] for c in common),
                        )
                    except sqlite3.Error as exc:
                        logger.warning("migrate %s row failed: %s", table, exc)
            itsm.commit()
            after = itsm.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            result[table] = (before, after)
            logger.info("migrate %s: cmdb=%s itsm=%s", table, before, after)

        if _table_exists(cmdb, "attachments"):
            _create_table_from_cmdb(cmdb, itsm, "attachments")
            itsm.commit()
            _copy_rows(cmdb, itsm, "attachments", "entity = 'tickets'")
            itsm.commit()

        if _table_exists(cmdb, "app_users"):
            _create_app_users_table(itsm)
            itsm.commit()
            rows = cmdb.execute(
                "SELECT id, login, full_name, role, department, is_active, user_id FROM app_users"
            ).fetchall()
            for r in rows:
                itsm.execute(
                    "INSERT OR REPLACE INTO app_users (id, login, full_name, role, department, is_active, user_id) VALUES (?,?,?,?,?,?,?)",
                    (r["id"], r["login"], r["full_name"], r["role"], r["department"], r["is_active"], r["user_id"]),
                )
            itsm.commit()

        _ensure_columns(itsm, "tickets_data", {
            "requester_fio": "TEXT",
            "requester_login": "TEXT",
        })
        _ensure_columns(itsm, "ticket_devices_data", {
            "device_title": "TEXT",
        })
        itsm.commit()

        if _table_exists(itsm, "tickets_data") and _table_exists(cmdb, "users"):
            rows = itsm.execute(
                "SELECT row_id, requester_user_id FROM tickets_data WHERE requester_fio IS NULL"
            ).fetchall()
            for r in rows:
                if r["requester_user_id"] is None:
                    continue
                u = cmdb.execute(
                    "SELECT fio, login FROM users WHERE user_id = ? AND valid_to IS NULL",
                    (r["requester_user_id"],),
                ).fetchone()
                if u is not None:
                    itsm.execute(
                        "UPDATE tickets_data SET requester_fio = ?, requester_login = ? WHERE row_id = ?",
                        (u["fio"], u["login"], r["row_id"]),
                    )
        if _table_exists(itsm, "ticket_devices_data") and _table_exists(cmdb, "devices"):
            rows = itsm.execute(
                "SELECT row_id, device_id FROM ticket_devices_data WHERE device_title IS NULL"
            ).fetchall()
            for r in rows:
                d = cmdb.execute(
                    "SELECT name, inventory_no FROM devices WHERE device_id = ? AND valid_to IS NULL",
                    (r["device_id"],),
                ).fetchone()
                if d is not None:
                    title = d["name"] or d["inventory_no"]
                    itsm.execute(
                        "UPDATE ticket_devices_data SET device_title = ? WHERE row_id = ?",
                        (title, r["row_id"]),
                    )
        itsm.commit()

        _create_directory_tables(itsm)
        itsm.commit()
        try:
            refresh_directory_copies(cmdb_path, itsm_path)
        except Exception as exc:
            logger.warning("directory refresh failed: %s", exc)

        _ensure_stats_tables(itsm)
        itsm.commit()
        _recompute_all_stats(itsm)

        itsm.executescript(
            """
            DROP VIEW IF EXISTS tickets;
            CREATE VIEW tickets AS
                SELECT t.row_id, t.ticket_id, t.ticket_number, t.ticket_type, t.title,
                       t.description, t.status, t.priority, t.requester_user_id,
                       t.requester_login AS requester_login, t.requester_fio AS requester_fio,
                       t.assignment_group_id, g.code AS assignment_group_code,
                       g.name AS assignment_group_name,
                       t.cartridge_id,
                       t.assignee_app_user_id, au.login AS assignee_login,
                       t.parent_ticket_id, pt.ticket_number AS parent_ticket_number,
                       t.sla_due_at, t.sla_paused_at, t.resolution_summary,
                       t.change_risk, t.rollback_plan, t.created_by,
                       t.valid_from, t.valid_to
                FROM tickets_data t
                LEFT JOIN assignment_groups g ON g.group_id = t.assignment_group_id
                LEFT JOIN app_users au ON au.id = t.assignee_app_user_id
                LEFT JOIN tickets_data pt ON pt.ticket_id = t.parent_ticket_id
                     AND pt.valid_to IS NULL;

            DROP VIEW IF EXISTS ticket_devices;
            CREATE VIEW ticket_devices AS
                SELECT td.row_id, td.ticket_id, t.ticket_number, td.device_id,
                       dc.device_type, dc.inventory_no, td.device_title AS name,
                       td.valid_from, td.valid_to
                FROM ticket_devices_data td
                LEFT JOIN tickets_data t ON t.ticket_id = td.ticket_id
                     AND t.valid_to IS NULL
                LEFT JOIN devices dc ON dc.device_id = td.device_id;
            """
        )
        itsm.commit()

    finally:
        cmdb.close()
        itsm.close()
    return result
