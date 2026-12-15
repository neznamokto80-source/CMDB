"""
Журнал обслуживания техники и сроки гарантии.

Запись журнала отвечает на вопрос «что делали с этим устройством»: ремонт,
замена расходников, диагностика. Записи не переписываются, поэтому историю
обслуживания нельзя потерять правкой карточки.

Гарантия хранится в реквизитах техники (поле «Гарантия до»), а этот сервис
показывает, у кого она заканчивается: за месяц видно, что скоро будет
ремонт за свой счёт.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from db.connection import Database
from db.keys import device_id as key_device_id
from utils import validators
from utils.errors import ValidationError
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

#: Виды работ: значение и подпись.
KINDS: tuple[tuple[str, str], ...] = (
    ("repair", "Ремонт"),
    ("maintenance", "Обслуживание"),
    ("consumables", "Расходники"),
    ("cartridge", "Замена картриджа"),
    ("diagnostics", "Диагностика"),
    ("other", "Другое"),
)
KIND_LABELS = dict(KINDS)

#: Таблицы техники: тип оборудования → таблица.
EQUIPMENT_TABLES = {
    "pc": "computers",
    "laptop": "laptops",
    "printer": "printers",
    "monitor": "monitors",
    "phone": "phones",
}

LABELS = {
    "pc": "ПК",
    "laptop": "Ноутбук",
    "printer": "Принтер",
    "monitor": "Монитор",
    "phone": "Телефон",
}


class MaintenanceService:
    """Записи обслуживания и напоминания о гарантии."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"

    # ------------------------------------------------------------------ #
    #  Журнал работ
    # ------------------------------------------------------------------ #
    # ------------------------------------------------------------------ #
    #  Картриджи принтеров
    # ------------------------------------------------------------------ #
    def cartridge_models(self, equipment_type: str = "",
                         equipment_no: str = "") -> list[str]:
        """Модели картриджей.

        Для принтера возвращаются только совместимые с ним модели из
        таблицы связей printer_cartridges.
        """
        if equipment_type == "printer" and str(equipment_no or "").strip():
            try:
                rows = self.db.query(
                    "SELECT c.model FROM printer_cartridges pc"
                    " JOIN devices_data d"
                    "   ON d.device_id = pc.device_id AND d.valid_to IS NULL"
                    " JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id"
                    " JOIN cartridges c ON c.cartridge_id = pc.cartridge_id"
                    " WHERE d.device_type = 'printer'"
                    "   AND UPPER(inv.value_text) = ?"
                    " ORDER BY c.model",
                    (str(equipment_no).strip().upper(),),
                )
                return [str(row["model"]) for row in rows]
            except Exception:  # noqa: BLE001 - старая база без таблицы
                return []
        values: list[str] = []
        try:
            rows = self.db.query(
                "SELECT model FROM cartridges WHERE TRIM(model) <> ''"
                " ORDER BY model"
            )
            values = [str(row["model"]) for row in rows]
        except Exception:  # noqa: BLE001 - старая база без таблицы
            values = []
        try:
            rows = self.db.query(
                "SELECT value_text FROM attr_cartridge_model"
                " WHERE valid_to IS NULL ORDER BY value_text"
            )
            for row in rows:
                text = str(row["value_text"] or "").strip()
                if text and text not in values:
                    values.append(text)
        except Exception:  # noqa: BLE001 - справочник не должен ломать форму
            pass
        return values

    def cartridges(self) -> list[dict]:
        """Модели картриджей с моделью принтера."""
        try:
            rows = self.db.query(
                "SELECT cartridge_id, model, printer_model, comment, created_at,"
                " created_by FROM cartridges ORDER BY model"
            )
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - старая база без таблицы
            return []

    def add_cartridge(self, model: str, printer_model: str = "",
                      comment: str = "", user: str = "") -> int:
        """Добавляет модель картриджа в новую таблицу cartridges."""
        text = str(model or "").strip()[:100]
        if not text:
            raise ValidationError("cartridge_model", "Укажите модель картриджа")
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT cartridge_id FROM cartridges WHERE model = ?", (text,)
            ).fetchone()
            if row is not None:
                return int(row[0])
            cursor = conn.execute(
                "INSERT INTO cartridges(model, printer_model, comment,"
                " created_at, created_by) VALUES (?,?,?,?,?)",
                (
                    text,
                    str(printer_model or "").strip()[:100] or None,
                    str(comment or "").strip()[:300] or None,
                    now_utc(),
                    user or self.user,
                ),
            )
            return int(cursor.lastrowid)

    def set_printer_cartridges(self, printer_no: str, models: list[str],
                               user: str = "") -> list[str]:
        """Задаёт список совместимых картриджей принтера."""
        number = str(printer_no or "").strip().upper()
        if not number:
            raise ValidationError("device_no", "Не указан номер принтера")
        cleaned: list[str] = []
        for raw in models or []:
            model = str(raw or "").strip()[:100]
            if model and model not in cleaned:
                cleaned.append(model)
        with self.db.transaction() as conn:
            target = key_device_id(conn, "printer", number)
            for model in cleaned:
                conn.execute(
                    "INSERT OR IGNORE INTO cartridges(model, printer_model,"
                    " comment, created_at, created_by) VALUES (?,?,?,?,?)",
                    (model, "", "", now_utc(), user or self.user),
                )
            conn.execute(
                "DELETE FROM printer_cartridges WHERE device_id = ?", (target,)
            )
            for model in cleaned:
                row = conn.execute(
                    "SELECT cartridge_id FROM cartridges WHERE model = ?",
                    (model,),
                ).fetchone()
                if row is None:
                    continue
                conn.execute(
                    "INSERT OR IGNORE INTO printer_cartridges(device_id,"
                    " cartridge_id, created_at, created_by) VALUES (?,?,?,?)",
                    (target, int(row[0]), now_utc(), user or self.user),
                )
        logger.info(
            "Принтер %s: совместимых картриджей %s", number, len(cleaned)
        )
        return cleaned

    def jobs(self, equipment_type: str, equipment_no: str) -> list[dict]:
        """Все работы по устройству, новые сверху."""
        rows = self.db.query(
            "SELECT job_id, device_type, device_no, job_date, kind, description,"
            " cost, performed_by, performed_by_employee, cartridge_model,"
            " created_at, created_by"
            " FROM service_jobs WHERE device_type = ? AND device_no = ?"
            " ORDER BY job_date DESC, job_id DESC",
            (equipment_type, (equipment_no or "").strip().upper()),
        )
        result = []
        for row in rows:
            item = dict(row)
            item["kind_label"] = KIND_LABELS.get(str(item["kind"]), str(item["kind"]))
            result.append(item)
        return result

    def last_job(self, equipment_type: str, equipment_no: str) -> dict | None:
        """Последняя работа по устройству."""
        jobs = self.jobs(equipment_type, equipment_no)
        return jobs[0] if jobs else None

    def add(
        self,
        equipment_type: str,
        equipment_no: str,
        job_date: str,
        kind: str = "repair",
        description: str = "",
        cost=None,
        performed_by: str = "",
        user: str | None = None,
        cartridge_model: str = "",
        performed_by_employee: bool = False,
    ) -> int:
        """Добавляет запись журнала и возвращает её номер."""
        equipment_type = validators.validate_equipment_type(equipment_type)
        number = (equipment_no or "").strip().upper()
        if not number:
            raise ValidationError("device_no", "Не указан инвентарный номер")
        moment = validators.normalize_date(job_date, "job_date", "Дата работ")
        if not moment or len(moment) != 10:
            raise ValidationError("job_date", "Дата работ: укажите полную дату")
        if kind not in KIND_LABELS:
            raise ValidationError("kind", "Неизвестный вид работ")
        amount = None
        if cost not in (None, ""):
            try:
                amount = round(float(str(cost).replace(",", ".")), 2)
            except (TypeError, ValueError) as exc:
                raise ValidationError("cost", "Стоимость: нужно число") from exc
            if amount < 0:
                raise ValidationError("cost", "Стоимость не может быть отрицательной")
        text = (description or "").strip()[:500] or None
        cartridge = (cartridge_model or "").strip()[:100] or None
        if kind == "cartridge" and not cartridge:
            raise ValidationError(
                "cartridge_model", "Для замены картриджа укажите модель картриджа"
            )
        if kind == "cartridge" and equipment_type == "printer":
            allowed = self.cartridge_models("printer", number)
            if not allowed:
                raise ValidationError(
                    "cartridge_model",
                    "Для принтера не заданы совместимые картриджи. "
                    "Добавьте их в карточке принтера.",
                )
            if cartridge not in allowed:
                raise ValidationError(
                    "cartridge_model",
                    f"Картридж «{cartridge}» не подходит для принтера "
                    f"{number}. Выберите модель из списка совместимых.",
                )
        performed = (performed_by or "").strip()[:120] or None
        author = user or self.user
        with self.db.transaction() as conn:
            target = key_device_id(conn, equipment_type, number)
            cursor = conn.execute(
                "INSERT INTO service_jobs_data(device_id, job_date, kind,"
                " description, cost, performed_by, performed_by_employee,"
                " cartridge_model, created_at, created_by)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    target,
                    moment,
                    kind,
                    text,
                    amount,
                    performed,
                    1 if performed_by_employee else 0,
                    cartridge,
                    now_utc(),
                    author,
                ),
            )
            job_id = int(cursor.lastrowid)
        logger.info(
            "Обслуживание %s %s: %s (%s)", equipment_type, number, kind, moment
        )
        return job_id

    def remove(self, job_id: int, user: str | None = None) -> bool:
        """Удаляет ошибочную запись журнала."""
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM service_jobs_data WHERE job_id = ?", (int(job_id),)
            )
            removed = cursor.rowcount > 0
        if removed:
            logger.info("Запись обслуживания %s удалена (%s)", job_id, user or self.user)
        return removed

    # ------------------------------------------------------------------ #
    #  Гарантия
    # ------------------------------------------------------------------ #
    def warranty_due(self, days: int = 30, limit: int = 500) -> list[dict]:
        """Техника, у которой гарантия кончается или уже кончилась.

        Сравнение идёт по тексту даты в виде ГГГГ-ММ-ДД: так даты и
        хранятся в базе.
        """
        today = date.today()
        horizon = (today + timedelta(days=int(days))).isoformat()
        result: list[dict] = []
        for equipment_type, table in EQUIPMENT_TABLES.items():
            rows = self.db.query(
                f"SELECT inventory_no, model, cabinet, warranty_until"
                f" FROM {table} WHERE valid_to IS NULL"
                " AND warranty_until IS NOT NULL AND TRIM(warranty_until) <> ''"
                " AND warranty_until <= ? ORDER BY warranty_until LIMIT ?",
                (horizon, int(limit)),
            )
            for row in rows:
                stamp = str(row["warranty_until"]).strip()
                days_left = None
                try:
                    parsed = datetime.strptime(stamp[:10], "%Y-%m-%d").date()
                    days_left = (parsed - today).days
                except ValueError:
                    pass
                result.append(
                    {
                        "equipment_type": equipment_type,
                        "type_label": LABELS[equipment_type],
                        "equipment_no": str(row["inventory_no"]),
                        "model": str(row["model"] or ""),
                        "cabinet": str(row["cabinet"] or ""),
                        "warranty_until": stamp,
                        "days_left": days_left,
                    }
                )
        result.sort(key=lambda item: str(item["warranty_until"]))
        return result

    def count_warranty_due(self, days: int = 30) -> int:
        """Сколько устройств требуют внимания по гарантии."""
        return len(self.warranty_due(days))


__all__ = ["KINDS", "KIND_LABELS", "MaintenanceService"]
