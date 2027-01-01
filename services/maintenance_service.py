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
from utils.errors import AccessDeniedError, ValidationError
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

    def __init__(self, database: Database, user: str = "",
                 role: str | None = None):
        self.db = database
        self.user = user or "system"
        self._role = role

    def _require_admin(self) -> None:
        """Правка справочника картриджей доступна только администратору."""
        from utils.access import can_admin

        role = self._role if self._role is not None else "admin"
        if not can_admin(role):
            raise AccessDeniedError(
                "Недостаточно прав: картриджи меняет только администратор"
            )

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
                    "   AND c.deleted = 0"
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
                "SELECT model FROM cartridges"
                " WHERE deleted = 0 AND TRIM(model) <> '' ORDER BY model"
            )
            values = [str(row["model"]) for row in rows]
        except Exception:  # noqa: BLE001 - старая база без таблицы
            values = []
        return values

    @staticmethod
    def printer_label(printer: dict) -> str:
        """Подпись принтера для списков: номер и модель или название."""
        number = str(printer.get("inventory_no") or "").strip()
        title = str(
            printer.get("model") or printer.get("name") or ""
        ).strip()
        return f"{number} — {title}" if title else number

    def cartridge_printers(self, cartridge_id: int) -> list[dict]:
        """Принтеры из справочника, к которым привязан картридж."""
        try:
            rows = self.db.query(
                "SELECT inv.value_text AS inventory_no,"
                " COALESCE(md.value_text, '') AS model,"
                " COALESCE(nm.value_text, '') AS name"
                " FROM printer_cartridges pc"
                " JOIN devices_data d ON d.device_id = pc.device_id"
                "   AND d.valid_to IS NULL AND d.device_type = 'printer'"
                " JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id"
                " LEFT JOIN attr_model md ON md.id = d.model_attr_id"
                " LEFT JOIN attr_name nm ON nm.id = d.name_attr_id"
                " WHERE pc.cartridge_id = ?"
                " ORDER BY inv.value_text",
                (int(cartridge_id),),
            )
            return [dict(row) for row in rows]
        except Exception:  # noqa: BLE001 - старая база без таблицы
            return []

    def cartridges(self) -> list[dict]:
        """Активные модели картриджей с привязанными принтерами."""
        try:
            rows = self.db.query(
                "SELECT c.cartridge_id, c.model, c.printer_model, c.comment,"
                " c.created_at, c.created_by,"
                " COALESCE(cs.total_received, 0) AS total_received,"
                " COALESCE(cs.total_replaced, 0) AS total_replaced,"
                " COALESCE(cs.stock_on_hand, 0) AS stock_on_hand,"
                " (SELECT COUNT(*) FROM printer_cartridges pc"
                "  JOIN devices_data d ON d.device_id = pc.device_id"
                "   AND d.valid_to IS NULL"
                "  WHERE pc.cartridge_id = c.cartridge_id) AS usage"
                " FROM cartridges c"
                " LEFT JOIN v_cartridge_stock cs"
                "   ON cs.cartridge_id = c.cartridge_id"
                " WHERE c.deleted = 0 ORDER BY c.model"
            )
            links = self.db.query(
                "SELECT pc.cartridge_id, inv.value_text AS inventory_no,"
                " COALESCE(md.value_text, '') AS model,"
                " COALESCE(nm.value_text, '') AS name"
                " FROM printer_cartridges pc"
                " JOIN devices_data d ON d.device_id = pc.device_id"
                "   AND d.valid_to IS NULL AND d.device_type = 'printer'"
                " JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id"
                " LEFT JOIN attr_model md ON md.id = d.model_attr_id"
                " LEFT JOIN attr_name nm ON nm.id = d.name_attr_id"
                " ORDER BY inv.value_text"
            )
        except Exception:  # noqa: BLE001 - старая база без таблицы
            return []
        by_cartridge: dict[int, list[dict]] = {}
        for row in links:
            by_cartridge.setdefault(int(row["cartridge_id"]), []).append(dict(row))
        result = []
        for row in rows:
            item = dict(row)
            printers = by_cartridge.get(int(item["cartridge_id"]), [])
            item["printers"] = printers
            item["printers_text"] = "\n".join(
                self.printer_label(printer) for printer in printers
            )
            result.append(item)
        return result

    def _write_cartridge_printers(
        self,
        conn,
        cartridge_id: int,
        printer_nos: list[str],
        user: str = "",
        replace: bool = True,
    ) -> list[str]:
        """Записывает связи картриджа с принтерами из справочника."""
        cleaned: list[str] = []
        for raw in printer_nos or []:
            number = str(raw or "").strip().upper()
            if number and number not in cleaned:
                cleaned.append(number)
        targets: list[int] = []
        for number in cleaned:
            targets.append(key_device_id(conn, "printer", number))
        if replace:
            conn.execute(
                "DELETE FROM printer_cartridges WHERE cartridge_id = ?",
                (int(cartridge_id),),
            )
        for target in targets:
            conn.execute(
                "INSERT OR IGNORE INTO printer_cartridges(device_id,"
                " cartridge_id, created_at, created_by) VALUES (?,?,?,?)",
                (target, int(cartridge_id), now_utc(), user or self.user),
            )
        return cleaned

    def set_cartridge_printers(
        self, cartridge_id: int, printer_nos: list[str], user: str = ""
    ) -> list[str]:
        """Задаёт принтеры из справочника, к которым подходит картридж."""
        self._require_admin()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT model FROM cartridges"
                " WHERE cartridge_id = ? AND deleted = 0",
                (int(cartridge_id),),
            ).fetchone()
            if row is None:
                raise ValidationError("cartridge_model", "Картридж не найден")
            cleaned = self._write_cartridge_printers(
                conn, int(cartridge_id), printer_nos, user, replace=True
            )
        logger.info(
            "Картридж %s: привязано принтеров %s",
            row["model"],
            len(cleaned),
        )
        return cleaned

    def add_cartridge(self, model: str, printer_model: str = "",
                      comment: str = "", user: str = "",
                      printers: list[str] | None = None) -> int:
        """Добавляет модель картриджа и при необходимости привязку принтеров."""
        self._require_admin()
        text = str(model or "").strip()[:100]
        if not text:
            raise ValidationError("cartridge_model", "Укажите модель картриджа")
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT cartridge_id FROM cartridges"
                " WHERE model = ? AND deleted = 0 ORDER BY cartridge_id LIMIT 1",
                (text,),
            ).fetchone()
            if row is not None:
                cartridge_id = int(row[0])
                if printers is not None:
                    self._write_cartridge_printers(
                        conn, cartridge_id, printers, user, replace=False
                    )
                return cartridge_id
            cursor = conn.execute(
                "INSERT INTO cartridges(model, printer_model, comment,"
                " created_at, created_by, deleted) VALUES (?,?,?,?,?,0)",
                (
                    text,
                    str(printer_model or "").strip()[:100] or None,
                    str(comment or "").strip()[:300] or None,
                    now_utc(),
                    user or self.user,
                ),
            )
            cartridge_id = int(cursor.lastrowid)
            if printers is not None:
                self._write_cartridge_printers(
                    conn, cartridge_id, printers, user, replace=True
                )
            return cartridge_id

    def update_cartridge(self, cartridge_id: int, model: str,
                         printer_model: str = "", comment: str = "",
                         user: str = "",
                         printers: list[str] | None = None) -> bool:
        """Меняет модель, примечание и привязку принтеров."""
        self._require_admin()
        text = str(model or "").strip()[:100]
        if not text:
            raise ValidationError("cartridge_model", "Укажите модель картриджа")
        with self.db.transaction() as conn:
            duplicate = conn.execute(
                "SELECT cartridge_id FROM cartridges"
                " WHERE model = ? AND deleted = 0 AND cartridge_id <> ?",
                (text, int(cartridge_id)),
            ).fetchone()
            if duplicate is not None:
                raise ValidationError("cartridge_model",
                                      "Такая модель картриджа уже есть")
            cursor = conn.execute(
                "UPDATE cartridges SET model = ?, printer_model = ?,"
                " comment = ? WHERE cartridge_id = ? AND deleted = 0",
                (
                    text,
                    str(printer_model or "").strip()[:100] or None,
                    str(comment or "").strip()[:300] or None,
                    int(cartridge_id),
                ),
            )
            updated = (cursor.rowcount or 0) > 0
            if updated and printers is not None:
                self._write_cartridge_printers(
                    conn, int(cartridge_id), printers, user, replace=True
                )
            return updated

    def delete_cartridge(self, cartridge_id: int, user: str = "") -> bool:
        """Мягкое удаление модели картриджа: deleted = 1, строка остаётся."""
        self._require_admin()
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE cartridges SET deleted = 1"
                " WHERE cartridge_id = ? AND deleted = 0",
                (int(cartridge_id),),
            )
            return (cursor.rowcount or 0) > 0

    def set_printer_cartridges(self, printer_no: str, models: list[str],
                               user: str = "") -> list[str]:
        """Задаёт список совместимых картриджей принтера."""
        self._require_admin()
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
            conn.execute(
                "DELETE FROM printer_cartridges WHERE device_id = ?", (target,)
            )
            for model in cleaned:
                row = conn.execute(
                    "SELECT cartridge_id FROM cartridges"
                    " WHERE model = ? AND deleted = 0"
                    " ORDER BY cartridge_id LIMIT 1",
                    (model,),
                ).fetchone()
                if row is None:
                    cursor = conn.execute(
                        "INSERT INTO cartridges(model, printer_model, comment,"
                        " created_at, created_by, deleted) VALUES (?,?,?,?,?,0)",
                        (model, "", "", now_utc(), user or self.user),
                    )
                    cartridge_id = int(cursor.lastrowid)
                else:
                    cartridge_id = int(row[0])
                conn.execute(
                    "INSERT OR IGNORE INTO printer_cartridges(device_id,"
                    " cartridge_id, created_at, created_by) VALUES (?,?,?,?)",
                    (target, cartridge_id, now_utc(), user or self.user),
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
                f"SELECT inventory_no, model, mac, cabinet, warranty_until"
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
                        "mac": str(row["mac"] or ""),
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
