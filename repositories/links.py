"""
Репозиторий версионной связи «рабочее место — оборудование» (размещение).

Правила:
  * на одном РМ может быть несколько устройств одного типа (два монитора,
    принтер и МФУ);
  * одна и та же пара «РМ — устройство» не дублируется;
  * устройство размещено на одном рабочем месте. Сетевой принтер,
    которым пользуются несколько сотрудников, — это связи в user_equipment,
    а не несколько размещений.
"""
from __future__ import annotations

import logging
import sqlite3

from db.connection import Database
from repositories.audit import AuditRepository
from utils import validators
from utils.errors import NotFoundError, ValidationError
from utils.timeutil import next_after, now_utc

logger = logging.getLogger(__name__)


class LinkRepository:
    """Размещение техники на рабочих местах.

    Чтение идёт из представления workplace_equipment: там текстовые номера.
    Запись — в таблицу workplace_equipment_data, где хранятся номера РМ
    и устройства.
    """

    table = "workplace_equipment"
    data_table = "workplace_equipment_data"
    equipment_tables = dict(validators.EQUIPMENT_TABLES)

    def __init__(self, database: Database):
        self.db = database

    def _workplace_id(self, conn: sqlite3.Connection, code: str) -> int:
        """Номер РМ по коду."""
        row = conn.execute(
            "SELECT w.workplace_id FROM workplaces_data w"
            " JOIN attr_workplace_code v ON v.id = w.code_attr_id"
            " WHERE v.value_text = ? AND w.valid_to IS NULL",
            ((code or "").strip().upper(),),
        ).fetchone()
        if row is None:
            raise ValidationError(
                "workplace_code", f"Рабочее место «{code}» не найдено"
            )
        return int(row[0])

    def _device_id(
        self, conn: sqlite3.Connection, equipment_type: str, number: str
    ) -> int:
        """Номер устройства по типу и инвентарному номеру."""
        row = conn.execute(
            "SELECT d.device_id FROM devices_data d"
            " JOIN attr_inv_no v ON v.id = d.inventory_no_attr_id"
            " WHERE v.value_text = ? AND d.device_type = ?"
            " AND d.valid_to IS NULL",
            ((number or "").strip().upper(), equipment_type),
        ).fetchone()
        if row is None:
            raise ValidationError(
                "equipment_no", f"Устройство «{number}» не найдено"
            )
        return int(row[0])

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def get_active(self, workplace_code: str, equipment_type: str,
                   equipment_no: str = "") -> dict | None:
        """Активное размещение на РМ (конкретного устройства или любого)."""
        sql = (
            "SELECT * FROM workplace_equipment WHERE workplace_code = ?"
            " AND equipment_type = ? AND valid_to IS NULL"
        )
        params: list = [(workplace_code or "").strip().upper(), equipment_type]
        if equipment_no:
            sql += " AND equipment_no = ?"
            params.append((equipment_no or "").strip().upper())
        sql += " ORDER BY equipment_no LIMIT 1"
        row = self.db.query_one(sql, params)
        return dict(row) if row else None

    def get_by_row(self, row_id: int) -> dict | None:
        """Связь по row_id (актуальная или историческая)."""
        row = self.db.query_one(
            "SELECT * FROM workplace_equipment WHERE row_id = ?", (int(row_id),)
        )
        return dict(row) if row else None

    def owner_of(self, equipment_type: str, equipment_no: str) -> dict | None:
        """На каком РМ размещено устройство сейчас (или None)."""
        row = self.db.query_one(
            "SELECT * FROM workplace_equipment"
            " WHERE equipment_type = ? AND equipment_no = ? AND valid_to IS NULL",
            (equipment_type, (equipment_no or "").strip().upper()),
        )
        return dict(row) if row else None

    def list_active(
        self,
        search: str = "",
        equipment_type: str = "",
        limit: int | None = None,
        workplace_code: str = "",
    ) -> list[dict]:
        """Активные размещения вместе с расположением и сотрудником РМ."""
        sql = (
            "SELECT e.row_id, e.workplace_code, e.equipment_type, e.equipment_no,"
            " e.comment, e.valid_from, w.location, u.fio AS user_fio"
            " FROM workplace_equipment e"
            " LEFT JOIN workplaces w ON w.code = e.workplace_code AND w.valid_to IS NULL"
            " LEFT JOIN users u ON u.login = w.user_login AND u.valid_to IS NULL"
            " WHERE e.valid_to IS NULL"
        )
        params: list = []
        text = (search or "").strip()
        if text:
            like = f"%{text}%"
            sql += (
                " AND (e.workplace_code LIKE ? OR e.equipment_no LIKE ?"
                " OR e.comment LIKE ? OR u.fio LIKE ? OR w.location LIKE ?)"
            )
            params.extend([like] * 5)
        if equipment_type:
            sql += " AND e.equipment_type = ?"
            params.append(equipment_type)
        if workplace_code:
            sql += " AND e.workplace_code = ?"
            params.append(workplace_code.strip().upper())
        sql += " ORDER BY e.workplace_code, e.equipment_type, e.equipment_no"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        return [dict(row) for row in self.db.query(sql, params)]

    def list_history(
        self, workplace_code: str = "", equipment_type: str = "", equipment_no: str = ""
    ) -> list[dict]:
        """История размещений с фильтрами (новые сверху)."""
        sql = "SELECT * FROM workplace_equipment WHERE 1=1"
        params: list = []
        if workplace_code:
            sql += " AND workplace_code = ?"
            params.append(workplace_code.strip().upper())
        if equipment_type:
            sql += " AND equipment_type = ?"
            params.append(equipment_type)
        if equipment_no:
            sql += " AND equipment_no = ?"
            params.append(equipment_no.strip().upper())
        sql += " ORDER BY valid_from DESC, row_id DESC"
        return [dict(row) for row in self.db.query(sql, params)]

    def free_equipment(self, equipment_type: str, limit: int = 2000) -> list[dict]:
        """Устройства типа, не размещённые ни на одном РМ."""
        validators.validate_equipment_type(equipment_type)
        table = self.equipment_tables[equipment_type]
        sql = (
            f"SELECT x.inventory_no, x.model FROM {table} x"
            " WHERE x.valid_to IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM workplace_equipment e"
            "   WHERE e.equipment_type = ? AND e.equipment_no = x.inventory_no"
            "   AND e.valid_to IS NULL)"
            " ORDER BY x.inventory_no LIMIT ?"
        )
        return [
            dict(row) for row in self.db.query(sql, (equipment_type, int(limit)))
        ]

    def count_active(self) -> int:
        """Число активных размещений."""
        return int(
            self.db.scalar(
                "SELECT COUNT(*) FROM workplace_equipment WHERE valid_to IS NULL",
                default=0,
            )
        )

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def attach(
        self,
        workplace_code: str,
        equipment_type: str,
        equipment_no: str,
        comment: str = "",
        user: str = "",
    ) -> int:
        """Размещает устройство на РМ. Возвращает row_id связи."""
        code = (workplace_code or "").strip().upper()
        equipment_type = validators.validate_equipment_type(equipment_type)
        number = (equipment_no or "").strip().upper()
        note = (comment or "").strip()[:200] or None
        moment = now_utc()

        with self.db.transaction() as conn:
            validators.validate_workplace_exists(conn, code)
            validators.validate_equipment_exists(conn, equipment_type, number)
            validators.validate_placement_pair(conn, code, equipment_type, number)
            validators.validate_equipment_free(conn, equipment_type, number)
            workplace_id = self._workplace_id(conn, code)
            device_id = self._device_id(conn, equipment_type, number)

            cursor = conn.execute(
                "INSERT INTO workplace_equipment_data(workplace_id, device_id,"
                " valid_from, valid_to, comment, created_by)"
                " VALUES (?,?,?,NULL,?,?)",
                (workplace_id, device_id, moment, note, user),
            )
            row_id = int(cursor.lastrowid)
            AuditRepository.write(
                conn,
                self.table,
                f"{code}/{equipment_type}",
                "ATTACH",
                moment,
                user,
                {"equipment_no": [None, number]},
            )
        logger.info("Размещено %s %s на %s", equipment_type, number, code)
        return row_id

    def detach_by_row(self, row_id: int, user: str = "") -> bool:
        """Снимает размещение по row_id активной связи."""
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM workplace_equipment WHERE row_id = ? AND valid_to IS NULL",
                (int(row_id),),
            ).fetchone()
            if row is None:
                return False
            return self._close_link(conn, row, user, "DETACH")

    def detach(self, workplace_code: str, equipment_type: str,
               equipment_no: str = "", user: str = "") -> bool:
        """Снимает размещение устройства с РМ (или все устройства типа)."""
        code = (workplace_code or "").strip().upper()
        equipment_type = validators.validate_equipment_type(equipment_type)
        number = (equipment_no or "").strip().upper()
        with self.db.transaction() as conn:
            sql = (
                "SELECT * FROM workplace_equipment WHERE workplace_code = ?"
                " AND equipment_type = ? AND valid_to IS NULL"
            )
            params: list = [code, equipment_type]
            if number:
                sql += " AND equipment_no = ?"
                params.append(number)
            rows = conn.execute(sql, params).fetchall()
            closed = False
            for row in rows:
                closed = self._close_link(conn, row, user, "DETACH") or closed
            return closed

    def detach_all_for_equipment(
        self, equipment_type: str, equipment_no: str, user: str = ""
    ) -> int:
        """Закрывает размещения устройства (перед удалением техники)."""
        table = self.equipment_tables.get(equipment_type)
        if table is None:
            raise ValidationError("equipment_type", "Неизвестный тип оборудования")
        number = (equipment_no or "").strip().upper()
        closed = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM workplace_equipment WHERE equipment_type = ?"
                " AND equipment_no = ? AND valid_to IS NULL",
                (equipment_type, number),
            ).fetchall()
            for row in rows:
                if self._close_link(conn, row, user, "DETACH"):
                    closed += 1
        return closed

    def detach_all_for_workplace(self, workplace_code: str, user: str = "") -> int:
        """Закрывает все размещения РМ (перед удалением РМ)."""
        code = (workplace_code or "").strip().upper()
        closed = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM workplace_equipment WHERE workplace_code = ?"
                " AND valid_to IS NULL",
                (code,),
            ).fetchall()
            for row in rows:
                if self._close_link(conn, row, user, "DETACH"):
                    closed += 1
        return closed

    # ------------------------------------------------------------------ #
    #  Служебные операции
    # ------------------------------------------------------------------ #
    def _close_link(
        self, conn: sqlite3.Connection, row: sqlite3.Row, user: str, action: str
    ) -> bool:
        """Закрывает интервал связи и пишет запись в журнал."""
        moment = next_after(str(row["valid_from"]))
        conn.execute(
            "UPDATE workplace_equipment_data SET valid_to = ?"
            " WHERE row_id = ? AND valid_to IS NULL",
            (moment, int(row["row_id"])),
        )
        AuditRepository.write(
            conn,
            self.table,
            f"{row['workplace_code']}/{row['equipment_type']}",
            action,
            moment,
            user,
            {"equipment_no": [row["equipment_no"], None]},
        )
        return True

    def history_for_row(self, row_id: int) -> list[dict]:
        """История пары «РМ + тип» по row_id связи."""
        link = self.get_by_row(row_id)
        if link is None:
            raise NotFoundError("Связь не найдена")
        return self.list_history(
            workplace_code=str(link["workplace_code"]),
            equipment_type=str(link["equipment_type"]),
        )
