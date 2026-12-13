"""
Комплект техники: аксессуары основного устройства.

Монитор, принтер или телефон закрепляются за системным блоком или ноутбуком.
Аксессуар входит только в один комплект. Связь версионная: снятие закрывает
интервал, история остаётся.
"""
from __future__ import annotations

import logging
import sqlite3

from db.connection import Database
from db.keys import device_id as key_device_id
from repositories.audit import AuditRepository
from utils import validators
from utils.errors import ConflictError, NotFoundError, ValidationError
from utils.timeutil import next_after, now_utc

logger = logging.getLogger(__name__)


class KitRepository:
    """Связь «основное устройство — аксессуар»."""

    table = "equipment_kit"
    equipment_tables = dict(validators.EQUIPMENT_TABLES)

    def __init__(self, database: Database):
        self.db = database

    # --- чтение -------------------------------------------------------
    def list_parts(self, device_type: str, device_no: str) -> list[dict]:
        """Аксессуары устройства."""
        rows = self.db.query(
            "SELECT row_id, part_type, part_no, comment, valid_from"
            " FROM equipment_kit WHERE device_type = ? AND device_no = ?"
            " AND valid_to IS NULL ORDER BY part_type, part_no",
            (device_type, (device_no or "").strip().upper()),
        )
        return [dict(row) for row in rows]

    def list_devices(self, part_type: str, part_no: str) -> list[dict]:
        """В какой комплект входит аксессуар (для обратной связи)."""
        rows = self.db.query(
            "SELECT row_id, device_type, device_no, comment, valid_from"
            " FROM equipment_kit WHERE part_type = ? AND part_no = ?"
            " AND valid_to IS NULL",
            (part_type, (part_no or "").strip().upper()),
        )
        return [dict(row) for row in rows]

    def free_parts(self, part_type: str, limit: int = 2000) -> list[dict]:
        """Устройства типа, которые ещё не входят ни в один комплект."""
        validators.validate_equipment_type(part_type)
        table = self.equipment_tables[part_type]
        rows = self.db.query(
            f"SELECT x.inventory_no, x.model FROM {table} x"
            " WHERE x.valid_to IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM equipment_kit k"
            "   WHERE k.part_type = ? AND k.part_no = x.inventory_no"
            "   AND k.valid_to IS NULL)"
            " ORDER BY x.inventory_no LIMIT ?",
            (part_type, int(limit)),
        )
        return [dict(row) for row in rows]

    def count_active(self) -> int:
        return int(
            self.db.scalar(
                "SELECT COUNT(*) FROM equipment_kit WHERE valid_to IS NULL", default=0
            )
        )

    # --- запись -------------------------------------------------------
    def attach(
        self,
        device_type: str,
        device_no: str,
        part_type: str,
        part_no: str,
        comment: str = "",
        user: str = "",
    ) -> int:
        """Добавляет аксессуар в комплект. Возвращает row_id."""
        device_type = validators.validate_equipment_type(device_type)
        part_type = validators.validate_equipment_type(part_type)
        device = (device_no or "").strip().upper()
        part = (part_no or "").strip().upper()
        if not device or not part:
            raise ValidationError("part_no", "Выберите устройство и аксессуар")
        if device_type == part_type and device == part:
            raise ValidationError("part_no", "Устройство не может входить в свой комплект")
        moment = now_utc()
        note = (comment or "").strip()[:200] or None

        with self.db.transaction() as conn:
            validators.validate_equipment_exists(conn, device_type, device)
            validators.validate_equipment_exists(conn, part_type, part)
            used = conn.execute(
                "SELECT k.device_id FROM equipment_kit k"
                " WHERE k.part_type = ? AND k.part_no = ? AND k.valid_to IS NULL",
                (part_type, part),
            ).fetchone()
            if used is not None:
                raise ConflictError(
                    f"«{part}» уже входит в комплект {used[0]}"
                )
            owner_id = key_device_id(conn, device_type, device)
            part_id = key_device_id(conn, part_type, part)
            try:
                cursor = conn.execute(
                    "INSERT INTO equipment_kit_data(device_id, part_id,"
                    " comment, valid_from, valid_to, created_by)"
                    " VALUES (?,?,?,?,NULL,?)",
                    (owner_id, part_id, note, moment, user),
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError(
                    f"«{part}» уже входит в этот комплект"
                ) from exc
            AuditRepository.write(
                conn,
                self.table,
                f"{device_type}/{device}",
                "ATTACH",
                moment,
                user,
                {"part_no": [None, part]},
            )
        logger.info("Комплект %s %s: добавлен %s %s", device_type, device, part_type, part)
        return int(cursor.lastrowid)

    def detach_by_row(self, row_id: int, user: str = "") -> bool:
        """Убирает аксессуар из комплекта, история остаётся."""
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM equipment_kit WHERE row_id = ? AND valid_to IS NULL",
                (int(row_id),),
            ).fetchone()
            if row is None:
                raise NotFoundError("Связь комплекта не найдена")
            moment = next_after(str(row["valid_from"]))
            conn.execute(
                "UPDATE equipment_kit_data SET valid_to = ?"
                " WHERE row_id = ? AND valid_to IS NULL",
                (moment, int(row_id)),
            )
            AuditRepository.write(
                conn,
                self.table,
                f"{row['device_type']}/{row['device_no']}",
                "DETACH",
                moment,
                user,
                {"part_no": [row["part_no"], None]},
            )
        return True

    def detach_all_for_device(
        self, device_type: str, device_no: str, user: str = ""
    ) -> int:
        """Снимает все аксессуары устройства и его самого из чужих комплектов."""
        number = (device_no or "").strip().upper()
        closed = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM equipment_kit WHERE valid_to IS NULL"
                " AND ((device_type = ? AND device_no = ?)"
                "   OR (part_type = ? AND part_no = ?))",
                (device_type, number, device_type, number),
            ).fetchall()
            moment = now_utc()
            for row in rows:
                stamp = next_after(str(row["valid_from"]))
                moment = max(moment, stamp)
                conn.execute(
                    "UPDATE equipment_kit_data SET valid_to = ?"
                    " WHERE row_id = ? AND valid_to IS NULL",
                    (stamp, int(row["row_id"])),
                )
                closed += 1
            if closed:
                AuditRepository.write(
                    conn,
                    self.table,
                    f"{device_type}/{number}",
                    "DETACH",
                    moment,
                    user,
                    {"links": [closed, 0]},
                )
        return closed


__all__ = ["KitRepository"]
