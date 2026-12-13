"""
Напоминания о сроках: гарантия, обслуживание, инвентаризация.

Отчёты уже считают эти сроки, но открыть отчёт и вспомнить о нём — две
разные вещи. Список напоминаний показывается при запуске: гарантия кончается
через месяц, ТО просрочено, инвентаризации нет больше года.

Сервис только читает данные. Каждая строка ведёт к записи: раздел и ключ,
поэтому напоминание сразу открывает карточку.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from db.connection import Database

logger = logging.getLogger(__name__)

#: Виды техники и их представления.
DEVICE_VIEWS: tuple[tuple[str, str, str], ...] = (
    ("computers", "pc", "ПК"),
    ("laptops", "laptop", "Ноутбук"),
    ("printers", "printer", "Принтер"),
    ("monitors", "monitor", "Монитор"),
    ("phones", "phone", "Телефон"),
)

#: Где обслуживание и инвентаризация обязательны.
SERVICE_VIEWS: tuple[tuple[str, str], ...] = (
    ("computers", "ПК"),
    ("laptops", "Ноутбук"),
    ("printers", "Принтер"),
)

#: Сроки по умолчанию, дней.
WARRANTY_DAYS = 30
MAINTENANCE_DAYS = 365
INVENTORY_DAYS = 365

#: Сколько строк собирать по одному правилу на каждый вид техники.
LIMIT_PER_RULE = 200


class ReminderService:
    """Список напоминаний о сроках гарантии, ТО и инвентаризации."""

    def __init__(
        self,
        database: Database,
        maintenance=None,
        warranty_days: int = WARRANTY_DAYS,
        maintenance_days: int = MAINTENANCE_DAYS,
        inventory_days: int = INVENTORY_DAYS,
    ):
        self.db = database
        self.maintenance = maintenance
        self.warranty_days = int(warranty_days)
        self.maintenance_days = int(maintenance_days)
        self.inventory_days = int(inventory_days)

    # ------------------------------------------------------------------ #
    #  Сбор
    # ------------------------------------------------------------------ #
    def collect(self) -> list[dict]:
        """Все напоминания: {kind, kind_label, object, detail, deadline,
        entity, key}."""
        items: list[dict] = []
        items.extend(self._warranty())
        items.extend(self._maintenance())
        items.extend(self._inventory())
        items.sort(key=lambda item: (item["kind"], str(item["deadline"] or "")))
        if items:
            logger.info("Напоминаний: %s", len(items))
        return items

    def counts(self) -> dict[str, int]:
        """Число напоминаний по видам."""
        result = {"warranty": 0, "maintenance": 0, "inventory": 0}
        for item in self.collect():
            result[str(item["kind"])] = result.get(str(item["kind"]), 0) + 1
        return result

    # ------------------------------------------------------------------ #
    #  Правила
    # ------------------------------------------------------------------ #
    def _warranty(self) -> list[dict]:
        """Гарантия кончается или уже кончилась."""
        if self.maintenance is None:
            return []
        items: list[dict] = []
        for row in self.maintenance.warranty_due(self.warranty_days,
                                                 limit=LIMIT_PER_RULE * 5):
            days_left = row.get("days_left")
            if days_left is not None and int(days_left) > self.warranty_days:
                continue
            if days_left is None:
                detail = "срок гарантии указан неточно"
            elif int(days_left) < 0:
                detail = f"гарантия истекла {-int(days_left)} дн. назад"
            else:
                detail = f"осталось {int(days_left)} дн."
            items.append(
                {
                    "kind": "warranty",
                    "kind_label": "Гарантия",
                    "object": f"{row['type_label']} {row['equipment_no']}",
                    "detail": detail,
                    "deadline": str(row.get("warranty_until") or ""),
                    "entity": {
                        "pc": "computers",
                        "laptop": "laptops",
                        "printer": "printers",
                        "monitor": "monitors",
                        "phone": "phones",
                    }.get(str(row.get("equipment_type")), "computers"),
                    "key": str(row["equipment_no"]),
                }
            )
        return items

    def _maintenance(self) -> list[dict]:
        """ТО просрочено: прошло больше года с последней работы."""
        today = date.today()
        horizon = (today - timedelta(days=self.maintenance_days)).isoformat()
        items: list[dict] = []
        for table, label in SERVICE_VIEWS:
            rows = self.db.query(
                f"SELECT x.inventory_no, x.inventory_date, x.status,"
                " (SELECT MAX(j.job_date) FROM service_jobs j"
                "   WHERE j.device_id = x.device_id) AS last_job"
                f" FROM {table} x WHERE x.valid_to IS NULL"
                " AND (x.status IS NULL OR x.status <> 'deleted')"
                " ORDER BY x.inventory_no LIMIT ?",
                (LIMIT_PER_RULE * 5,),
            )
            for row in rows:
                last = str(row["last_job"] or "").strip()[:10]
                if last:
                    if last > horizon:
                        continue
                    detail = f"последнее ТО: {last}"
                    deadline = last
                else:
                    # Ни одной работы не было: напоминаем только о технике,
                    # которая уже в учёте больше года.
                    started = str(row["inventory_date"] or "").strip()[:10]
                    if not started or started > horizon:
                        continue
                    detail = "ТО ни разу не проводилось"
                    deadline = started
                items.append(
                    {
                        "kind": "maintenance",
                        "kind_label": "ТО",
                        "object": f"{label} {row['inventory_no']}",
                        "detail": detail,
                        "deadline": deadline,
                        "entity": table,
                        "key": str(row["inventory_no"]),
                    }
                )
        return items

    def _inventory(self) -> list[dict]:
        """Инвентаризации нет больше года."""
        today = date.today()
        horizon = (today - timedelta(days=self.inventory_days)).isoformat()
        items: list[dict] = []
        for table, _code, label in DEVICE_VIEWS:
            rows = self.db.query(
                f"SELECT inventory_no, inventory_date FROM {table}"
                " WHERE valid_to IS NULL"
                " AND (status IS NULL OR status <> 'deleted')"
                " AND (inventory_date IS NULL OR TRIM(inventory_date) = ''"
                "      OR inventory_date < ?)"
                " ORDER BY inventory_no LIMIT ?",
                (horizon, LIMIT_PER_RULE),
            )
            for row in rows:
                last = str(row["inventory_date"] or "").strip()[:10]
                items.append(
                    {
                        "kind": "inventory",
                        "kind_label": "Инвентаризация",
                        "object": f"{label} {row['inventory_no']}",
                        "detail": (
                            f"последняя: {last}" if last else "дата не указана"
                        ),
                        "deadline": last,
                        "entity": table,
                        "key": str(row["inventory_no"]),
                    }
                )
        return items


__all__ = ["ReminderService", "WARRANTY_DAYS", "MAINTENANCE_DAYS", "INVENTORY_DAYS"]
