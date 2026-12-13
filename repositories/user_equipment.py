"""
Репозиторий версионной связи «пользователь — оборудование» (выдача).

Связь «многие ко многим»:
  * у пользователя может быть несколько устройств одного типа
    (два ноутбука, три монитора);
  * у устройства может быть несколько пользователей — сетевой принтер,
    которым пользуется отдел;
  * повторная активная выдача той же техники тому же пользователю
    запрещена частичным UNIQUE-индексом.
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


class UserEquipmentRepository:
    """Выдача техники пользователям и её отзыв.

    Чтение идёт из представления user_equipment (там логин и номер), запись —
    в таблицу user_equipment_data, где хранятся номера пользователя и устройства.
    """

    table = "user_equipment"
    data_table = "user_equipment_data"
    equipment_tables = dict(validators.EQUIPMENT_TABLES)

    def __init__(self, database: Database):
        self.db = database

    def _user_id(self, conn: sqlite3.Connection, login: str) -> int:
        """Номер пользователя по логину."""
        row = conn.execute(
            "SELECT u.user_id FROM users_data u"
            " JOIN attr_login v ON v.id = u.login_attr_id"
            " WHERE v.value_text = ? AND u.valid_to IS NULL",
            ((login or "").strip().lower(),),
        ).fetchone()
        if row is None:
            raise ValidationError("user_login", f"Пользователь «{login}» не найден")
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
    def get_by_row(self, row_id: int) -> dict | None:
        """Связь по row_id (актуальная или историческая)."""
        row = self.db.query_one(
            "SELECT * FROM user_equipment WHERE row_id = ?", (int(row_id),)
        )
        return dict(row) if row else None

    def get_active(self, user_login: str, equipment_type: str,
                   equipment_no: str) -> dict | None:
        """Активная выдача конкретного устройства конкретному человеку."""
        row = self.db.query_one(
            "SELECT * FROM user_equipment WHERE user_login = ?"
            " AND equipment_type = ? AND equipment_no = ? AND valid_to IS NULL",
            (user_login.strip().lower(), equipment_type, equipment_no.strip().upper()),
        )
        return dict(row) if row else None

    def list_active(
        self,
        search: str = "",
        equipment_type: str = "",
        user_login: str = "",
        limit: int | None = None,
    ) -> list[dict]:
        """Активные выдачи с ФИО и подразделением пользователя."""
        sql = (
            "SELECT ue.row_id, ue.user_login, ue.equipment_type, ue.equipment_no,"
            " ue.relation, ue.comment, ue.valid_from, u.fio, u.department"
            " FROM user_equipment ue"
            " LEFT JOIN users u ON u.login = ue.user_login AND u.valid_to IS NULL"
            " WHERE ue.valid_to IS NULL"
        )
        params: list = []
        text = (search or "").strip()
        if text:
            like = f"%{text}%"
            sql += (
                " AND (ue.user_login LIKE ? OR ue.equipment_no LIKE ?"
                " OR ue.comment LIKE ? OR u.fio LIKE ? OR u.department LIKE ?)"
            )
            params.extend([like] * 5)
        if equipment_type:
            sql += " AND ue.equipment_type = ?"
            params.append(equipment_type)
        if user_login:
            sql += " AND ue.user_login = ?"
            params.append(user_login.strip().lower())
        sql += " ORDER BY ue.user_login, ue.equipment_type, ue.equipment_no"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        return [dict(row) for row in self.db.query(sql, params)]

    def list_history(
        self, user_login: str = "", equipment_type: str = "", equipment_no: str = ""
    ) -> list[dict]:
        """История выдач (новые сверху)."""
        sql = "SELECT * FROM user_equipment WHERE 1=1"
        params: list = []
        if user_login:
            sql += " AND user_login = ?"
            params.append(user_login.strip().lower())
        if equipment_type:
            sql += " AND equipment_type = ?"
            params.append(equipment_type)
        if equipment_no:
            sql += " AND equipment_no = ?"
            params.append(equipment_no.strip().upper())
        sql += " ORDER BY valid_from DESC, row_id DESC"
        return [dict(row) for row in self.db.query(sql, params)]

    def devices_of_user(self, user_login: str) -> list[dict]:
        """Вся техника пользователя (активные выдачи)."""
        return self.list_active(user_login=user_login)

    def users_of_device(self, equipment_type: str, equipment_no: str) -> list[dict]:
        """Все пользователи устройства (сетевой принтер и т.п.)."""
        rows = self.db.query(
            "SELECT ue.row_id, ue.user_login, ue.relation, ue.valid_from, u.fio"
            " FROM user_equipment ue"
            " LEFT JOIN users u ON u.login = ue.user_login AND u.valid_to IS NULL"
            " WHERE ue.equipment_type = ? AND ue.equipment_no = ? AND ue.valid_to IS NULL"
            " ORDER BY ue.user_login",
            (equipment_type, (equipment_no or "").strip().upper()),
        )
        return [dict(row) for row in rows]

    def users_of_workplace(self, workplace_code: str) -> list[dict]:
        """Выдачи, относящиеся к рабочему месту.

        В список входят две группы: техника, размещённая на этом РМ (кто бы
        её ни получил), и вся техника ответственного за РМ. Иначе выдача,
        сделанная из карточки РМ, не была бы видна: устройство может ещё не
        стоять на этом рабочем месте.
        """
        code = (workplace_code or "").strip().upper()
        rows = self.db.query(
            "SELECT ue.row_id, ue.user_login, ue.equipment_type, ue.equipment_no,"
            " ue.relation, u.fio"
            " FROM user_equipment ue"
            " LEFT JOIN users u ON u.login = ue.user_login AND u.valid_to IS NULL"
            " WHERE ue.valid_to IS NULL"
            "   AND (ue.user_login = (SELECT user_login FROM workplaces"
            "                           WHERE code = ? AND valid_to IS NULL)"
            "     OR EXISTS (SELECT 1 FROM workplace_equipment e"
            "                 WHERE e.equipment_type = ue.equipment_type"
            "                   AND e.equipment_no = ue.equipment_no"
            "                   AND e.workplace_code = ? AND e.valid_to IS NULL))"
            " ORDER BY ue.user_login, ue.equipment_no",
            (code, code),
        )
        return [dict(row) for row in rows]

    def equipment_choices(self, equipment_type: str, limit: int = 2000) -> list[dict]:
        """Актуальные устройства типа (любое можно выдать, в т.ч. повторно)."""
        validators.validate_equipment_type(equipment_type)
        table = self.equipment_tables[equipment_type]
        rows = self.db.query(
            f"SELECT inventory_no, model FROM {table} WHERE valid_to IS NULL"
            " ORDER BY inventory_no LIMIT ?",
            (int(limit),),
        )
        return [dict(row) for row in rows]

    def count_active(self) -> int:
        """Число активных выдач."""
        return int(
            self.db.scalar(
                "SELECT COUNT(*) FROM user_equipment WHERE valid_to IS NULL", default=0
            )
        )

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def attach(
        self,
        user_login: str,
        equipment_type: str,
        equipment_no: str,
        relation: str = "owner",
        comment: str = "",
        user: str = "",
    ) -> int:
        """Выдаёт устройство пользователю. Возвращает row_id связи."""
        login = (user_login or "").strip().lower()
        equipment_type = validators.validate_equipment_type(equipment_type)
        number = (equipment_no or "").strip().upper()
        link_kind = validators.validate_relation(relation)
        note = (comment or "").strip()[:200] or None
        moment = now_utc()

        with self.db.transaction() as conn:
            validators.validate_user_exists(conn, login)
            validators.validate_equipment_exists(conn, equipment_type, number)
            validators.validate_assignment_pair(conn, login, equipment_type, number)
            user_id = self._user_id(conn, login)
            device_id = self._device_id(conn, equipment_type, number)

            cursor = conn.execute(
                "INSERT INTO user_equipment_data(user_id, device_id,"
                " relation, valid_from, valid_to, comment, created_by)"
                " VALUES (?,?,?,?,NULL,?,?)",
                (user_id, device_id, link_kind, moment, note, user),
            )
            row_id = int(cursor.lastrowid)
            AuditRepository.write(
                conn,
                self.table,
                f"{login}/{equipment_type}/{number}",
                "ATTACH",
                moment,
                user,
                {"equipment_no": [None, number], "relation": [None, link_kind]},
            )
        logger.info("Выдано %s %s пользователю %s", equipment_type, number, login)
        return row_id

    def detach_by_row(self, row_id: int, user: str = "") -> bool:
        """Отзывает выдачу по row_id."""
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM user_equipment WHERE row_id = ? AND valid_to IS NULL",
                (int(row_id),),
            ).fetchone()
            if row is None:
                return False
            return self._close_link(conn, row, user)

    def detach_all_for_user(self, user_login: str, user: str = "") -> int:
        """Закрывает все выдачи пользователя (перед удалением из справочника)."""
        login = (user_login or "").strip().lower()
        closed = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM user_equipment WHERE user_login = ? AND valid_to IS NULL",
                (login,),
            ).fetchall()
            for row in rows:
                if self._close_link(conn, row, user):
                    closed += 1
        return closed

    def detach_all_for_equipment(
        self, equipment_type: str, equipment_no: str, user: str = ""
    ) -> int:
        """Закрывает выдачи устройства (перед удалением техники)."""
        number = (equipment_no or "").strip().upper()
        closed = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM user_equipment WHERE equipment_type = ?"
                " AND equipment_no = ? AND valid_to IS NULL",
                (equipment_type, number),
            ).fetchall()
            for row in rows:
                if self._close_link(conn, row, user):
                    closed += 1
        return closed

    # ------------------------------------------------------------------ #
    #  Служебные операции
    # ------------------------------------------------------------------ #
    def _close_link(
        self, conn: sqlite3.Connection, row: sqlite3.Row, user: str
    ) -> bool:
        """Закрывает интервал выдачи и пишет запись в журнал."""
        moment = next_after(str(row["valid_from"]))
        conn.execute(
            "UPDATE user_equipment_data SET valid_to = ?"
            " WHERE row_id = ? AND valid_to IS NULL",
            (moment, int(row["row_id"])),
        )
        AuditRepository.write(
            conn,
            self.table,
            f"{row['user_login']}/{row['equipment_type']}/{row['equipment_no']}",
            "DETACH",
            moment,
            user,
            {"equipment_no": [row["equipment_no"], None]},
        )
        return True

    def history_for_row(self, row_id: int) -> list[dict]:
        """История выдач конкретного пользователя для выбранной связи."""
        link = self.get_by_row(row_id)
        if link is None:
            raise NotFoundError("Связь не найдена")
        return self.list_history(
            user_login=str(link["user_login"]),
            equipment_type=str(link["equipment_type"]),
            equipment_no=str(link["equipment_no"]),
        )
