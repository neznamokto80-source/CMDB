"""
ITSM-контур: взаимодействия (HD), инциденты (INC) и изменения (CHG).

Тикеты версионные (SCD2): изменение закрывает старую версию и вставляет
новую в одной транзакции. Связи с КЕ тоже версионные. Ход работ пишется в
ticket_activities (с флагом is_public для портала заявителя), значимые
действия — в audit_log.
"""
from __future__ import annotations

import logging
import shutil
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db.connection import Database
from repositories.audit import AuditRepository
from utils.errors import (
    AccessDeniedError, ConflictError, NotFoundError, ValidationError,
)
from utils.timeutil import ISO_FORMAT, next_after, now_utc

logger = logging.getLogger(__name__)

#: Тип тикета: подпись, префикс номера и название.
TICKET_TYPES = {
    "interaction": ("Взаимодействие", "HD", "Обращение"),
    "incident": ("Инцидент", "INC", "Инцидент"),
    "change": ("Изменение", "CHG", "Изменение"),
}
NUMBER_PREFIX = {key: value[1] for key, value in TICKET_TYPES.items()}
TYPE_BY_PREFIX = {value[1]: key for key, value in TICKET_TYPES.items()}

STATUS_LABELS = {
    "new": "Новый",
    "in_progress": "В работе",
    "waiting": "В ожидании (заморожена)",
    "approval": "Согласование",
    "escalated": "В работе (эскалировано)",
    "resolved": "Решён",
    "closed": "Закрыт",
}
PRIORITY_LABELS = {
    "critical": "Критический",
    "high": "Высокий",
    "medium": "Средний",
    "low": "Низкий",
}
ACTIVITY_LABELS = {
    "comment": "Комментарий",
    "status_change": "Смена статуса",
    "group_change": "Смена группы",
    "escalation": "Эскалация",
    "approval": "Согласование",
}

#: Допустимые переходы статусов.
ALLOWED_TRANSITIONS = {
    "new": ("in_progress", "waiting", "approval", "resolved", "closed"),
    "in_progress": ("waiting", "resolved", "approval", "closed"),
    "waiting": ("in_progress", "resolved"),
    "approval": ("in_progress", "closed"),
    "escalated": ("in_progress", "resolved"),
    "resolved": ("closed", "in_progress"),
    "closed": (),
}
#: Для изменения доступна ветка согласования.
CHANGE_EXTRA = {"new": ("approval",), "in_progress": ("approval",),
                "approval": ("in_progress", "closed")}

TICKET_COLUMNS = (
    "ticket_id", "ticket_number", "ticket_type", "title", "description",
    "status", "priority", "requester_user_id", "requester_fio",
    "requester_login", "assignment_group_id",
    "cartridge_id", "assignee_app_user_id", "parent_ticket_id", "sla_due_at",
    "sla_paused_at", "resolution_summary", "change_risk", "rollback_plan",
    "created_by",
)


def _parse(text: str) -> datetime:
    """Разбор отметки времени: ISO с долями секунды или без них."""
    value = str(text).strip()
    try:
        moment = datetime.strptime(value, ISO_FORMAT)
    except ValueError:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _fmt(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(ISO_FORMAT)


class ITSMService:
    """Рабочие группы, SLA, тикеты, эскалация и цепочка HD → INC → CHG."""

    def __init__(self, database: Database, user: str = "",
                 core_database: Database | None = None, role: str = ""):
        self.db = database
        self.core = core_database if core_database is not None else database
        self.user = user or "system"
        self.role = str(role or "").strip().lower()
    def refresh_directories(self) -> None:
        """Обновляет копии справочников ядра в itsm.db."""
        try:
            from db.itsm_migration import refresh_directory_copies
            refresh_directory_copies(self.core.path, self.db.path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Обновление копий справочников не выполнено: %s", exc)

    def user_stats_list(self, department: str = "") -> list[dict]:
        from db.introspect import table_exists

        try:
            conn = self.db.connection()
            self._ensure_stats_tables(conn)
        except Exception:
            return []
        # В отдельном itsm.db есть копия справочника people. Во внешней
        # СУБД (и в общей базе) е¹ нет: читаем представление users.
        source = "people" if table_exists(conn, "people") else "users"
        sql = ("SELECT p.user_id, p.login, p.fio, p.department, "
               "COALESCE(s.total_tickets, 0) AS total_tickets, "
               "COALESCE(s.active_tickets, 0) AS active_tickets, "
               "COALESCE(s.past_tickets, 0) AS past_tickets, "
               "s.last_ticket_number, s.last_ticket_at "
               f"FROM {source} p LEFT JOIN itsm_user_stats s ON s.user_id = p.user_id")
        conditions: list[str] = []
        params = []
        if source == "users":
            conditions.append("p.valid_to IS NULL")
        if department:
            conditions.append("p.department = ?")
            params.append(department)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY p.fio"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def user_stats_detail(self, user_id: int) -> dict:
        conn = self.db.connection()
        self._ensure_stats_tables(conn)
        row = conn.execute("SELECT * FROM itsm_user_stats WHERE user_id = ?", (int(user_id),)).fetchone()
        stats = dict(row) if row is not None else {
            "user_id": int(user_id), "total_tickets": 0,
            "active_tickets": 0, "past_tickets": 0,
            "last_ticket_number": None, "last_ticket_at": None,
        }
        tickets = self.db.query(
            "SELECT ticket_number, ticket_type, title, status, valid_from "
            "FROM tickets_data WHERE valid_to IS NULL AND requester_user_id = ? "
            "ORDER BY valid_from DESC LIMIT 5", (int(user_id),),
        )
        stats["tickets"] = tickets
        return stats

    def period_stats(self) -> list[dict]:
        try:
            conn = self.db.connection()
            self._ensure_stats_tables(conn)
            return [dict(r) for r in conn.execute("SELECT * FROM itsm_period_stats ORDER BY period").fetchall()]
        except Exception:
            return []

    def _ensure_stats_tables(self, conn) -> None:
        # Сначала проверка существования: во внешних СУБД (MSSQL) повторный
        # CREATE TABLE с ошибкой внутри транзакции делает её неоткатываемой.
        # Первичный ключ объявлен отдельной строкой: так перевод диалектов
        # не делает из user_id/device_id IDENTITY (MSSQL не даёт вставить
        # в IDENTITY явное значение).
        from db.introspect import table_exists
        tables = (
            ("itsm_user_stats",
             """CREATE TABLE IF NOT EXISTS itsm_user_stats (
            user_id INTEGER NOT NULL, total_tickets INTEGER NOT NULL DEFAULT 0,
            active_tickets INTEGER NOT NULL DEFAULT 0, past_tickets INTEGER NOT NULL DEFAULT 0,
            last_ticket_number TEXT, last_ticket_at TEXT, PRIMARY KEY (user_id))"""),
            ("itsm_device_stats",
             """CREATE TABLE IF NOT EXISTS itsm_device_stats (
            device_id INTEGER NOT NULL, total_tickets INTEGER NOT NULL DEFAULT 0,
            active_tickets INTEGER NOT NULL DEFAULT 0, last_ticket_number TEXT,
            last_ticket_at TEXT, PRIMARY KEY (device_id))"""),
            ("itsm_group_stats",
             """CREATE TABLE IF NOT EXISTS itsm_group_stats (
            group_id INTEGER NOT NULL, group_name TEXT, department TEXT,
            active_tickets INTEGER NOT NULL DEFAULT 0, closed_tickets INTEGER NOT NULL DEFAULT 0,
            overdue_tickets INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (group_id))"""),
            ("itsm_period_stats",
             """CREATE TABLE IF NOT EXISTS itsm_period_stats (
            period TEXT PRIMARY KEY, created_count INTEGER NOT NULL DEFAULT 0,
            closed_count INTEGER NOT NULL DEFAULT 0, active_count INTEGER NOT NULL DEFAULT 0)"""),
        )
        for name, ddl in tables:
            if not table_exists(conn, name):
                conn.execute(ddl)

    def _is_past_status(self, status) -> bool:
        return str(status) in ("closed", "cancelled")

    def _recompute_user_stats(self, conn, user_id) -> None:
        if user_id is None:
            return
        self._ensure_stats_tables(conn)
        conn.execute("DELETE FROM itsm_user_stats WHERE user_id = ?", (int(user_id),))
        rows = conn.execute(
            "SELECT ticket_number, status, valid_from FROM tickets_data WHERE valid_to IS NULL AND requester_user_id = ?",
            (int(user_id),),
        ).fetchall()
        if not rows:
            return
        total = len(rows)
        active = sum(1 for r in rows if not self._is_past_status(r["status"]))
        past = total - active
        last = max(rows, key=lambda r: str(r["valid_from"] or ""))
        conn.execute(
            "INSERT INTO itsm_user_stats (user_id, total_tickets, active_tickets, past_tickets, last_ticket_number, last_ticket_at) VALUES (?,?,?,?,?,?)",
            (int(user_id), total, active, past, last["ticket_number"], last["valid_from"]),
        )

    def _recompute_device_stats(self, conn, device_id) -> None:
        if device_id is None:
            return
        self._ensure_stats_tables(conn)
        conn.execute("DELETE FROM itsm_device_stats WHERE device_id = ?", (int(device_id),))
        rows = conn.execute(
            "SELECT t.ticket_number, t.status, t.valid_from FROM tickets_data t JOIN ticket_devices_data td ON td.ticket_id = t.ticket_id AND td.valid_to IS NULL WHERE t.valid_to IS NULL AND td.device_id = ?",
            (int(device_id),),
        ).fetchall()
        if not rows:
            return
        total = len(rows)
        active = sum(1 for r in rows if not self._is_past_status(r["status"]))
        last = max(rows, key=lambda r: str(r["valid_from"] or ""))
        conn.execute(
            "INSERT INTO itsm_device_stats (device_id, total_tickets, active_tickets, last_ticket_number, last_ticket_at) VALUES (?,?,?,?,?)",
            (int(device_id), total, active, last["ticket_number"], last["valid_from"]),
        )

    def _recompute_group_stats(self, conn, group_id) -> None:
        if group_id is None:
            return
        self._ensure_stats_tables(conn)
        conn.execute("DELETE FROM itsm_group_stats WHERE group_id = ?", (int(group_id),))
        gname = None
        g = conn.execute("SELECT name FROM assignment_groups WHERE group_id = ?", (int(group_id),)).fetchone()
        if g is not None:
            gname = g["name"]
        rows = conn.execute(
            "SELECT status, sla_due_at FROM tickets_data WHERE valid_to IS NULL AND assignment_group_id = ?",
            (int(group_id),),
        ).fetchall()
        if not rows:
            return
        active = sum(1 for r in rows if not self._is_past_status(r["status"]))
        closed = sum(1 for r in rows if self._is_past_status(r["status"]))
        overdue = 0
        now = datetime.now(timezone.utc)
        for r in rows:
            if self._is_past_status(r["status"]) or str(r["status"]) == "resolved":
                continue
            due = r["sla_due_at"]
            if due:
                try:
                    if _parse(str(due)) < now:
                        overdue += 1
                except ValueError:
                    pass
        conn.execute(
            "INSERT INTO itsm_group_stats (group_id, group_name, department, active_tickets, closed_tickets, overdue_tickets) VALUES (?,?,?,?,?,?)",
            (int(group_id), gname, "", active, closed, overdue),
        )

    def _recompute_period_stats(self, conn) -> None:
        self._ensure_stats_tables(conn)
        conn.execute("DELETE FROM itsm_period_stats")
        now = datetime.now(timezone.utc)
        past_statuses = ("closed", "cancelled")
        windows = {"day": timedelta(days=1), "week": timedelta(days=7), "month": timedelta(days=30)}
        for key, delta in windows.items():
            start = now - delta
            created = closed = active = 0
            for r in conn.execute("SELECT status, valid_from FROM tickets_data WHERE valid_to IS NULL").fetchall():
                try:
                    dt = _parse(str(r["valid_from"]))
                except ValueError:
                    continue
                if dt >= start:
                    created += 1
                    if str(r["status"]) in past_statuses:
                        closed += 1
                    else:
                        active += 1
            conn.execute(
                "INSERT INTO itsm_period_stats (period, created_count, closed_count, active_count) VALUES (?,?,?,?)",
                (key, created, closed, active),
            )

    def _recompute_ticket_stats(self, conn, ticket) -> None:
        if not ticket:
            return
        self._ensure_stats_tables(conn)
        self._recompute_user_stats(conn, ticket.get("requester_user_id"))
        self._recompute_group_stats(conn, ticket.get("assignment_group_id"))
        rows = conn.execute(
            "SELECT device_id FROM ticket_devices_data WHERE ticket_id = ? AND valid_to IS NULL",
            (int(ticket["ticket_id"]),),
        ).fetchall()
        for r in rows:
            self._recompute_device_stats(conn, r["device_id"])
        self._recompute_period_stats(conn)

    # ------------------------------------------------------------------ #
    #  Рабочие группы
    # ------------------------------------------------------------------ #
    def list_groups(self) -> list[dict]:
        rows = self.db.query(
            "SELECT g.*, (SELECT COUNT(*) FROM assignment_group_members m"
            " WHERE m.group_id = g.group_id) AS members"
            " FROM assignment_groups g WHERE g.deleted = 0 ORDER BY g.name"
        )
        return [dict(row) for row in rows]

    def create_group(self, code: str, name: str, description: str = "",
                     support_line: str = "", default_sla_rule_id=None) -> int:
        text_code = str(code or "").strip().upper()
        title = str(name or "").strip()
        if not text_code or not title:
            raise ValidationError("name", "Укажите код и название группы")
        with self.db.transaction() as conn:
            exists = conn.execute(
                "SELECT 1 FROM assignment_groups WHERE code = ? AND deleted = 0",
                (text_code,),
            ).fetchone()
            if exists:
                raise ConflictError("Группа с таким кодом уже есть")
            duplicate_name = any(
                str(row["name"]).strip().casefold() == title.casefold()
                for row in conn.execute(
                    "SELECT name FROM assignment_groups WHERE deleted = 0"
                ).fetchall()
            )
            if duplicate_name:
                raise ConflictError("Группа с таким названием уже есть")
            cursor = conn.execute(
                "INSERT INTO assignment_groups(code, name, description, "
                "support_line, default_sla_rule_id, deleted) VALUES (?,?,?,?,?,0)",
                (text_code, title, str(description or "").strip(),
                 str(support_line or "").strip(),
                 int(default_sla_rule_id) if default_sla_rule_id not in (None, "") else None),
            )
            group_id = int(cursor.lastrowid)
            AuditRepository.write(
                conn, "assignment_groups", text_code, "CREATE", now_utc(),
                self.user, {"name": title},
            )
        return group_id

    def update_group(self, group_id: int, name: str,
                     description: str | None = None,
                     support_line: str | None = None,
                     default_sla_rule_id=None) -> None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM assignment_groups WHERE group_id = ? AND deleted = 0",
                (int(group_id),),
            ).fetchone()
            if row is None:
                raise NotFoundError("Группа не найдена")
            title = str(name or "").strip()
            if not title:
                raise ValidationError("name", "Укажите название группы")
            duplicate_name = any(
                int(row["group_id"]) != int(group_id)
                and str(row["name"]).strip().casefold() == title.casefold()
                for row in conn.execute(
                    "SELECT group_id, name FROM assignment_groups WHERE deleted = 0"
                ).fetchall()
            )
            if duplicate_name:
                raise ConflictError("Группа с таким названием уже есть")
            desc = row["description"] if description is None else str(description).strip()
            line = row["support_line"] if support_line is None else str(support_line or "").strip()
            sla = row["default_sla_rule_id"] if default_sla_rule_id is None else (
                int(default_sla_rule_id) if default_sla_rule_id not in (None, "") else None
            )
            conn.execute(
                "UPDATE assignment_groups SET name = ?, description = ?, "
                "support_line = ?, default_sla_rule_id = ? WHERE group_id = ?",
                (title, desc, line, sla, int(group_id)),
            )
            AuditRepository.write(
                conn, "assignment_groups", str(row["code"]), "UPDATE",
                now_utc(), self.user, {"name": [row["name"], title]},
            )

    def rename_group(self, group_id: int, name: str,
                    description: str | None = None, **kwargs) -> None:
        self.update_group(group_id, name, description, **kwargs)

    def archive_group(self, group_id: int) -> None:
        self.delete_group(group_id)

    def delete_group(self, group_id: int) -> None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM assignment_groups WHERE group_id = ? AND deleted = 0",
                (int(group_id),),
            ).fetchone()
            if row is None:
                raise NotFoundError("Группа не найдена")
            conn.execute(
                "UPDATE assignment_groups SET deleted = 1 WHERE group_id = ?",
                (int(group_id),),
            )
            AuditRepository.write(
                conn, "assignment_groups", str(row["code"]), "DELETE",
                now_utc(), self.user, {"deleted": [0, 1]},
            )

    def add_member(self, group_id: int, app_user_id: int,
                   is_lead: bool = False) -> None:
        if self.core.query_one(
                "SELECT id FROM app_users WHERE id = ?", (int(app_user_id),)
        ) is None:
            raise NotFoundError("Учётная запись не найдена")
        with self.db.transaction() as conn:
            # Портативный upsert: UPDATE, а при отсутствии строки — INSERT.
            updated = conn.execute(
                "UPDATE assignment_group_members SET is_lead = ?"
                " WHERE group_id = ? AND app_user_id = ?",
                (1 if is_lead else 0, int(group_id), int(app_user_id)),
            )
            if getattr(updated, "rowcount", 0) == 0:
                conn.execute(
                    "INSERT INTO assignment_group_members(group_id,"
                    " app_user_id, is_lead) VALUES (?,?,?)",
                    (int(group_id), int(app_user_id), 1 if is_lead else 0),
                )
            AuditRepository.write(
                conn, "assignment_group_members",
                f"{int(group_id)}:{int(app_user_id)}", "ATTACH", now_utc(),
                self.user, {"group_id": int(group_id), "user_id": int(app_user_id)},
            )

    def remove_member(self, group_id: int, app_user_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "DELETE FROM assignment_group_members"
                " WHERE group_id = ? AND app_user_id = ?",
                (int(group_id), int(app_user_id)),
            )
            AuditRepository.write(
                conn, "assignment_group_members",
                f"{int(group_id)}:{int(app_user_id)}", "DETACH", now_utc(),
                self.user, {},
            )

    def group_members(self, group_id: int) -> list[dict]:
        members = self.db.query(
            "SELECT group_id, app_user_id, is_lead"
            " FROM assignment_group_members WHERE group_id = ?",
            (int(group_id),),
        )
        result = []
        for m in members:
            u = self.core.query_one(
                "SELECT login, full_name, role, department"
                " FROM app_users WHERE id = ?",
                (int(m["app_user_id"]),),
            )
            if u is None:
                continue
            item = dict(m)
            item.update(dict(u))
            result.append(item)
        result.sort(key=lambda x: (not bool(x.get("is_lead")), str(x.get("login") or "")))
        return result

    def available_users(self) -> list[dict]:
        """Учётные записи, которых можно включить в группу."""
        rows = self.core.query(
            "SELECT id AS app_user_id, login, full_name, role, department"
            " FROM app_users WHERE is_active = 1 ORDER BY login"
        )
        return [dict(row) for row in rows]

    def groups_for_user(self, login: str) -> list[dict]:
        account = self.core.query_one(
            "SELECT id FROM app_users WHERE login = ?",
            (str(login or "").strip().lower(),),
        )
        if account is None:
            return []
        rows = self.db.query(
            "SELECT g.group_id, g.code, g.name, m.is_lead"
            " FROM assignment_group_members m"
            " JOIN assignment_groups g ON g.group_id = m.group_id"
            " WHERE m.app_user_id = ? AND g.deleted = 0 ORDER BY g.name",
            (int(account["id"]),),
        )
        return [dict(row) for row in rows]

    def group_assignees(self, group_id: int | None) -> list[dict]:
        """Исполнители выбранной группы (для маршрутизации)."""
        if not group_id:
            return []
        return self.group_members(int(group_id))

    # ------------------------------------------------------------------ #
    #  SLA
    # ------------------------------------------------------------------ #
    def list_sla_rules(self) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM sla_rules ORDER BY ticket_type, priority"
        )
        return [dict(row) for row in rows]

    def save_sla_rule(self, ticket_type: str, priority: str,
                      response_minutes: int, resolution_minutes: int,
                      active: bool = True, rule_id: int | None = None,
                      description: str = "") -> int:
        if ticket_type not in TICKET_TYPES:
            raise ValidationError("ticket_type", "Неизвестный тип тикета")
        if priority not in PRIORITY_LABELS:
            raise ValidationError("priority", "Неизвестный приоритет")
        response = int(response_minutes)
        resolution = int(resolution_minutes)
        if response < 0 or resolution <= 0:
            raise ValidationError("sla", "Нормативы SLA должны быть положительными")
        text = str(description or "").strip()
        with self.db.transaction() as conn:
            if rule_id is not None:
                conn.execute(
                    "UPDATE sla_rules SET ticket_type = ?, priority = ?,"
                    " response_minutes = ?, resolution_minutes = ?, active = ?,"
                    " description = CASE WHEN ? <> '' THEN ? ELSE description END"
                    " WHERE rule_id = ?",
                    (ticket_type, priority, response, resolution,
                     1 if active else 0, text, text, int(rule_id)),
                )
                target = int(rule_id)
            else:
                row = conn.execute(
                    "SELECT rule_id, description FROM sla_rules"
                    " WHERE ticket_type = ? AND priority = ?",
                    (ticket_type, priority),
                ).fetchone()
                if row is not None:
                    keep = text or str(row["description"] or "")
                    conn.execute(
                        "UPDATE sla_rules SET response_minutes = ?,"
                        " resolution_minutes = ?, active = ?, description = ?"
                        " WHERE rule_id = ?",
                        (response, resolution, 1 if active else 0, keep,
                         int(row["rule_id"])),
                    )
                    target = int(row["rule_id"])
                else:
                    cursor = conn.execute(
                        "INSERT INTO sla_rules(ticket_type, priority,"
                        " response_minutes, resolution_minutes, active,"
                        " description) VALUES (?,?,?,?,?,?)",
                        (ticket_type, priority, response, resolution,
                         1 if active else 0, text),
                    )
                    target = int(cursor.lastrowid)
            AuditRepository.write(
                conn, "sla_rules", f"{ticket_type}:{priority}", "UPDATE",
                now_utc(), self.user,
                {"response_minutes": response,
                 "resolution_minutes": resolution,
                 "description": text},
            )
        return target

    def sla_rule(self, ticket_type: str, priority: str) -> dict:
        """Действующий норматив: точное совпадение или средний приоритет."""
        row = self.db.query_one(
            "SELECT * FROM sla_rules WHERE ticket_type = ? AND priority = ?"
            " AND active = 1",
            (ticket_type, priority),
        )
        if row is None:
            row = self.db.query_one(
                "SELECT * FROM sla_rules WHERE ticket_type = ?"
                " AND priority = 'medium' AND active = 1",
                (ticket_type,),
            )
        if row is None:
            row = self.db.query_one(
                "SELECT * FROM sla_rules WHERE ticket_type = ? AND active = 1"
                " ORDER BY rule_id LIMIT 1",
                (ticket_type,),
            )
        if row is None:
            raise ValidationError("sla", "Нет действующего правила SLA")
        return dict(row)

    def calculate_due(self, ticket_type: str, priority: str,
                      start: datetime | None = None) -> str:
        """Срок решения по SLA от указанного момента (или сейчас)."""
        rule = self.sla_rule(ticket_type, priority)
        if isinstance(start, str):
            base = _parse(start)
        else:
            base = start or datetime.now(timezone.utc)
        due = base + timedelta(minutes=int(rule["resolution_minutes"]))
        return _fmt(due)

    # ------------------------------------------------------------------ #
    #  Служебные чтения
    # ------------------------------------------------------------------ #
    def _app_user(self, conn: sqlite3.Connection, login: str) -> dict | None:
        row = self.core.query_one(
            "SELECT * FROM app_users WHERE login = ?",
            (str(login or "").strip().lower(),),
        )
        return dict(row) if row else None

    def _current_row(self, conn: sqlite3.Connection, ticket_number: str) -> dict:
        text = str(ticket_number or "").strip().upper()
        row = conn.execute(
            "SELECT * FROM tickets_data WHERE ticket_number = ?"
            " AND valid_to IS NULL",
            (text,),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Тикет «{text}» не найден")
        return dict(row)

    def get_ticket(self, ticket_number: str) -> dict | None:
        row = self.db.query_one(
            "SELECT * FROM tickets WHERE ticket_number = ? AND valid_to IS NULL",
            (str(ticket_number or "").strip().upper(),),
        )
        return dict(row) if row else None

    def get_ticket_by_id(self, ticket_id: int) -> dict | None:
        row = self.db.query_one(
            "SELECT * FROM tickets WHERE ticket_id = ? AND valid_to IS NULL",
            (int(ticket_id),),
        )
        return dict(row) if row else None

    def ticket_history(self, ticket_number: str) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM tickets WHERE ticket_number = ?"
            " ORDER BY valid_from DESC, row_id DESC",
            (str(ticket_number or "").strip().upper(),),
        )
        return [dict(row) for row in rows]

    def requester_user_id_for(self, login: str) -> int | None:
        """Пользователь CMDB (users_data.user_id) для учётной записи."""
        account = self.core.query_one(
            "SELECT * FROM app_users WHERE login = ?",
            (str(login or "").strip().lower(),),
        )
        if account is None:
            return None
        if account["user_id"]:
            return int(account["user_id"])
        row = self.core.query_one(
            "SELECT user_id FROM users WHERE login = ? AND valid_to IS NULL",
            (str(account["login"]),),
        )
        return int(row["user_id"]) if row else None

    def _resolve_user_id(self, value) -> int | None:
        if value is None or value == "":
            return None
        if isinstance(value, int) or str(value).isdigit():
            return int(value)
        return self.requester_user_id_for(str(value))

    def _app_user_id(self, conn: sqlite3.Connection, login: str) -> int | None:
        account = self._app_user(None, login)
        return int(account["id"]) if account else None

    def _next_number(self, conn: sqlite3.Connection, ticket_type: str) -> str:
        prefix = NUMBER_PREFIX[ticket_type]
        row = conn.execute(
            "SELECT last_number FROM ticket_counters WHERE ticket_type = ?",
            (ticket_type,),
        ).fetchone()
        last = int(row["last_number"]) if row else 0
        rows = conn.execute(
            "SELECT ticket_number FROM tickets_data"
            " WHERE ticket_type = ? AND ticket_number LIKE ?",
            (ticket_type, f"{prefix}-%"),
        ).fetchall()
        for item in rows:
            tail = str(item["ticket_number"])[len(prefix) + 1:]
            if tail.isdigit():
                last = max(last, int(tail))
        last += 1
        updated = conn.execute(
            "UPDATE ticket_counters SET last_number = ? WHERE ticket_type = ?",
            (last, ticket_type),
        )
        if getattr(updated, "rowcount", 0) == 0:
            conn.execute(
                "INSERT INTO ticket_counters(ticket_type, last_number)"
                " VALUES (?,?)",
                (ticket_type, last),
            )
        return f"{prefix}-{last:05d}"

    # ------------------------------------------------------------------ #
    #  Создание и версии
    # ------------------------------------------------------------------ #

    def _has_column(self, table: str, column: str) -> bool:
        try:
            from db.introspect import table_columns
            return column in table_columns(self.db.connection(), table)
        except Exception:  # noqa: BLE001
            return False

    def _insert_ticket(
        self,
        conn: sqlite3.Connection,
        ticket_type: str,
        title: str,
        description: str = "",
        *,
        requester_user_id: int | None = None,
        assignment_group_id: int | None = None,
        cartridge_id: int | None = None,
        priority: str = "medium",
        status: str = "new",
        assignee_app_user_id: int | None = None,
        parent_ticket_id: int | None = None,
        change_risk: str = "",
        rollback_plan: str = "",
        devices: list | None = None,
        author: str = "",
        moment: str | None = None,
    ) -> dict:
        if ticket_type not in TICKET_TYPES:
            raise ValidationError("ticket_type", "Неизвестный тип тикета")
        if priority not in PRIORITY_LABELS:
            priority = "medium"
        text_title = str(title or "").strip()
        if not text_title:
            raise ValidationError("title", "Укажите краткое описание")
        ticket_number = self._next_number(conn, ticket_type)
        created = moment or now_utc()
        author = str(author or self.user)
        requester_fio = None
        requester_login = None
        if requester_user_id is not None:
            row = self.core.query_one(
                "SELECT fio, login FROM users WHERE user_id = ? AND valid_to IS NULL",
                (int(requester_user_id),),
            )
            if row is not None:
                requester_fio = row["fio"]
                requester_login = row["login"]
        columns = ["ticket_id", "ticket_number", "ticket_type", "title",
                   "description", "status", "priority", "requester_user_id"]
        values = [0, ticket_number, ticket_type, text_title,
                  str(description or ""), status, priority, requester_user_id]
        if self._has_column("tickets_data", "requester_fio"):
            columns += ["requester_fio", "requester_login"]
            values += [requester_fio, requester_login]
        columns += ["assignment_group_id", "cartridge_id", "assignee_app_user_id",
                    "parent_ticket_id", "sla_due_at", "sla_paused_at",
                    "resolution_summary", "change_risk", "rollback_plan",
                    "created_by", "valid_from", "valid_to"]
        values += [assignment_group_id, cartridge_id, assignee_app_user_id,
                   parent_ticket_id,
                   self.calculate_due(ticket_type, priority, _parse(created)),
                   None, "", str(change_risk or ""), str(rollback_plan or ""),
                   author, created, None]
        cursor = conn.execute(
            f"INSERT INTO tickets_data ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            tuple(values),
        )
        row_id = int(cursor.lastrowid)
        conn.execute(
            "UPDATE tickets_data SET ticket_id = ? WHERE row_id = ?",
            (row_id, row_id),
        )
        ticket_id = row_id
        for device in devices or []:
            device_id = device.get("device_id") if isinstance(device, dict) else device
            resolved = self._device_id(conn, device_id)
            if resolved is None:
                continue
            title = None
            row = self.core.query_one(
                "SELECT name, inventory_no FROM devices WHERE device_id = ? AND valid_to IS NULL",
                (int(resolved),),
            )
            if row is not None:
                title = row["name"] or row["inventory_no"]
            if self._has_column("ticket_devices_data", "device_title"):
                conn.execute(
                    "INSERT OR IGNORE INTO ticket_devices_data"
                    " (ticket_id, device_id, device_title, valid_from, valid_to) VALUES (?,?,?,?,NULL)",
                    (ticket_id, resolved, title, created),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO ticket_devices_data"
                    " (ticket_id, device_id, valid_from, valid_to) VALUES (?,?,?,NULL)",
                    (ticket_id, resolved, created),
                )
        AuditRepository.write(
            conn, "tickets", ticket_number, "CREATE", created, author,
            {"ticket_type": ticket_type, "title": text_title,
             "status": status, "priority": priority},
        )
        self._activity(
            conn, ticket_id, "status_change", author,
            f"Создан {ticket_number} ({TICKET_TYPES[ticket_type][0]})",
            created, is_public=0,
        )
        # Возвращаем полную строку версии: её же использует _replace_version.
        row = conn.execute(
            "SELECT * FROM tickets_data WHERE row_id = ?", (row_id,)
        ).fetchone()
        created_row = dict(row)
        self._recompute_ticket_stats(conn, created_row)
        return created_row

    def _device_id(self, conn: sqlite3.Connection, value) -> int | None:
        text = str(value or "").strip()
        if not text:
            return None
        if text.isdigit():
            row = self.core.query_one(
                "SELECT device_id FROM devices_data WHERE device_id = ?"
                " AND valid_to IS NULL",
                (int(text),),
            )
            if row is not None:
                return int(row["device_id"])
        row = self.core.query_one(
            "SELECT device_id FROM devices WHERE inventory_no = ?"
            " AND valid_to IS NULL",
            (text.upper(),),
        )
        return int(row["device_id"]) if row else None

    def _activity(self, conn: sqlite3.Connection, ticket_id: int,
                  activity_type: str, author: str, message: str,
                  moment: str | None = None, is_public: int = 0) -> int:
        cursor = conn.execute(
            "INSERT INTO ticket_activities"
            " (ticket_id, activity_type, author_login, message, created_at,"
            "  is_public) VALUES (?,?,?,?,?,?)",
            (int(ticket_id), str(activity_type), str(author or "system"),
             str(message or ""), moment or now_utc(), 1 if is_public else 0),
        )
        return int(cursor.lastrowid)

    def _replace_version(self, conn: sqlite3.Connection, current: dict,
                         changes: dict, author: str, moment: str) -> dict:
        """Закрывает текущую версию и вставляет новую в той же транзакции."""
        # Две версии не могут иметь одну отметку времени: сдвигаем на шаг.
        if str(current.get("valid_from") or "") >= str(moment):
            moment = next_after(str(current["valid_from"]))
        merged = dict(current)
        merged.update(changes)
        if "requester_user_id" in changes:
            rid = merged.get("requester_user_id")
            if rid is not None:
                row = self.core.query_one(
                    "SELECT fio, login FROM users WHERE user_id = ? AND valid_to IS NULL",
                    (int(rid),),
                )
                merged["requester_fio"] = row["fio"] if row is not None else None
                merged["requester_login"] = row["login"] if row is not None else None
            else:
                merged["requester_fio"] = None
                merged["requester_login"] = None
        conn.execute(
            "UPDATE tickets_data SET valid_to = ?"
            " WHERE row_id = ? AND valid_to IS NULL",
            (moment, int(current["row_id"])),
        )
        from db.introspect import table_columns
        available = table_columns(conn, "tickets_data")
        # created_by добавляется ниже отдельно (автор новой версии).
        cols = [
            name for name in TICKET_COLUMNS
            if name in available and name != "created_by"
        ]
        placeholders = ", ".join("?" for _ in cols)
        values = [merged.get(name) for name in cols]
        values += [author, moment]
        cursor = conn.execute(
            f"INSERT INTO tickets_data ({', '.join(cols)}, created_by,"
            " valid_from, valid_to)"
            f" VALUES ({placeholders}, ?, ?, NULL)",
            values,
        )
        merged["row_id"] = int(cursor.lastrowid)
        merged["valid_from"] = moment
        merged["valid_to"] = None
        merged["created_by"] = author
        self._recompute_ticket_stats(conn, current)
        self._recompute_ticket_stats(conn, merged)
        diff = {
            key: [current.get(key), merged.get(key)]
            for key in changes if current.get(key) != merged.get(key)
        }
        AuditRepository.write(
            conn, "tickets", str(current["ticket_number"]), "UPDATE",
            moment, author, diff or None,
        )
        return merged

    def create_ticket(
        self,
        ticket_type: str,
        title: str,
        description: str = "",
        *,
        requester=None,
        assignment_group_id: int | None = None,
        priority: str = "medium",
        assignee_login: str = "",
        parent_ticket_id: int | None = None,
        change_risk: str = "",
        rollback_plan: str = "",
        devices: list | None = None,
        author: str = "",
        status: str = "new",
    ) -> dict:
        """Создаёт тикет с номером, SLA и связанными КЕ."""
        with self.db.transaction() as conn:
            assignee = None
            if assignee_login:
                assignee = self._app_user_id(conn, assignee_login)
            created = self._insert_ticket(
                conn, ticket_type, title, description,
                requester_user_id=self._resolve_user_id(requester),
                assignment_group_id=assignment_group_id,
                priority=priority, status=status,
                assignee_app_user_id=assignee,
                parent_ticket_id=parent_ticket_id,
                change_risk=change_risk, rollback_plan=rollback_plan,
                devices=devices, author=author or self.user,
            )
        logger.info("Создан тикет %s", created["ticket_number"])
        return created

    # ------------------------------------------------------------------ #
    #  Статусы, исполнители, SLA-пауза
    # ------------------------------------------------------------------ #
    def _apply_sla_status(self, current: dict, new_status: str,
                          moment: str) -> dict:
        """Пересчитывает паузу SLA при смене статуса."""
        changes: dict = {"status": new_status}
        paused = current.get("sla_paused_at")
        if new_status == "waiting" and current.get("status") != "waiting":
            changes["sla_paused_at"] = moment
        elif new_status != "waiting" and paused:
            try:
                pause_start = _parse(str(paused))
                pause = _parse(moment) - pause_start
                due = current.get("sla_due_at")
                if due:
                    changes["sla_due_at"] = _fmt(_parse(str(due)) + pause)
            except (TypeError, ValueError):
                pass
            changes["sla_paused_at"] = None
        return changes

    def change_status(self, ticket_number: str, new_status: str,
                      user: str | None = None, message: str = "",
                      public: bool = False, _internal: bool = False) -> dict:
        """Переводит тикет в новый статус с проверкой допустимого перехода."""
        author = str(user or self.user)
        if new_status not in STATUS_LABELS:
            raise ValidationError("status", "Неизвестный статус")
        with self.db.transaction() as conn:
            current = self._current_row(conn, ticket_number)
            old_status = str(current["status"])
            if old_status == new_status:
                return current
            if not _internal:
                allowed = list(ALLOWED_TRANSITIONS.get(old_status, ()))
                if current["ticket_type"] == "change":
                    allowed = list(dict.fromkeys(
                        allowed + list(CHANGE_EXTRA.get(old_status, ()))
                    ))
                if new_status not in allowed:
                    raise ConflictError(
                        f"Переход «{STATUS_LABELS.get(old_status, old_status)}» → "
                        f"«{STATUS_LABELS.get(new_status, new_status)}» "
                        "не допускается"
                    )
                if old_status == "escalated" and new_status == "closed":
                    raise ConflictError(
                        "Обращение эскалировано в инцидент: ручное закрытие "
                        "заблокировано до решения инцидента"
                    )
            moment = now_utc()
            changes = self._apply_sla_status(current, new_status, moment)
            if new_status == "resolved" and message:
                changes["resolution_summary"] = str(message).strip()
            merged = self._replace_version(conn, current, changes, author, moment)
            text = message or (
                f"Статус: {STATUS_LABELS.get(old_status, old_status)} → "
                f"{STATUS_LABELS.get(new_status, new_status)}"
            )
            self._activity(
                conn, int(current["ticket_id"]), "status_change", author,
                text, moment, 1 if public else 0,
            )
            # Синхронизация статусов снизу вверх по цепочке.
            self._sync_parents(conn, merged, author, moment, public)
        return merged

    def _sync_parents(self, conn: sqlite3.Connection, ticket: dict,
                      author: str, moment: str, public: bool) -> None:
        """Передаёт результат дочернего тикета родителю."""
        parent_id = ticket.get("parent_ticket_id")
        if not parent_id:
            return
        parent_row = conn.execute(
            "SELECT * FROM tickets_data WHERE ticket_id = ? AND valid_to IS NULL",
            (int(parent_id),),
        ).fetchone()
        if parent_row is None:
            return
        parent = dict(parent_row)
        status = str(ticket.get("status"))
        if ticket["ticket_type"] == "change" and status in ("resolved", "closed"):
            self._activity(
                conn, int(parent["ticket_id"]), "status_change", author,
                f"Изменение {ticket['ticket_number']}: "
                f"{STATUS_LABELS.get(status, status)}",
                moment, is_public=0,
            )
            if parent["ticket_type"] == "incident" and parent["status"] == "new":
                changes = self._apply_sla_status(parent, "in_progress", moment)
                changes["status"] = "in_progress"
                parent = self._replace_version(conn, parent, changes, author, moment)
                self._activity(
                    conn, int(parent["ticket_id"]), "status_change", author,
                    f"Инцидент в работе: изменение {ticket['ticket_number']} "
                    f"{STATUS_LABELS.get(status, status)}",
                    moment, is_public=0,
                )
        if ticket["ticket_type"] == "incident" and status == "resolved":
            summary = str(ticket.get("resolution_summary") or "")
            changes = self._apply_sla_status(parent, "resolved", moment)
            changes["status"] = "resolved"
            if summary and not parent.get("resolution_summary"):
                changes["resolution_summary"] = summary
            parent = self._replace_version(conn, parent, changes, author, moment)
            self._activity(
                conn, int(parent["ticket_id"]), "status_change", author,
                f"Решён по инциденту {ticket['ticket_number']}."
                + (f" {summary}" if summary else ""),
                moment, is_public=1,
            )
            if parent["ticket_type"] == "interaction":
                self._sync_parents(conn, parent, author, moment, True)

    def _resolve_role(self, login: str, role: str | None = None) -> str:
        """Роль участника: явная или из учётной записи (запасной вариант — сервис)."""
        text = str(role or "").strip().lower()
        if text:
            return text
        account = self._app_user(None, login)
        if account is not None:
            stored = str(account.get("role") or "").strip().lower()
            if stored:
                return stored
        return self.role

    def update_ticket(self, ticket_number: str, changes: dict,
                      user: str | None = None, role: str | None = None) -> dict:
        """Изменяет поля тикета: приоритет пересчитывает SLA.

        Заявитель меняет только свою заявку в статусе «Новый» и только
        тему, описание и приоритет. Редактор и администратор меняют любую.
        """
        author = str(user or self.user)
        allowed_fields = {
            "title", "description", "priority", "assignment_group_id",
            "assignee_app_user_id", "requester_user_id", "resolution_summary",
            "change_risk", "rollback_plan", "parent_ticket_id",
        }
        requester_fields = {"title", "description", "priority"}
        actual_role = self._resolve_role(author, role)
        with self.db.transaction() as conn:
            current = self._current_row(conn, ticket_number)
            if actual_role in ("admin", "editor"):
                data = {
                    key: value
                    for key, value in (changes or {}).items()
                    if key in allowed_fields
                }
            elif actual_role == "requester":
                requested = set((changes or {}).keys())
                if requested - requester_fields:
                    raise AccessDeniedError(
                        "Заявитель может менять только тему, описание и приоритет"
                    )
                requester_id = self.requester_user_id_for(author)
                if (str(current.get("ticket_type")) != "interaction"
                        or requester_id is None
                        or int(current.get("requester_user_id") or 0)
                        != int(requester_id)):
                    raise AccessDeniedError("Можно изменять только свою заявку")
                if str(current.get("status")) != "new":
                    raise ConflictError(
                        "Заявитель может изменять заявку только в статусе «Новый»"
                    )
                data = {
                    key: value
                    for key, value in (changes or {}).items()
                    if key in requester_fields
                }
            else:
                raise AccessDeniedError("Недостаточно прав для изменения заявки")
            if data.get("priority") and data["priority"] != current["priority"]:
                if data["priority"] not in PRIORITY_LABELS:
                    raise ValidationError("priority", "Неизвестный приоритет")
                data["sla_due_at"] = self.calculate_due(
                    str(current["ticket_type"]), str(data["priority"])
                )
            moment = now_utc()
            merged = self._replace_version(conn, current, data, author, moment)
            if "assignment_group_id" in data:
                self._activity(
                    conn, int(current["ticket_id"]), "group_change", author,
                    "Изменена рабочая группа", moment, 0,
                )
        return merged

    def assign(self, ticket_number: str, group_id: int | None = None,
               assignee_login: str = "", user: str | None = None) -> dict:
        """Назначает группу и/или исполнителя (маршрутизация)."""
        author = str(user or self.user)
        with self.db.transaction() as conn:
            current = self._current_row(conn, ticket_number)
            changes: dict = {}
            if group_id is not None:
                changes["assignment_group_id"] = int(group_id)
            if assignee_login:
                ident = self._app_user_id(conn, assignee_login)
                if ident is None:
                    raise NotFoundError(
                        f"Учётная запись «{assignee_login}» не найдена"
                    )
                check_group_id = None
                if group_id is not None:
                    check_group_id = int(group_id)
                elif current.get("assignment_group_id"):
                    check_group_id = int(current["assignment_group_id"])
                if check_group_id:
                    member = conn.execute(
                        "SELECT 1 FROM assignment_group_members"
                        " WHERE group_id = ? AND app_user_id = ?",
                        (check_group_id, ident),
                    ).fetchone()
                    if member is None:
                        raise ConflictError(
                            "Исполнитель не входит в выбранную рабочую группу"
                        )
                changes["assignee_app_user_id"] = ident
            if not changes:
                return current
            moment = now_utc()
            merged = self._replace_version(conn, current, changes, author, moment)
            if "assignment_group_id" in changes:
                self._activity(
                    conn, int(current["ticket_id"]), "group_change", author,
                    "Изменена рабочая группа", moment, 0,
                )
            if "assignee_app_user_id" in changes:
                self._activity(
                    conn, int(current["ticket_id"]), "comment", author,
                    f"Назначен исполнитель: {assignee_login or changes['assignee_app_user_id']}",
                    moment, 0,
                )
        return merged

    def take(self, ticket_number: str, login: str) -> dict:
        """«Взять в работу»: текущий пользователь становится исполнителем."""
        author = str(login or self.user)
        with self.db.transaction() as conn:
            current = self._current_row(conn, ticket_number)
            ident = self._app_user_id(conn, author)
            if ident is None:
                raise NotFoundError("Учётная запись не найдена")
            moment = now_utc()
            changes = self._apply_sla_status(current, "in_progress", moment)
            changes["assignee_app_user_id"] = ident
            merged = self._replace_version(conn, current, changes, author, moment)
            self._activity(
                conn, int(current["ticket_id"]), "status_change", author,
                "Взят в работу", moment, 0,
            )
        return merged

    # ------------------------------------------------------------------ #
    #  Активности, КЕ, вложения
    # ------------------------------------------------------------------ #
    def add_activity(self, ticket_number: str, message: str,
                     user: str | None = None,
                     activity_type: str = "comment",
                     is_public: bool = False) -> int:
        text = str(message or "").strip()
        if not text:
            raise ValidationError("message", "Введите текст сообщения")
        author = str(user or self.user)
        with self.db.transaction() as conn:
            current = self._current_row(conn, ticket_number)
            ident = self._activity(
                conn, int(current["ticket_id"]), activity_type, author, text,
                now_utc(), 1 if is_public else 0,
            )
            AuditRepository.write(
                conn, "tickets", str(current["ticket_number"]), "COMMENT",
                now_utc(), author, {"activity_type": activity_type},
            )
        return ident

    def list_activities(self, ticket_number: str,
                        public_only: bool = False) -> list[dict]:
        ticket = self.get_ticket(ticket_number)
        if ticket is None:
            return []
        sql = (
            "SELECT * FROM ticket_activities WHERE ticket_id = ?"
        )
        if public_only:
            sql += " AND is_public = 1"
        sql += " ORDER BY created_at, activity_id"
        rows = self.db.query(sql, (int(ticket["ticket_id"]),))
        return [dict(row) for row in rows]

    def add_device(self, ticket_number: str, device) -> bool:
        with self.db.transaction() as conn:
            current = self._current_row(conn, ticket_number)
            ident = self._device_id(conn, device)
            if ident is None:
                raise NotFoundError("Устройство не найдено")
            exists = conn.execute(
                "SELECT 1 FROM ticket_devices_data WHERE ticket_id = ?"
                " AND device_id = ? AND valid_to IS NULL",
                (int(current["ticket_id"]), ident),
            ).fetchone()
            if exists:
                return False
            if self._has_column("ticket_devices_data", "device_title"):
                title = None
                row = self.core.query_one(
                    "SELECT name, inventory_no FROM devices WHERE device_id = ? AND valid_to IS NULL",
                    (int(ident),),
                )
                if row is not None:
                    title = row["name"] or row["inventory_no"]
                conn.execute(
                    "INSERT INTO ticket_devices_data"
                    " (ticket_id, device_id, device_title, valid_from, valid_to) VALUES (?,?,?,?,NULL)",
                    (int(current["ticket_id"]), ident, title, now_utc()),
                )
            else:
                conn.execute(
                    "INSERT INTO ticket_devices_data"
                    " (ticket_id, device_id, valid_from, valid_to) VALUES (?,?,?,NULL)",
                    (int(current["ticket_id"]), ident, now_utc()),
                )
            self._recompute_ticket_stats(conn, current)
            AuditRepository.write(
                conn, "tickets", str(current["ticket_number"]), "ATTACH",
                now_utc(), self.user, {"device_id": ident},
            )
        return True

    def remove_device(self, ticket_number: str, device) -> bool:
        with self.db.transaction() as conn:
            current = self._current_row(conn, ticket_number)
            ident = self._device_id(conn, device)
            if ident is None:
                return False
            moment = now_utc()
            cursor = conn.execute(
                "UPDATE ticket_devices_data SET valid_to = ?"
                " WHERE ticket_id = ? AND device_id = ? AND valid_to IS NULL",
                (moment, int(current["ticket_id"]), ident),
            )
            if cursor.rowcount:
                self._recompute_ticket_stats(conn, current)
                AuditRepository.write(
                    conn, "tickets", str(current["ticket_number"]), "DETACH",
                    moment, self.user, {"device_id": ident},
                )
            return bool(cursor.rowcount)

    def list_devices(self, ticket_number: str) -> list[dict]:
        ticket = self.get_ticket(ticket_number)
        if ticket is None:
            return []
        rows = self.db.query(
            "SELECT * FROM ticket_devices WHERE ticket_id = ? AND valid_to IS NULL",
            (int(ticket["ticket_id"]),),
        )
        result = []
        for row in rows:
            item = dict(row)
            if not item.get("inventory_no"):
                core_row = self.core.query_one(
                    "SELECT inventory_no FROM devices WHERE device_id = ? AND valid_to IS NULL",
                    (int(item["device_id"]),),
                )
                if core_row is not None:
                    item["inventory_no"] = core_row["inventory_no"]
            result.append(item)
        return result

    def tickets_for_device(self, inventory_no: str) -> list[dict]:
        row = self.core.query_one(
            "SELECT device_id FROM devices WHERE inventory_no = ?"
            " AND valid_to IS NULL",
            (str(inventory_no or "").strip().upper(),),
        )
        if row is None:
            return []
        rows = self.db.query(
            "SELECT t.* FROM tickets t"
            " JOIN ticket_devices td ON td.ticket_id = t.ticket_id"
            "  AND td.valid_to IS NULL"
            " WHERE t.valid_to IS NULL AND td.device_id = ?"
            " ORDER BY t.valid_from DESC",
            (int(row["device_id"]),),
        )
        return [dict(item) for item in rows]

    def copy_attachments(self, source_number: str, target_number: str,
                         user: str = "") -> int:
        """Копирует вложения одного тикета в другой (файлы и строки)."""
        rows = self.db.query(
            "SELECT * FROM attachments WHERE entity = 'tickets'"
            " AND entity_key = ? ORDER BY attachment_id",
            (str(source_number).strip().upper(),),
        )
        if not rows:
            return 0
        folder = self.db.path.parent / "attachments"
        folder.mkdir(parents=True, exist_ok=True)
        moment = now_utc()
        author = str(user or self.user)
        copied = 0
        with self.db.transaction() as conn:
            for row in rows:
                suffix = Path(str(row["stored_name"])).suffix
                stored = f"{uuid.uuid4().hex}{suffix}"
                src = folder / str(row["stored_name"])
                if src.is_file():
                    try:
                        shutil.copy2(src, folder / stored)
                    except OSError:
                        continue
                conn.execute(
                    "INSERT INTO attachments(entity, entity_key, file_name,"
                    " stored_name, caption, size, created_at, created_by,"
                    " av_status) VALUES ('tickets',?,?,?,?,?,?,?,?)",
                    (str(target_number).strip().upper(), row["file_name"],
                     stored, row["caption"], row["size"], moment, author,
                     row["av_status"] if "av_status" in row.keys() else "pending"),
                )
                copied += 1
        return copied

    # ------------------------------------------------------------------ #
    #  Списки и быстрые фильтры
    # ------------------------------------------------------------------ #
    def list_tickets(
        self,
        ticket_type: str = "",
        status: str = "",
        priority: str = "",
        group_id: int | None = None,
        mine_login: str = "",
        my_groups_unassigned_login: str = "",
        overdue: bool = False,
        device: str = "",
        requester=None,
        requester_user_id: int | None = None,
        search: str = "",
        limit: int = 500,
    ) -> list[dict]:
        sql = "SELECT * FROM tickets WHERE valid_to IS NULL"
        params: list = []
        if ticket_type:
            sql += " AND ticket_type = ?"
            params.append(ticket_type)
        if status:
            sql += " AND status = ?"
            params.append(status)
        if priority:
            sql += " AND priority = ?"
            params.append(priority)
        if group_id:
            sql += " AND assignment_group_id = ?"
            params.append(int(group_id))
        if requester is not None:
            ident = self._resolve_user_id(requester)
            sql += " AND requester_user_id = ?"
            params.append(ident if ident is not None else -1)
        if requester_user_id is not None:
            sql += " AND requester_user_id = ?"
            params.append(int(requester_user_id))
        if mine_login:
            account_id = self.db.scalar(
                "SELECT id FROM app_users WHERE login = ?",
                (str(mine_login).strip().lower(),), default=-1,
            )
            sql += " AND assignee_app_user_id = ?"
            params.append(int(account_id or -1))
        if my_groups_unassigned_login:
            groups = self.groups_for_user(my_groups_unassigned_login)
            ids = [int(item["group_id"]) for item in groups]
            if ids:
                marks = ", ".join("?" for _ in ids)
                sql += (
                    f" AND assignee_app_user_id IS NULL"
                    f" AND assignment_group_id IN ({marks})"
                )
                params.extend(ids)
            else:
                sql += " AND 1 = 0"
        if overdue:
            sql += (
                " AND sla_due_at IS NOT NULL AND sla_due_at < ?"
                " AND status NOT IN ('resolved','closed')"
            )
            params.append(now_utc())
        if device:
            sql += (
                " AND ticket_id IN (SELECT td.ticket_id FROM ticket_devices_data td"
                " JOIN devices d ON d.device_id = td.device_id"
                "  AND d.valid_to IS NULL"
                " WHERE td.valid_to IS NULL AND UPPER(d.inventory_no) = ?)"
            )
            params.append(str(device).strip().upper())
        if search:
            like = f"%{str(search).strip().casefold()}%"
            sql += (
                " AND (cf(ticket_number) LIKE ? OR cf(title) LIKE ?"
                " OR cf(description) LIKE ?)"
            )
            params.extend([like, like, like])
        sql += " ORDER BY valid_from DESC, ticket_id DESC LIMIT ?"
        params.append(int(limit))
        return [dict(row) for row in self.db.query(sql, params)]

    def is_overdue(self, ticket: dict) -> bool:
        due = ticket.get("sla_due_at")
        if not due or str(ticket.get("status")) in ("resolved", "closed"):
            return False
        try:
            return _parse(str(due)) < datetime.now(timezone.utc)
        except ValueError:
            return False

    # ------------------------------------------------------------------ #
    #  Эскалация и цепочка HD → INC → CHG
    # ------------------------------------------------------------------ #
    def escalate_to_incident(self, hd_number: str, user: str | None = None,
                             title: str = "", description: str = "",
                             priority: str = "") -> dict:
        """Эскалация обращения HD в инцидент INC со всеми связями."""
        author = str(user or self.user)
        with self.db.transaction() as conn:
            hd = self._current_row(conn, hd_number)
            if hd["ticket_type"] != "interaction":
                raise ValidationError(
                    "ticket", "Эскалировать в инцидент можно только обращение"
                )
            existing = conn.execute(
                "SELECT ticket_number FROM tickets_data"
                " WHERE parent_ticket_id = ? AND ticket_type = 'incident'"
                " AND valid_to IS NULL",
                (int(hd["ticket_id"]),),
            ).fetchone()
            if existing is not None:
                raise ConflictError(
                    f"Обращение уже эскалировано в {existing['ticket_number']}"
                )
            moment = now_utc()
            devices = [
                int(row["device_id"]) for row in conn.execute(
                    "SELECT device_id FROM ticket_devices_data"
                    " WHERE ticket_id = ? AND valid_to IS NULL",
                    (int(hd["ticket_id"]),),
                ).fetchall()
            ]
            incident = self._insert_ticket(
                conn, "incident",
                str(title or hd["title"]),
                str(description or hd.get("description") or ""),
                requester_user_id=hd.get("requester_user_id"),
                assignment_group_id=hd.get("assignment_group_id"),
                priority=str(priority or hd.get("priority") or "medium"),
                parent_ticket_id=int(hd["ticket_id"]),
                devices=devices,
                author=author, moment=moment,
            )
            changes = self._apply_sla_status(hd, "escalated", moment)
            changes["status"] = "escalated"
            self._replace_version(conn, hd, changes, author, moment)
            self._activity(
                conn, int(hd["ticket_id"]), "escalation", author,
                f"Эскалировано в инцидент {incident['ticket_number']}",
                moment, is_public=1,
            )
            self._activity(
                conn, int(incident["ticket_id"]), "escalation", author,
                f"Создан из обращения {hd['ticket_number']}",
                moment, is_public=0,
            )
        self.copy_attachments(str(hd["ticket_number"]),
                              str(incident["ticket_number"]), author)
        return incident

    def create_change(self, inc_number: str, user: str | None = None,
                      title: str = "", description: str = "",
                      rollback_plan: str = "", change_risk: str = "",
                      priority: str = "") -> dict:
        """Создаёт изменение CHG из инцидента INC."""
        author = str(user or self.user)
        with self.db.transaction() as conn:
            inc = self._current_row(conn, inc_number)
            if inc["ticket_type"] != "incident":
                raise ValidationError(
                    "ticket", "Изменение создаётся только из инцидента"
                )
            devices = [
                int(row["device_id"]) for row in conn.execute(
                    "SELECT device_id FROM ticket_devices_data"
                    " WHERE ticket_id = ? AND valid_to IS NULL",
                    (int(inc["ticket_id"]),),
                ).fetchall()
            ]
            moment = now_utc()
            change = self._insert_ticket(
                conn, "change",
                str(title or inc["title"]),
                str(description or inc.get("description") or ""),
                requester_user_id=inc.get("requester_user_id"),
                assignment_group_id=inc.get("assignment_group_id"),
                priority=str(priority or inc.get("priority") or "medium"),
                parent_ticket_id=int(inc["ticket_id"]),
                change_risk=str(change_risk or ""),
                rollback_plan=str(rollback_plan or ""),
                devices=devices, author=author, moment=moment,
            )
            self._activity(
                conn, int(inc["ticket_id"]), "escalation", author,
                f"Создано изменение {change['ticket_number']}",
                moment, is_public=0,
            )
        return change

    def chain(self, ticket_number: str) -> dict:
        """Цепочка связей тикета: предки, текущий и дочерние тикеты."""
        ticket = self.get_ticket(ticket_number)
        if ticket is None:
            raise NotFoundError("Тикет не найден")
        ancestors: list[dict] = []
        current = ticket
        seen: set[int] = set()
        while current and current.get("parent_ticket_id"):
            parent_id = int(current["parent_ticket_id"])
            if parent_id in seen:
                break
            seen.add(parent_id)
            parent = self.get_ticket_by_id(parent_id)
            if parent is None:
                break
            ancestors.insert(0, parent)
            current = parent

        def children_of(ticket_id: int) -> list[dict]:
            rows = self.db.query(
                "SELECT * FROM tickets WHERE valid_to IS NULL"
                " AND parent_ticket_id = ? ORDER BY ticket_id",
                (int(ticket_id),),
            )
            result = []
            for row in rows:
                item = dict(row)
                item["children"] = children_of(int(item["ticket_id"]))
                result.append(item)
            return result

        return {
            "ticket": ticket,
            "ancestors": ancestors,
            "path": ancestors + [ticket],
            "children": children_of(int(ticket["ticket_id"])),
        }

    # ------------------------------------------------------------------ #
    #  Портал заявителя
    # ------------------------------------------------------------------ #
    def catalog_items(self) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM service_catalog_items WHERE active = 1"
            " ORDER BY category, name"
        )
        return [dict(row) for row in rows]

    def save_catalog_item(self, code: str, name: str, category: str = "",
                          description: str = "",
                          assignment_group_id: int | None = None,
                          priority: str = "medium",
                          auto_escalate_to_incident: bool = False,
                          active: bool = True,
                          item_id: int | None = None) -> int:
        text_code = str(code or "").strip().lower()
        title = str(name or "").strip()
        if not text_code or not title:
            raise ValidationError("name", "Укажите код и название шаблона")
        if priority not in PRIORITY_LABELS:
            priority = "medium"
        with self.db.transaction() as conn:
            values = (
                text_code, title, str(category or "").strip(),
                str(description or "").strip(), assignment_group_id, priority,
                1 if auto_escalate_to_incident else 0, 1 if active else 0,
            )
            if item_id is None:
                row = conn.execute(
                    "SELECT item_id FROM service_catalog_items WHERE code = ?",
                    (text_code,),
                ).fetchone()
                item_id = int(row["item_id"]) if row else None
            if item_id is None:
                cursor = conn.execute(
                    "INSERT INTO service_catalog_items(code, name, category,"
                    " description, assignment_group_id, priority,"
                    " auto_escalate_to_incident, active)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    values,
                )
                target = int(cursor.lastrowid)
            else:
                conn.execute(
                    "UPDATE service_catalog_items SET code = ?, name = ?,"
                    " category = ?, description = ?, assignment_group_id = ?,"
                    " priority = ?, auto_escalate_to_incident = ?, active = ?"
                    " WHERE item_id = ?",
                    values + (int(item_id),),
                )
                target = int(item_id)
            AuditRepository.write(
                conn, "service_catalog_items", text_code, "UPDATE", now_utc(),
                self.user, {"name": title, "auto_escalate": bool(auto_escalate_to_incident)},
            )
        return target

    def requester_devices(self, login: str) -> list[dict]:
        """Закреплённая техника заявителя: выданная ему и его РМ."""
        user_id = self.requester_user_id_for(login)
        if user_id is None:
            return []
        user_row = self.core.query_one(
            "SELECT login FROM users WHERE user_id = ? AND valid_to IS NULL",
            (int(user_id),),
        )
        user_login = str(user_row["login"]) if user_row else ""
        result: dict[int, dict] = {}
        if user_login:
            for row in self.core.query(
                "SELECT d.device_id, d.inventory_no, d.name, d.device_type"
                " FROM user_equipment_data ue"
                " JOIN users_data ud ON ud.user_id = ue.user_id"
                "  AND ud.valid_to IS NULL"
                " JOIN attr_login al ON al.id = ud.login_attr_id"
                " JOIN devices d ON d.device_id = ue.device_id"
                "  AND d.valid_to IS NULL"
                " WHERE ue.valid_to IS NULL AND al.value_text = ?",
                (user_login,),
            ):
                item = dict(row)
                item["source"] = "Выдано вам"
                result[int(item["device_id"])] = item
        for row in self.core.query(
            "SELECT d.device_id, d.inventory_no, d.name, d.device_type"
            " FROM workplaces_data wd"
            " JOIN attr_workplace_code awc ON awc.id = wd.code_attr_id"
            " JOIN workplace_equipment_data we ON we.workplace_id = wd.workplace_id"
            "  AND we.valid_to IS NULL"
            " JOIN devices d ON d.device_id = we.device_id AND d.valid_to IS NULL"
            " WHERE wd.valid_to IS NULL AND (wd.user_id = ?"
            "   OR awc.value_text IN ("
            "       SELECT workplace_code FROM workplace_users WHERE user_id = ?"
            "   ))",
            (int(user_id), int(user_id)),
        ):
            item = dict(row)
            item["source"] = "Ваше рабочее место"
            result.setdefault(int(item["device_id"]), item)
        return list(result.values())

    def ticket_devices(self, login: str) -> list[dict]:
        """Вся техника для мультивыбора при создании тикета.

        У техники, связанной с сотрудником (выдана ему или стоит на его РМ),
        ставится linked=True: в форме она отмечена заранее.
        """
        linked = {int(item["device_id"]) for item in self.requester_devices(login)}
        rows = self.core.query(
            "SELECT DISTINCT d.device_id, d.inventory_no, d.name, d.device_type"
            " FROM devices d WHERE d.valid_to IS NULL"
            " ORDER BY d.inventory_no"
        )
        result = []
        for row in rows:
            item = dict(row)
            item["device_id"] = int(item["device_id"])
            item["inventory_no"] = str(item.get("inventory_no") or "")
            item["linked"] = int(item["device_id"]) in linked
            result.append(item)
        return result

    def create_from_catalog(
        self, item, login: str, description: str = "",
        title: str = "", devices: list | None = None,
        cartridge_id: int | None = None,
    ) -> dict:
        """Заявка с портала: всегда HD; при шаблоне — сразу INC в той же транзакции."""
        author = str(login or self.user)
        with self.db.transaction() as conn:
            if isinstance(item, int) or str(item).isdigit():
                row = conn.execute(
                    "SELECT * FROM service_catalog_items"
                    " WHERE item_id = ? AND active = 1",
                    (int(item),),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM service_catalog_items"
                    " WHERE code = ? AND active = 1",
                    (str(item or "").strip().lower(),),
                ).fetchone()
            if row is None:
                raise NotFoundError("Шаблон заявки не найден")
            template = dict(row)
            user_id = self.requester_user_id_for(author)
            if user_id is None:
                raise ConflictError(
                    "Учётная запись не привязана к пользователю CMDB"
                )
            moment = now_utc()
            hd = self._insert_ticket(
                conn, "interaction",
                str(title or template["name"]),
                str(description or ""),
                requester_user_id=user_id,
                assignment_group_id=template.get("assignment_group_id"),
                cartridge_id=cartridge_id,
                priority=str(template.get("priority") or "medium"),
                devices=devices or [],
                author=author, moment=moment,
            )
            created = {"interaction": hd, "incident": None}
            if int(template.get("auto_escalate_to_incident") or 0):
                incident = self._insert_ticket(
                    conn, "incident", str(title or template["name"]),
                    str(description or ""),
                    requester_user_id=user_id,
                    assignment_group_id=template.get("assignment_group_id"),
                    cartridge_id=cartridge_id,
                    priority="high",
                    parent_ticket_id=int(hd["ticket_id"]),
                    devices=devices or [],
                    author=author, moment=moment,
                )
                changes = self._apply_sla_status(hd, "escalated", moment)
                changes["status"] = "escalated"
                hd = self._replace_version(conn, hd, changes, author, moment)
                created["interaction"] = hd
                self._activity(
                    conn, int(hd["ticket_id"]), "escalation", author,
                    f"Автоматически создан инцидент "
                    f"{incident['ticket_number']}",
                    moment, is_public=1,
                )
                self._activity(
                    conn, int(incident["ticket_id"]), "escalation", author,
                    f"Создан из обращения {hd['ticket_number']}",
                    moment, is_public=0,
                )
                created["incident"] = incident
        if devices:
            pass
        return created

    def _portal_ticket_row(self, conn: sqlite3.Connection, ticket_number: str,
                           user_id: int) -> dict:
        text = str(ticket_number or "").strip().upper()
        row = conn.execute(
            "SELECT * FROM tickets_data WHERE ticket_number = ?"
            " AND valid_to IS NULL AND ticket_type = 'interaction'"
            " AND requester_user_id = ?",
            (text, int(user_id)),
        ).fetchone()
        if row is None:
            raise NotFoundError("Заявка не найдена")
        return dict(row)

    def portal_my_tickets(self, login: str) -> list[dict]:
        user_id = self.requester_user_id_for(login)
        if user_id is None:
            return []
        rows = self.db.query(
            "SELECT * FROM tickets WHERE valid_to IS NULL"
            " AND ticket_type = 'interaction' AND requester_user_id = ?"
            " ORDER BY valid_from DESC, ticket_id DESC",
            (int(user_id),),
        )
        return [dict(row) for row in rows]

    def portal_ticket(self, ticket_number: str, login: str) -> dict | None:
        user_id = self.requester_user_id_for(login)
        if user_id is None:
            return None
        try:
            with self.db.transaction() as conn:
                self._portal_ticket_row(conn, ticket_number, user_id)
        except NotFoundError:
            return None
        ticket = self.get_ticket(ticket_number)
        if ticket is None:
            return None
        ticket["activities"] = self.list_activities(ticket_number, public_only=True)
        ticket["devices"] = self.list_devices(ticket_number)
        return ticket

    def portal_add_comment(self, ticket_number: str, login: str,
                           message: str) -> int:
        user_id = self.requester_user_id_for(login)
        if user_id is None:
            raise NotFoundError("Заявка не найдена")
        author = str(login)
        with self.db.transaction() as conn:
            ticket = self._portal_ticket_row(conn, ticket_number, user_id)
            text = str(message or "").strip()
            if not text:
                raise ValidationError("message", "Введите текст сообщения")
            return self._activity(
                conn, int(ticket["ticket_id"]), "comment", author, text,
                now_utc(), 1,
            )

    def portal_update_ticket(self, ticket_number: str, login: str,
                             changes: dict) -> dict:
        """Заявитель правит свою заявку, пока она в статусе «Новый»."""
        user_id = self.requester_user_id_for(login)
        if user_id is None:
            raise AccessDeniedError("Можно изменять только свою заявку")
        fields = {"title", "description", "priority"}
        filtered = {
            key: value for key, value in (changes or {}).items()
            if key in fields
        }
        text = str(ticket_number or "").strip().upper()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM tickets_data WHERE ticket_number = ?"
                " AND valid_to IS NULL",
                (text,),
            ).fetchone()
            if row is None:
                raise NotFoundError("Заявка не найдена")
            ticket = dict(row)
            if (str(ticket.get("ticket_type")) != "interaction"
                    or int(ticket.get("requester_user_id") or 0)
                    != int(user_id)):
                raise AccessDeniedError("Можно изменять только свою заявку")
            if str(ticket.get("status")) != "new":
                raise ConflictError(
                    "Заявитель может изменять заявку только в статусе «Новый»"
                )
        return self.update_ticket(
            text, filtered, user=str(login), role="requester"
        )

    def portal_confirm(self, ticket_number: str, login: str) -> dict:
        """Заявитель подтверждает решение: HD → Закрыт.

        Если связанный инцидент уже решён, он закрывается вместе с обращением.
        Если инцидент ещё не решён, он остаётся открытым, а в его истории
        поддержки появляется запись о закрытии связанного обращения.
        """
        user_id = self.requester_user_id_for(login)
        if user_id is None:
            raise NotFoundError("Заявка не найдена")
        with self.db.transaction() as conn:
            ticket = self._portal_ticket_row(conn, ticket_number, user_id)
            if str(ticket["status"]) != "resolved":
                raise ConflictError("Подтвердить можно только решённую заявку")
            moment = now_utc()
            changes = self._apply_sla_status(ticket, "closed", moment)
            merged = self._replace_version(
                conn, ticket, changes, str(login), moment,
            )
            self._activity(
                conn, int(ticket["ticket_id"]), "approval", str(login),
                "Заявитель подтвердил решение", moment, 1,
            )
            child = conn.execute(
                "SELECT * FROM tickets_data WHERE parent_ticket_id = ?"
                " AND ticket_type = 'incident' AND valid_to IS NULL"
                " ORDER BY ticket_id DESC LIMIT 1",
                (int(ticket["ticket_id"]),),
            ).fetchone()
            if child is not None:
                incident = dict(child)
                if str(incident.get("status")) == "resolved":
                    inc_changes = self._apply_sla_status(
                        incident, "closed", moment
                    )
                    inc_changes["status"] = "closed"
                    self._replace_version(
                        conn, incident, inc_changes, str(login), moment,
                    )
                    self._activity(
                        conn, int(incident["ticket_id"]), "status_change",
                        str(login),
                        f"Закрыт вместе с обращением "
                        f"{ticket['ticket_number']}: заявитель подтвердил "
                        "решение",
                        moment, 0,
                    )
                elif str(incident.get("status")) != "closed":
                    self._activity(
                        conn, int(incident["ticket_id"]), "comment",
                        str(login),
                        f"Связанное обращение {ticket['ticket_number']}"
                        " закрыто заявителем. Инцидент не решён и остаётся "
                        "открытым",
                        moment, 0,
                    )
        return merged

    def return_to_work(self, ticket_number: str, user: str | None = None,
                       role: str | None = None, message: str = "") -> dict:
        """Возвращает решённую заявку в работу.

        Заявитель возвращает только свою заявку, поддержка (editor/admin) —
        любую. Из статуса «Закрыт» возврат запрещён.
        """
        author = str(user or self.user)
        actual_role = self._resolve_role(author, role)
        text = str(message or "").strip()
        with self.db.transaction() as conn:
            current = self._current_row(conn, ticket_number)
            if actual_role == "requester":
                requester_id = self.requester_user_id_for(author)
                if (str(current.get("ticket_type")) != "interaction"
                        or requester_id is None
                        or int(current.get("requester_user_id") or 0)
                        != int(requester_id)):
                    raise AccessDeniedError(
                        "Можно вернуть в работу только свою заявку"
                    )
            elif actual_role not in ("admin", "editor"):
                raise AccessDeniedError("Недостаточно прав для возврата заявки")
            if str(current.get("status")) != "resolved":
                raise ConflictError(
                    "Вернуть в работу можно только решённую заявку"
                )
            moment = now_utc()
            changes = self._apply_sla_status(current, "in_progress", moment)
            if str(current.get("ticket_type")) == "interaction":
                # Заявитель вернул заявку: срок считается заново по SLA.
                changes["sla_due_at"] = self.calculate_due(
                    "interaction", str(current["priority"]), moment
                )
            merged = self._replace_version(
                conn, current, changes, author, moment,
            )
            if not text:
                text = ("Заявитель вернул заявку в работу"
                        if actual_role == "requester"
                        else "Заявка возвращена в работу")
            self._activity(
                conn, int(current["ticket_id"]), "status_change", author,
                text, moment, 1,
            )
            # Связанный инцидент обращения возвращается в работу.
            if str(current.get("ticket_type")) == "interaction":
                child = conn.execute(
                    "SELECT * FROM tickets_data WHERE parent_ticket_id = ?"
                    " AND ticket_type = 'incident' AND valid_to IS NULL"
                    " AND status IN ('new','in_progress','waiting','resolved')"
                    " ORDER BY ticket_id DESC LIMIT 1",
                    (int(current["ticket_id"]),),
                ).fetchone()
                if child is not None:
                    child_data = dict(child)
                    inc_changes = self._apply_sla_status(
                        child_data, "in_progress", moment
                    )
                    inc_changes["status"] = "in_progress"
                    self._replace_version(
                        conn, child_data, inc_changes, author, moment,
                    )
                    lead = ("Заявитель вернул заявку"
                            if actual_role == "requester"
                            else "Обращение возвращено в работу")
                    self._activity(
                        conn, int(child_data["ticket_id"]), "status_change",
                        author,
                        f"{lead} {current['ticket_number']} в работу: {text}",
                        moment, 0,
                    )
        return merged

    def portal_return_to_work(self, ticket_number: str, login: str,
                              message: str = "") -> dict:
        """Заявитель возвращает свою решённую заявку в работу и её инцидент."""
        user_id = self.requester_user_id_for(login)
        if user_id is None:
            raise NotFoundError("Заявка не найдена")
        with self.db.transaction() as conn:
            self._portal_ticket_row(conn, ticket_number, user_id)
        return self.return_to_work(
            ticket_number, user=str(login), role="requester", message=message
        )