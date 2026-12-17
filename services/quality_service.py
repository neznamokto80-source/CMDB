"""
Проверка качества данных.

Отчёт находит места, где учёт расходится с реальностью: техника без
серийного номера или без рабочего места, повторяющиеся серийные номера,
рабочие места без ответственного, пользователи без техники. Каждая строка
отчёта ведёт к записи: раздел и ключ.
"""
from __future__ import annotations

import logging

from db.connection import Database

logger = logging.getLogger(__name__)

#: Таблицы техники: таблица → тип оборудования.
EQUIPMENT_TABLES = {
    "computers": "pc",
    "laptops": "laptop",
    "printers": "printer",
    "monitors": "monitor",
    "phones": "phone",
}

#: Где поле «Дата инвентаризации» обязательно для порядка в учёте.
DATED_TABLES = ("computers", "laptops", "printers")

LABELS = {
    "computers": "ПК",
    "laptops": "Ноутбук",
    "printers": "Принтер",
    "monitors": "Монитор",
    "phones": "Телефон",
}


class QualityService:
    """Отчёт о проблемах в данных."""

    def __init__(self, database: Database):
        self.db = database

    def report(self, limit: int = 200) -> list[dict]:
        """Список проблем: {problem, object, key, entity}."""
        issues: list[dict] = []
        issues.extend(self._missing_serial(limit))
        issues.extend(self._duplicate_serial(limit))
        issues.extend(self._not_placed(limit))
        issues.extend(self._workplaces_without_user(limit))
        issues.extend(self._users_without_equipment(limit))
        issues.extend(self._missing_inventory_date(limit))
        logger.info("Проверка качества данных: проблем %s", len(issues))
        return issues

    # --- частные проверки ---------------------------------------------
    def _missing_serial(self, limit: int) -> list[dict]:
        result = []
        for table, label in LABELS.items():
            rows = self.db.query(
                f"SELECT inventory_no FROM {table} WHERE valid_to IS NULL"
                " AND IFNULL(is_draft, 0) = 0"
                " AND (serial_no IS NULL OR TRIM(serial_no) = '')"
                " ORDER BY inventory_no LIMIT ?",
                (int(limit),),
            )
            result.extend(
                {
                    "problem": f"{label}: нет серийного номера",
                    "object": str(row["inventory_no"]),
                    "key": str(row["inventory_no"]),
                    "entity": table,
                }
                for row in rows
            )
        return result

    def _duplicate_serial(self, limit: int) -> list[dict]:
        result = []
        for table, label in LABELS.items():
            rows = self.db.query(
                "SELECT serial_no, COUNT(*) AS total,"
                " GROUP_CONCAT(inventory_no, ', ') AS numbers"
                f" FROM {table} WHERE valid_to IS NULL"
                " AND IFNULL(is_draft, 0) = 0"
                " AND serial_no IS NOT NULL AND TRIM(serial_no) <> ''"
                " GROUP BY serial_no HAVING COUNT(*) > 1"
                " ORDER BY total DESC LIMIT ?",
                (int(limit),),
            )
            result.extend(
                {
                    "problem": f"{label}: серийный номер повторяется",
                    "object": f"{row['serial_no']} — {row['numbers']}",
                    "key": str(row["numbers"]).split(",")[0].strip(),
                    "entity": table,
                }
                for row in rows
            )
        return result

    def _not_placed(self, limit: int) -> list[dict]:
        result = []
        for table, equipment_type in EQUIPMENT_TABLES.items():
            rows = self.db.query(
                f"SELECT x.inventory_no FROM {table} x WHERE x.valid_to IS NULL"
                " AND IFNULL(x.is_draft, 0) = 0"
                " AND NOT EXISTS (SELECT 1 FROM workplace_equipment e"
                "   WHERE e.equipment_type = ? AND e.equipment_no = x.inventory_no"
                "   AND e.valid_to IS NULL)"
                " ORDER BY x.inventory_no LIMIT ?",
                (equipment_type, int(limit)),
            )
            result.extend(
                {
                    "problem": f"{LABELS[table]}: нет рабочего места",
                    "object": str(row["inventory_no"]),
                    "key": str(row["inventory_no"]),
                    "entity": table,
                }
                for row in rows
            )
        return result

    def _workplaces_without_user(self, limit: int) -> list[dict]:
        rows = self.db.query(
            "SELECT code FROM workplaces WHERE valid_to IS NULL"
            " AND IFNULL(is_draft, 0) = 0"
            " AND (user_login IS NULL OR TRIM(user_login) = '')"
            " ORDER BY code LIMIT ?",
            (int(limit),),
        )
        return [
            {
                "problem": "Рабочее место без ответственного",
                "object": str(row["code"]),
                "key": str(row["code"]),
                "entity": "workplaces",
            }
            for row in rows
        ]

    def _users_without_equipment(self, limit: int) -> list[dict]:
        rows = self.db.query(
            "SELECT login FROM users u WHERE u.valid_to IS NULL"
            " AND IFNULL(u.is_draft, 0) = 0"
            " AND NOT EXISTS (SELECT 1 FROM user_equipment ue"
            "   WHERE ue.user_login = u.login AND ue.valid_to IS NULL)"
            " ORDER BY login LIMIT ?",
            (int(limit),),
        )
        return [
            {
                "problem": "Пользователь без техники",
                "object": str(row["login"]),
                "key": str(row["login"]),
                "entity": "users",
            }
            for row in rows
        ]

    def _missing_inventory_date(self, limit: int) -> list[dict]:
        result = []
        for table in DATED_TABLES:
            rows = self.db.query(
                f"SELECT inventory_no FROM {table} WHERE valid_to IS NULL"
                " AND IFNULL(is_draft, 0) = 0"
                " AND (inventory_date IS NULL OR TRIM(inventory_date) = '')"
                " ORDER BY inventory_no LIMIT ?",
                (int(limit),),
            )
            result.extend(
                {
                    "problem": f"{LABELS[table]}: нет даты инвентаризации",
                    "object": str(row["inventory_no"]),
                    "key": str(row["inventory_no"]),
                    "entity": table,
                }
                for row in rows
            )
        return result


__all__ = ["QualityService"]
