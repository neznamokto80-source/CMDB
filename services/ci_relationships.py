"""
Граф связей между КЕ (конфигурационными единицами).

Связи хранятся версионно (SCD Type 2): у связи постоянный relation_id,
изменение закрывает старую версию и вставляет новую в одной транзакции.
Граф направленный и без циклов: перед вставкой проверяется достижимость
ребёнка до родителя через WITH RECURSIVE.
"""
from __future__ import annotations

import logging
import sqlite3

from db.connection import Database
from repositories.audit import AuditRepository
from utils.errors import ConflictError, NotFoundError, ValidationError
from utils.timeutil import next_after, now_utc

logger = logging.getLogger(__name__)


class CIRelationshipService:
    """Связи между оборудованием: чтение, создание, закрытие."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"

    # ------------------------------------------------------------------ #
    #  Справочник типов
    # ------------------------------------------------------------------ #
    def relation_types(self) -> list[dict]:
        """Активные типы связей: код, название и обратное название."""
        rows = self.db.query(
            "SELECT * FROM ci_relation_types WHERE deleted = 0"
            " ORDER BY relation_type_id"
        )
        return [dict(row) for row in rows]

    def _type(self, conn: sqlite3.Connection | None, value) -> dict:
        """Тип связи по коду или номеру."""
        sql = ("SELECT * FROM ci_relation_types"
               " WHERE deleted = 0 AND (code = ? OR relation_type_id = ?)")
        text = str(value or "").strip()
        number = int(text) if text.isdigit() else -1
        row = (conn or self.db.connection()).execute(
            sql, (text, number)
        ).fetchone()
        if row is None:
            raise ValidationError("relation_type", "Неизвестный тип связи")
        return dict(row)

    # ------------------------------------------------------------------ #
    #  Устройства
    # ------------------------------------------------------------------ #
    def device_id(self, value) -> int | None:
        """Номер устройства по device_id или инвентарному номеру."""
        text = str(value or "").strip()
        if not text:
            return None
        if text.isdigit():
            row = self.db.query_one(
                "SELECT device_id FROM devices_data WHERE device_id = ?"
                " AND valid_to IS NULL",
                (int(text),),
            )
            if row is not None:
                return int(row["device_id"])
        row = self.db.query_one(
            "SELECT device_id FROM devices WHERE inventory_no = ?"
            " AND valid_to IS NULL",
            (text.upper(),),
        )
        return int(row["device_id"]) if row is not None else None

    def device_label(self, device_id: int) -> str:
        """Подпись устройства для сообщений: инвентарный номер или номер."""
        row = self.db.query_one(
            "SELECT inventory_no FROM devices WHERE device_id = ?"
            " AND valid_to IS NULL",
            (int(device_id),),
        )
        if row is not None and row["inventory_no"]:
            return str(row["inventory_no"])
        return f"#{int(device_id)}"

    def _require_device(self, conn: sqlite3.Connection, value, label: str) -> int:
        ident = self.device_id(value)
        if ident is None:
            raise NotFoundError(f"Устройство «{label}» не найдено")
        row = conn.execute(
            "SELECT 1 FROM devices_data WHERE device_id = ? AND valid_to IS NULL",
            (int(ident),),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Устройство «{label}» не найдено")
        return int(ident)

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def list_for_device(self, value) -> list[dict]:
        """Актуальные связи устройства: входящие и исходящие."""
        ident = self.device_id(value)
        if ident is None:
            return []
        rows = self.db.query(
            "SELECT * FROM ci_relationships"
            " WHERE valid_to IS NULL"
            " AND (parent_device_id = ? OR child_device_id = ?)"
            " ORDER BY row_id",
            (int(ident), int(ident)),
        )
        result: list[dict] = []
        for row in rows:
            item = dict(row)
            outgoing = int(item["parent_device_id"]) == int(ident)
            item["direction"] = "outgoing" if outgoing else "incoming"
            if outgoing:
                item["linked_device_id"] = item["child_device_id"]
                item["linked_inventory_no"] = item.get("child_inventory_no") or ""
                item["linked_name"] = item.get("child_name") or ""
                item["link_label"] = item.get("relation_name") or ""
            else:
                item["linked_device_id"] = item["parent_device_id"]
                item["linked_inventory_no"] = item.get("parent_inventory_no") or ""
                item["linked_name"] = item.get("parent_name") or ""
                item["link_label"] = item.get("reverse_name") or ""
            result.append(item)
        return result

    def list_all_active(self) -> list[dict]:
        """Все активные связи графа."""
        return [
            dict(row) for row in self.db.query(
                "SELECT * FROM ci_relationships WHERE valid_to IS NULL"
                " ORDER BY row_id"
            )
        ]

    def get_by_row(self, row_id: int) -> dict | None:
        row = self.db.query_one(
            "SELECT * FROM ci_relationships WHERE row_id = ?", (int(row_id),)
        )
        return dict(row) if row else None

    # ------------------------------------------------------------------ #
    #  Проверка циклов (DAG)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _reachable(conn: sqlite3.Connection, start_id: int,
                   target_id: int) -> bool:
        """Достижим ли target из start по активным связям parent → child."""
        row = conn.execute(
            "WITH RECURSIVE reach(device_id) AS ("
            "  SELECT child_device_id FROM ci_relationships_data"
            "   WHERE parent_device_id = ? AND valid_to IS NULL"
            "  UNION"
            "  SELECT r.child_device_id FROM ci_relationships_data r"
            "   JOIN reach ON r.parent_device_id = reach.device_id"
            "   WHERE r.valid_to IS NULL"
            ")"
            " SELECT 1 FROM reach WHERE device_id = ? LIMIT 1",
            (int(start_id), int(target_id)),
        ).fetchone()
        return row is not None

    def would_cycle(self, parent: int, child: int) -> bool:
        """Создаст ли связь parent → child цикл в графе."""
        if int(parent) == int(child):
            return True
        return self._reachable(self.db.connection(), int(child), int(parent))

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def add(self, parent, child, relation_type: str = "connected_to",
            comment: str = "", user: str | None = None) -> dict:
        """Создаёт связь parent → child с проверкой цикла и дублей."""
        author = user or self.user
        with self.db.transaction() as conn:
            parent_id = self._require_device(conn, parent, str(parent))
            child_id = self._require_device(conn, child, str(child))
            if parent_id == child_id:
                raise ValidationError(
                    "child", "Нельзя связать устройство само с собой"
                )
            kind = self._type(conn, relation_type)
            if self._reachable(conn, child_id, parent_id):
                raise ConflictError(
                    "Связь создаёт цикл в графе оборудования"
                )
            duplicate = conn.execute(
                "SELECT relation_id FROM ci_relationships_data"
                " WHERE parent_device_id = ? AND child_device_id = ?"
                " AND relation_type_id = ? AND valid_to IS NULL",
                (parent_id, child_id, int(kind["relation_type_id"])),
            ).fetchone()
            if duplicate is not None:
                raise ConflictError(
                    "Такая связь между устройствами уже существует"
                )
            relation_id = int(
                conn.execute(
                    "SELECT COALESCE(MAX(relation_id), 0) + 1"
                    " FROM ci_relationships_data"
                ).fetchone()[0]
            )
            moment = now_utc()
            cursor = conn.execute(
                "INSERT INTO ci_relationships_data"
                " (relation_id, parent_device_id, child_device_id,"
                "  relation_type_id, comment, created_by, valid_from, valid_to)"
                " VALUES (?,?,?,?,?,?,?,NULL)",
                (relation_id, parent_id, child_id,
                 int(kind["relation_type_id"]), str(comment or "").strip(),
                 author, moment),
            )
            row_id = int(cursor.lastrowid)
            AuditRepository.write(
                conn, "ci_relationships", str(relation_id), "CREATE", moment,
                author, {
                    "parent": self.device_label(parent_id),
                    "child": self.device_label(child_id),
                    "relation_type": kind["code"],
                },
            )
        logger.info(
            "Создана связь %s: %s → %s", relation_id,
            self.device_label(parent_id), self.device_label(child_id),
        )
        return {
            "row_id": row_id, "relation_id": relation_id,
            "parent_device_id": parent_id, "child_device_id": child_id,
        }

    def close(self, relation_id: int, user: str | None = None) -> bool:
        """Закрывает актуальную версию связи (soft-delete)."""
        author = user or self.user
        with self.db.transaction() as conn:
            current = conn.execute(
                "SELECT * FROM ci_relationships_data"
                " WHERE relation_id = ? AND valid_to IS NULL",
                (int(relation_id),),
            ).fetchone()
            if current is None:
                raise NotFoundError("Активная связь не найдена")
            moment = next_after(str(current["valid_from"]))
            conn.execute(
                "UPDATE ci_relationships_data SET valid_to = ?"
                " WHERE row_id = ? AND valid_to IS NULL",
                (moment, int(current["row_id"])),
            )
            AuditRepository.write(
                conn, "ci_relationships", str(int(relation_id)), "DELETE",
                moment, author, {"valid_to": [None, moment]},
            )
        return True

    def close_by_row(self, row_id: int, user: str | None = None) -> bool:
        """Закрывает связь по номеру версии строки."""
        row = self.db.query_one(
            "SELECT relation_id FROM ci_relationships_data WHERE row_id = ?",
            (int(row_id),),
        )
        if row is None:
            raise NotFoundError("Связь не найдена")
        return self.close(int(row["relation_id"]), user)

    def close_for_device(self, device_id: int, user: str | None = None) -> int:
        """Закрывает все актуальные связи устройства (parent или child)."""
        author = user or self.user
        closed = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM ci_relationships_data"
                " WHERE valid_to IS NULL"
                " AND (parent_device_id = ? OR child_device_id = ?)",
                (int(device_id), int(device_id)),
            ).fetchall()
            for row in rows:
                moment = next_after(str(row["valid_from"]))
                conn.execute(
                    "UPDATE ci_relationships_data SET valid_to = ?"
                    " WHERE row_id = ? AND valid_to IS NULL",
                    (moment, int(row["row_id"])),
                )
                AuditRepository.write(
                    conn, "ci_relationships", str(int(row["relation_id"])),
                    "DELETE", moment, author,
                    {"reason": "устройство удалено или списано"},
                )
                closed += 1
        return closed

    def close_for_inventory(self, inventory_no: str,
                            user: str | None = None) -> int:
        """Закрывает связи устройства по инвентарному номеру."""
        ident = self.device_id(inventory_no)
        if ident is None:
            return 0
        return self.close_for_device(ident, user)
