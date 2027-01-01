"""Приход и замена картриджей с неизменяемой историей движения."""
from __future__ import annotations

from datetime import date

from db.connection import Database
from repositories.audit import AuditRepository
from utils.access import can_edit
from utils.errors import AccessDeniedError, ValidationError
from utils.timeutil import now_utc


class CartridgeMovementService:
    """Записывает приход и замену картриджей и рассчитывает их остаток."""

    def __init__(self, database: Database, user: str = "",
                 role: str | None = None):
        self.db = database
        self.user = str(user or "system")
        self.role = role or "admin"

    def _require_edit(self) -> None:
        if not can_edit(self.role):
            raise AccessDeniedError(
                "Недостаточно прав: движение картриджей доступно только admin/editor"
            )

    @staticmethod
    def _positive_int(value, field: str, title: str) -> int:
        if isinstance(value, bool):
            raise ValidationError(field, f"{title}: укажите положительное число")
        try:
            result = int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValidationError(
                field, f"{title}: укажите положительное число"
            ) from exc
        if result <= 0:
            raise ValidationError(field, f"{title}: укажите положительное число")
        return result

    @staticmethod
    def _text(value, field: str, title: str, *, required: bool = False,
              limit: int = 1000) -> str:
        result = str(value or "").strip()
        if required and not result:
            raise ValidationError(field, f"{title}: заполните поле")
        if len(result) > limit:
            raise ValidationError(field, f"{title}: не более {limit} символов")
        return result

    @staticmethod
    def _date(value, field: str, title: str) -> str:
        try:
            return date.fromisoformat(str(value or "").strip()).isoformat()
        except ValueError as exc:
            raise ValidationError(field, f"{title}: укажите дату ГГГГ-ММ-ДД") from exc

    @staticmethod
    def _active_cartridge(conn, cartridge_id: int):
        row = conn.execute(
            "SELECT cartridge_id, model FROM cartridges"
            " WHERE cartridge_id = ? AND deleted = 0",
            (cartridge_id,),
        ).fetchone()
        if row is None:
            raise ValidationError("cartridge_id", "Модель картриджа не найдена")
        return row

    @staticmethod
    def _stock_in(conn, cartridge_id: int) -> int:
        row = conn.execute(
            "SELECT COALESCE((SELECT SUM(quantity) FROM cartridge_receipts"
            " WHERE cartridge_id = ?), 0) -"
            " (SELECT COUNT(*) FROM cartridge_replacements"
            " WHERE cartridge_id = ?)",
            (cartridge_id, cartridge_id),
        ).fetchone()
        return int(row[0] or 0) if row else 0

    def stock(self) -> list[dict]:
        """Возвращает модели и вычисленные остатки."""
        return [dict(row) for row in self.db.query(
            "SELECT cartridge_id, model, total_received, total_replaced,"
            " stock_on_hand FROM v_cartridge_stock ORDER BY model"
        )]

    def printers(self) -> list[dict]:
        """Текущие принтеры, доступные для записи замены."""
        rows = self.db.query(
            "SELECT d.device_id, inv.value_text AS inventory_no,"
            " COALESCE(md.value_text, '') AS model,"
            " COALESCE(nm.value_text, '') AS name"
            " FROM devices_data d"
            " LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id"
            " LEFT JOIN attr_model md ON md.id = d.model_attr_id"
            " LEFT JOIN attr_name nm ON nm.id = d.name_attr_id"
            " WHERE d.device_type = 'printer' AND d.valid_to IS NULL"
            " AND COALESCE(d.is_draft, 0) = 0 ORDER BY inv.value_text"
        )
        return [dict(row) for row in rows]

    def compatible_cartridges(self, device_id: int) -> list[dict]:
        """Возвращает активные модели, привязанные к выбранному принтеру."""
        try:
            ident = self._positive_int(device_id, "device_id", "Принтер")
        except ValidationError:
            return []
        rows = self.db.query(
            "SELECT c.cartridge_id, c.model FROM printer_cartridges pc"
            " JOIN devices_data d ON d.device_id = pc.device_id"
            "  AND d.valid_to IS NULL AND d.device_type = 'printer'"
            " JOIN cartridges c ON c.cartridge_id = pc.cartridge_id"
            " WHERE pc.device_id = ? AND c.deleted = 0 ORDER BY c.model",
            (ident,),
        )
        return [dict(row) for row in rows]

    def receipts(self) -> list[dict]:
        """Последние приходы; строки истории не редактируются."""
        rows = self.db.query(
            "SELECT receipt_id, cartridge_id, cartridge_model, quantity,"
            " received_at, received_by, basis, comment, created_at, created_by"
            " FROM cartridge_receipts"
            " ORDER BY received_at DESC, receipt_id DESC"
        )
        return [dict(row) for row in rows]

    def replacements(self) -> list[dict]:
        """Последние замены с сохранёнными подписями принтера и модели."""
        rows = self.db.query(
            "SELECT replacement_id, device_id, printer_inventory_no,"
            " printer_model, cartridge_id, cartridge_model, replaced_at,"
            " replaced_by, comment, created_at, created_by"
            " FROM cartridge_replacements"
            " ORDER BY replaced_at DESC, replacement_id DESC"
        )
        return [dict(row) for row in rows]

    def receive(self, cartridge_id: int, quantity: int, received_at: str,
                received_by: str, basis: str = "", comment: str = "") -> int:
        """Добавляет приход и связанную запись аудита в одной транзакции."""
        self._require_edit()
        ident = self._positive_int(cartridge_id, "cartridge_id", "Модель")
        amount = self._positive_int(quantity, "quantity", "Количество")
        if amount > 1_000_000:
            raise ValidationError("quantity", "Количество не должно превышать 1 000 000")
        moment = self._date(received_at, "received_at", "Дата прихода")
        actor = self._text(received_by, "received_by", "Кто принял",
                           required=True, limit=120)
        reason = self._text(basis, "basis", "Основание", limit=250)
        note = self._text(comment, "comment", "Комментарий", limit=2000)
        created = now_utc()

        with self.db.transaction() as conn:
            cartridge = self._active_cartridge(conn, ident)
            cursor = conn.execute(
                "INSERT INTO cartridge_receipts"
                " (cartridge_id, cartridge_model, quantity, received_at,"
                " received_by, basis, comment, created_at, created_by)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (ident, str(cartridge["model"]), amount, moment, actor,
                 reason, note, created, self.user),
            )
            receipt_id = int(cursor.lastrowid)
            AuditRepository.write(
                conn, "cartridge_receipts", str(receipt_id), "INSERT",
                created, self.user,
                {
                    "cartridge_id": [None, ident],
                    "model": [None, str(cartridge["model"])],
                    "quantity": [None, amount],
                    "received_at": [None, moment],
                    "received_by": [None, actor],
                    "basis": [None, reason],
                    "comment": [None, note],
                },
            )
        return receipt_id

    def replace(self, device_id: int, cartridge_id: int, replaced_at: str,
                replaced_by: str, comment: str = "") -> dict:
        """Записывает замену; при нулевом остатке сохраняет отрицательный баланс."""
        self._require_edit()
        printer_id = self._positive_int(device_id, "device_id", "Принтер")
        ident = self._positive_int(cartridge_id, "cartridge_id", "Модель")
        moment = self._date(replaced_at, "replaced_at", "Дата замены")
        actor = self._text(replaced_by, "replaced_by", "Кто заменил",
                           required=True, limit=120)
        note = self._text(comment, "comment", "Комментарий", limit=2000)
        created = now_utc()

        with self.db.transaction() as conn:
            cartridge = self._active_cartridge(conn, ident)
            printer = conn.execute(
                "SELECT inv.value_text AS inventory_no,"
                " COALESCE(md.value_text, '') AS model"
                " FROM devices_data d"
                " JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id"
                " LEFT JOIN attr_model md ON md.id = d.model_attr_id"
                " WHERE d.device_id = ? AND d.device_type = 'printer'"
                " AND d.valid_to IS NULL AND COALESCE(d.is_draft, 0) = 0",
                (printer_id,),
            ).fetchone()
            if printer is None:
                raise ValidationError("device_id", "Текущий принтер не найден")
            compatible = conn.execute(
                "SELECT 1 FROM printer_cartridges"
                " WHERE device_id = ? AND cartridge_id = ?",
                (printer_id, ident),
            ).fetchone()
            if compatible is None:
                raise ValidationError(
                    "cartridge_id", "Модель картриджа не совместима с принтером"
                )

            stock_before = self._stock_in(conn, ident)
            cursor = conn.execute(
                "INSERT INTO cartridge_replacements"
                " (device_id, printer_inventory_no, printer_model, cartridge_id,"
                " cartridge_model, replaced_at, replaced_by, comment,"
                " created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (printer_id, str(printer["inventory_no"]), str(printer["model"]),
                 ident, str(cartridge["model"]), moment, actor, note,
                 created, self.user),
            )
            replacement_id = int(cursor.lastrowid)
            stock_after = stock_before - 1
            AuditRepository.write(
                conn, "cartridge_replacements", str(replacement_id), "INSERT",
                created, self.user,
                {
                    "device_id": [None, printer_id],
                    "printer_inventory_no": [None, str(printer["inventory_no"])],
                    "cartridge_id": [None, ident],
                    "model": [None, str(cartridge["model"])],
                    "replaced_at": [None, moment],
                    "replaced_by": [None, actor],
                    "comment": [None, note],
                    "stock_on_hand": [stock_before, stock_after],
                },
                device_id=printer_id,
            )

        return {
            "replacement_id": replacement_id,
            "stock_before": stock_before,
            "stock_after": stock_after,
            "low_stock": stock_before <= 0,
        }
