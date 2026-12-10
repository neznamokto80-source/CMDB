"""
Проверка согласованности данных.

SQLite не умеет внешние ключи на «текущую версию», поэтому ссылочную
целостность держат сервисный слой и эта проверка. Отчёт удобно запускать
после импорта или ручных правок в БД.
"""
from __future__ import annotations

import logging

from db.connection import Database

logger = logging.getLogger(__name__)

# Проверки размещения: ссылка на РМ и на каждый тип техники.
PLACEMENT_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "Размещение ссылается на отсутствующее РМ",
        "SELECT e.workplace_code || ' / ' || e.equipment_type || ' / ' || e.equipment_no"
        " FROM workplace_equipment e WHERE e.valid_to IS NULL AND NOT EXISTS ("
        "  SELECT 1 FROM workplaces w WHERE w.code = e.workplace_code"
        "  AND w.valid_to IS NULL)",
    ),
)

# Проверки выдачи: ссылка на пользователя и на технику.
ASSIGNMENT_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "Выдача ссылается на отсутствующего пользователя",
        "SELECT ue.user_login || ' / ' || ue.equipment_type || ' / ' || ue.equipment_no"
        " FROM user_equipment ue WHERE ue.valid_to IS NULL AND NOT EXISTS ("
        "  SELECT 1 FROM users u WHERE u.login = ue.user_login AND u.valid_to IS NULL)",
    ),
)

# Пары «тип техники — таблица» для проверок ссылок.
DEVICE_TABLES = {
    "pc": "computers",
    "laptop": "laptops",
    "printer": "printers",
    "monitor": "monitors",
    "phone": "phones",
}

# Проверка SCD2: у каждой актуальной записи ровно одна версия.
DUPLICATE_CHECKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("workplaces", ("code",)),
    ("users", ("login",)),
    ("computers", ("inventory_no",)),
    ("laptops", ("inventory_no",)),
    ("printers", ("inventory_no",)),
    ("monitors", ("inventory_no",)),
    ("phones", ("inventory_no",)),
)


class ConsistencyService:
    """Запускает проверки и возвращает отчёт."""

    def __init__(self, database: Database):
        self.db = database

    def _checks(self) -> list[tuple[str, str]]:
        """Собирает SQL-проверки под текущий перечень таблиц."""
        checks: list[tuple[str, str]] = list(PLACEMENT_CHECKS) + list(ASSIGNMENT_CHECKS)

        for equipment_type, table in DEVICE_TABLES.items():
            label = {
                "pc": "ПК", "laptop": "ноутбук", "printer": "принтер",
                "monitor": "монитор", "phone": "телефон",
            }[equipment_type]
            checks.append((
                f"Размещение ссылается на отсутствующий {label}",
                "SELECT e.workplace_code || ' / ' || e.equipment_no"
                " FROM workplace_equipment e WHERE e.valid_to IS NULL"
                f" AND e.equipment_type = '{equipment_type}' AND NOT EXISTS ("
                f"  SELECT 1 FROM {table} t WHERE t.inventory_no = e.equipment_no"
                "  AND t.valid_to IS NULL)",
            ))
            checks.append((
                f"Выдача ссылается на отсутствующий {label}",
                "SELECT ue.user_login || ' / ' || ue.equipment_no"
                " FROM user_equipment ue WHERE ue.valid_to IS NULL"
                f" AND ue.equipment_type = '{equipment_type}' AND NOT EXISTS ("
                f"  SELECT 1 FROM {table} t WHERE t.inventory_no = ue.equipment_no"
                "  AND t.valid_to IS NULL)",
            ))

        for table, keys in DUPLICATE_CHECKS:
            key_expr = " || ' / ' || ".join(keys)
            checks.append((
                f"Несколько актуальных версий: {table}",
                f"SELECT {key_expr} FROM {table} WHERE valid_to IS NULL"
                f" GROUP BY {', '.join(keys)} HAVING COUNT(*) > 1",
            ))

        return checks

    def check(self) -> list[dict]:
        """Список нарушений: [{"problem": str, "items": [str, ...]}, ...]."""
        report: list[dict] = []
        for title, sql in self._checks():
            try:
                rows = self.db.query(sql)
            except Exception as exc:  # noqa: BLE001 - отчёт не должен падать
                logger.exception("Ошибка проверки «%s»", title)
                report.append({"problem": title, "items": [f"ошибка: {exc}"]})
                continue
            items = [str(row[0]) for row in rows]
            if items:
                report.append({"problem": title, "items": items})
        logger.info("Проверка согласованности: проблем %s", len(report))
        return report

    def summary(self) -> str:
        """Короткий текст для сообщения в UI."""
        report = self.check()
        if not report:
            return "Проверка завершена: нарушений не найдено."
        lines = []
        for item in report:
            lines.append(f"• {item['problem']} — {len(item['items'])}")
            lines.extend(f"    {value}" for value in item["items"][:5])
            if len(item["items"]) > 5:
                lines.append("    …")
        return "\n".join(lines)
