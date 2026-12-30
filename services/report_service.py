"""
Готовые срезы данных: что где стоит, что свободно, что требует внимания.

Отчёт — это список строк и описание колонок, поэтому один и тот же результат
можно показать в таблице, выгрузить в Excel и напечатать. Запросы только
читают данные: отчёты ничего не меняют.
"""
from __future__ import annotations

import logging

from db.connection import Database
from services.maintenance_service import LABELS as TYPE_LABELS
from utils.validators import EQUIPMENT_TABLES, STATUS_LABELS

logger = logging.getLogger(__name__)

#: Список отчётов: значение и название в интерфейсе.
REPORTS: tuple[tuple[str, str], ...] = (
    ("summary", "Сводка по базе"),
    ("by_cabinet", "Техника по кабинетам"),
    ("workplaces_without_equipment", "Рабочие места без техники"),
    ("without_placement", "Техника без рабочего места"),
    ("free_stock", "Свободная техника и склад"),
    ("warranty_due", "Гарантия заканчивается"),
    ("load_by_user", "Техника по пользователям"),
    ("models", "Модели техники"),
    ("service_jobs", "Журнал обслуживания"),
    ("movement", "Движение техники"),
)
REPORT_LABELS = dict(REPORTS)


def _format_stamp(value) -> str:
    """Момент UTC в читаемую строку: без «T», без секунд."""
    text = str(value or "").strip()
    if not text:
        return ""
    return text[:16].replace("T", " ")


class ReportService:
    """Строит отчёты и отдаёт их в виде таблицы."""

    def __init__(self, database: Database, maintenance=None):
        self.db = database
        self.maintenance = maintenance

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def build(self, name: str, days: int = 30) -> dict:
        """Отчёт: {title, columns, rows}."""
        builder = getattr(self, f"_report_{name}", None)
        if builder is None:
            return {"title": REPORT_LABELS.get(name, name), "columns": [], "rows": []}
        title = REPORT_LABELS.get(name, name)
        columns, rows = builder(int(days))
        return {"title": title, "columns": columns, "rows": rows}

    # ------------------------------------------------------------------ #
    #  Движение техники
    # ------------------------------------------------------------------ #
    def _report_movement(self, days: int = 0):
        """Цепочка перемещений: где стояла, у кого была, когда.

        Строки берутся из истории связей: каждая версия размещения на РМ и
        каждая выдача пользователю. Свежие строки сверху. По этой цепочке
        видно, откуда пришла техника и кто был ответственным.
        """
        columns = [
            ("equipment_no", "Номер"),
            ("action", "Событие"),
            ("place", "Где / у кого"),
            ("from", "С"),
            ("to", "По"),
            ("author", "Кто изменил"),
        ]
        sql = (
            "SELECT 'workplace' AS kind, equipment_no,"
            " workplace_code AS place, created_by AS author,"
            " valid_from, valid_to FROM workplace_equipment"
            " UNION ALL"
            " SELECT 'user', equipment_no, user_login, created_by,"
            " valid_from, valid_to FROM user_equipment"
            " ORDER BY equipment_no, valid_from DESC"
        )
        rows: list[dict] = []
        for row in self.db.query(sql):
            number = str(row["equipment_no"] or "")
            if not number:
                continue
            rows.append(
                {
                    "equipment_no": number,
                    "action": (
                        "Размещение на РМ"
                        if str(row["kind"]) == "workplace"
                        else "Выдано пользователю"
                    ),
                    "place": str(row["place"] or ""),
                    "from": _format_stamp(row["valid_from"]),
                    "to": _format_stamp(row["valid_to"]) or "сейчас",
                    "author": str(row["author"] or ""),
                }
            )
            if len(rows) >= 2000:
                break
        return columns, rows

    # ------------------------------------------------------------------ #
    #  Сводка
    # ------------------------------------------------------------------ #
    def _report_summary(self, days: int):
        columns = [("metric", "Показатель"), ("value", "Значение")]
        counts = self.db.stats()
        placed = int(
            self.db.scalar(
                "SELECT COUNT(*) FROM workplace_equipment WHERE valid_to IS NULL",
                default=0,
            )
        )
        assigned = int(
            self.db.scalar(
                "SELECT COUNT(*) FROM user_equipment WHERE valid_to IS NULL",
                default=0,
            )
        )
        total_equipment = sum(
            counts.get(key, 0)
            for key in (
                "computers",
                "laptops",
                "printers",
                "monitors",
                "phones",
            )
        )
        repair = 0
        storage = 0
        for table in EQUIPMENT_TABLES.values():
            repair += int(
                self.db.scalar(
                    f"SELECT COUNT(*) FROM {table} WHERE valid_to IS NULL"
                    " AND IFNULL(is_draft, 0) = 0"
                    " AND status = 'repair'",
                    default=0,
                )
            )
            storage += int(
                self.db.scalar(
                    f"SELECT COUNT(*) FROM {table} WHERE valid_to IS NULL"
                    " AND IFNULL(is_draft, 0) = 0"
                    " AND status = 'storage'",
                    default=0,
                )
            )
        warranty = 0
        if self.maintenance is not None:
            warranty = self.maintenance.count_warranty_due(days)
        rows = [
            {"metric": "Рабочие места", "value": counts.get("workplaces", 0)},
            {"metric": "Пользователи", "value": counts.get("users", 0)},
            {"metric": "Техника всего", "value": total_equipment},
        ]
        for equipment_type, table in EQUIPMENT_TABLES.items():
            key = {
                "computers": "computers",
                "laptops": "laptops",
                "printers": "printers",
                "monitors": "monitors",
                "phones": "phones",
            }.get(table, table)
            rows.append(
                {
                    "metric": f"  {TYPE_LABELS.get(equipment_type, table)}",
                    "value": counts.get(key, 0),
                }
            )
        rows.extend(
            [
                {"metric": "Размещено на РМ", "value": placed},
                {"metric": "Выдано пользователям", "value": assigned},
                {"metric": "Без рабочего места", "value": max(0, total_equipment - placed)},
                {"metric": "В ремонте", "value": repair},
                {"metric": "На складе", "value": storage},
                {
                    "metric": f"Гарантия до {days} дней",
                    "value": warranty,
                },
                {"metric": "Записей в журнале действий", "value": counts.get("audit", 0)},
            ]
        )
        return columns, rows

    # ------------------------------------------------------------------ #
    #  Срезы
    # ------------------------------------------------------------------ #
    def _report_by_cabinet(self, days: int):  # noqa: ARG002 - единый интерфейс
        columns = [
            ("cabinet", "Кабинет"),
            ("pc", "ПК"),
            ("laptop", "Ноутбуки"),
            ("printer", "Принтеры"),
            ("monitor", "Мониторы"),
            ("phone", "Телефоны"),
            ("total", "Всего"),
        ]
        result: dict[str, dict] = {}
        for equipment_type, table in EQUIPMENT_TABLES.items():
            rows = self.db.query(
                f"SELECT COALESCE(NULLIF(TRIM(cabinet), ''), '—') AS cabinet,"
                f" COUNT(*) AS total FROM {table} WHERE valid_to IS NULL"
                " AND IFNULL(is_draft, 0) = 0"
                " GROUP BY COALESCE(NULLIF(TRIM(cabinet), ''), '—')"
            )
            for row in rows:
                cabinet = str(row["cabinet"])
                item = result.setdefault(
                    cabinet,
                    {
                        "cabinet": cabinet,
                        "pc": 0,
                        "laptop": 0,
                        "printer": 0,
                        "monitor": 0,
                        "phone": 0,
                        "total": 0,
                    },
                )
                item[equipment_type] = int(row["total"])
                item["total"] += int(row["total"])
        return columns, sorted(result.values(), key=lambda item: item["cabinet"])

    def _report_workplaces_without_equipment(self, days: int):  # noqa: ARG002
        columns = [
            ("code", "Код РМ"),
            ("location", "Расположение"),
            ("user_fio", "Ответственный"),
            ("status", "Статус"),
        ]
        rows = self.db.query(
            "SELECT w.code, w.location, w.user_login, w.status, u.fio AS user_fio"
            " FROM workplaces w"
            " LEFT JOIN users u ON u.login = w.user_login AND u.valid_to IS NULL"
            " WHERE w.valid_to IS NULL AND IFNULL(w.is_draft, 0) = 0 AND NOT EXISTS ("
            "   SELECT 1 FROM workplace_equipment e WHERE e.workplace_code = w.code"
            "   AND e.valid_to IS NULL) ORDER BY w.code"
        )
        result = []
        for row in rows:
            item = dict(row)
            item["user_fio"] = str(item.get("user_fio") or item.get("user_login") or "")
            item["status"] = STATUS_LABELS.get(str(item.get("status") or ""), "")
            result.append(item)
        return columns, result

    def _report_without_placement(self, days: int):  # noqa: ARG002
        columns = [
            ("type_label", "Тип"),
            ("equipment_no", "Инвентарный №"),
            ("model", "Модель"),
            ("mac", "MAC-адрес"),
            ("status", "Статус"),
            ("storage_place", "Место хранения"),
            ("cabinet", "Кабинет"),
        ]
        result = []
        for equipment_type, table in EQUIPMENT_TABLES.items():
            rows = self.db.query(
                f"SELECT x.inventory_no, x.model, x.mac, x.status, x.storage_place, x.cabinet"
                f" FROM {table} x WHERE x.valid_to IS NULL"
                " AND IFNULL(x.is_draft, 0) = 0"
                " AND NOT EXISTS (SELECT 1 FROM workplace_equipment e"
                "   WHERE e.equipment_type = ? AND e.equipment_no = x.inventory_no"
                "   AND e.valid_to IS NULL) ORDER BY x.inventory_no",
                (equipment_type,),
            )
            for row in rows:
                item = dict(row)
                item["type_label"] = TYPE_LABELS.get(equipment_type, equipment_type)
                item["equipment_no"] = str(item.pop("inventory_no"))
                item["status"] = STATUS_LABELS.get(str(item.get("status") or ""), "")
                result.append(item)
        return columns, result

    def _report_free_stock(self, days: int):  # noqa: ARG002
        columns = [
            ("type_label", "Тип"),
            ("equipment_no", "Инвентарный №"),
            ("model", "Модель"),
            ("mac", "MAC-адрес"),
            ("storage_place", "Место хранения"),
            ("reserved_for", "Зарезервировано"),
            ("status", "Статус"),
        ]
        result = []
        for equipment_type, table in EQUIPMENT_TABLES.items():
            rows = self.db.query(
                f"SELECT x.inventory_no, x.model, x.mac, x.storage_place, x.reserved_for,"
                " x.status, u.fio AS reserved_fio"
                f" FROM {table} x"
                " LEFT JOIN users u ON u.login = x.reserved_for AND u.valid_to IS NULL"
                " WHERE x.valid_to IS NULL"
                " AND IFNULL(x.is_draft, 0) = 0"
                " AND NOT EXISTS (SELECT 1 FROM workplace_equipment e"
                "   WHERE e.equipment_type = ? AND e.equipment_no = x.inventory_no"
                "   AND e.valid_to IS NULL)"
                " AND NOT EXISTS (SELECT 1 FROM user_equipment ue"
                "   WHERE ue.equipment_type = ? AND ue.equipment_no = x.inventory_no"
                "   AND ue.valid_to IS NULL)"
                " ORDER BY x.inventory_no",
                (equipment_type, equipment_type),
            )
            for row in rows:
                item = dict(row)
                item["type_label"] = TYPE_LABELS.get(equipment_type, equipment_type)
                item["equipment_no"] = str(item.pop("inventory_no"))
                item["reserved_for"] = str(
                    item.get("reserved_fio") or item.get("reserved_for") or ""
                )
                item["status"] = STATUS_LABELS.get(str(item.get("status") or ""), "")
                result.append(item)
        return columns, result

    def _report_warranty_due(self, days: int):
        columns = [
            ("type_label", "Тип"),
            ("equipment_no", "Инвентарный №"),
            ("model", "Модель"),
            ("mac", "MAC-адрес"),
            ("warranty_until", "Гарантия до"),
            ("days_left", "Дней осталось"),
            ("cabinet", "Кабинет"),
        ]
        rows = (
            self.maintenance.warranty_due(days)
            if self.maintenance is not None
            else []
        )
        return columns, rows

    def _report_load_by_user(self, days: int):  # noqa: ARG002
        columns = [
            ("login", "Логин"),
            ("fio", "ФИО"),
            ("department", "Подразделение"),
            ("devices", "Единиц техники"),
            ("numbers", "Номера"),
        ]
        rows = self.db.query(
            "SELECT u.login, u.fio, u.department, COUNT(ue.row_id) AS devices,"
            " GROUP_CONCAT(ue.equipment_no, ', ') AS numbers"
            " FROM users u JOIN user_equipment ue ON ue.user_login = u.login"
            "   AND ue.valid_to IS NULL"
            " WHERE u.valid_to IS NULL AND IFNULL(u.is_draft, 0) = 0"
            " GROUP BY u.login, u.fio, u.department"
            " ORDER BY devices DESC, u.login"
        )
        return columns, [dict(row) for row in rows]

    def _report_models(self, days: int):  # noqa: ARG002
        columns = [
            ("type_label", "Тип"),
            ("model", "Модель"),
            ("total", "Количество"),
        ]
        result = []
        for equipment_type, table in EQUIPMENT_TABLES.items():
            rows = self.db.query(
                f"SELECT COALESCE(NULLIF(TRIM(model), ''), '—') AS model,"
                f" COUNT(*) AS total FROM {table} WHERE valid_to IS NULL"
                " AND IFNULL(is_draft, 0) = 0"
                " GROUP BY COALESCE(NULLIF(TRIM(model), ''), '—')"
                " ORDER BY total DESC, model"
            )
            for row in rows:
                result.append(
                    {
                        "type_label": TYPE_LABELS.get(equipment_type, equipment_type),
                        "model": str(row["model"]),
                        "total": int(row["total"]),
                    }
                )
        return columns, result

    def _report_service_jobs(self, days: int):  # noqa: ARG002
        columns = [
            ("job_date", "Дата"),
            ("type_label", "Тип"),
            ("device_no", "Инвентарный №"),
            ("kind_label", "Работы"),
            ("description", "Описание"),
            ("performed_by", "Исполнитель"),
            ("cost", "Стоимость"),
        ]
        rows = self.db.query(
            "SELECT job_date, device_type, device_no, kind, description,"
            " performed_by, cost FROM service_jobs"
            " ORDER BY job_date DESC, job_id DESC LIMIT 2000"
        )
        result = []
        for row in rows:
            item = dict(row)
            item["type_label"] = TYPE_LABELS.get(str(item["device_type"]), "")
            item["kind_label"] = str(item.pop("kind"))
            result.append(item)
        return columns, result


__all__ = ["REPORTS", "REPORT_LABELS", "ReportService"]
