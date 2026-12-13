"""
Учёт программ и лицензий.

Раньше «ОС» была просто текстом, а лицензий не было совсем. Здесь отдельная
сущность: программа, ключ, число мест, срок и на каких устройствах стоит.

Считается остаток мест: seats минус число устройств. По сроку видно, что
пора продлевать.
"""
from __future__ import annotations

import logging

from db.connection import Database
from utils.errors import ConflictError, NotFoundError, ValidationError
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

#: Виды программ.
KINDS: tuple[tuple[str, str], ...] = (
    ("os", "Операционная система"),
    ("office", "Офисный пакет"),
    ("utility", "Служебная программа"),
    ("antivirus", "Антивирус"),
    ("other", "Другое"),
)
KIND_LABELS = dict(KINDS)


class LicenseService:
    """Программы, лицензии и устройства, где они стоят."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"

    # ------------------------------------------------------------------ #
    #  Программы
    # ------------------------------------------------------------------ #
    def software(self) -> list[dict]:
        rows = self.db.query(
            "SELECT s.software_id, s.name, s.vendor, s.kind, s.notes,"
            " (SELECT COUNT(*) FROM licenses l"
            "   WHERE l.software_id = s.software_id AND l.is_active = 1)"
            "   AS licenses"
            " FROM software s WHERE s.is_active = 1"
            " ORDER BY s.name"
        )
        result = []
        for row in rows:
            item = dict(row)
            item["kind_label"] = KIND_LABELS.get(str(item.get("kind")),
                                                  str(item.get("kind") or ""))
            result.append(item)
        return result

    def add_software(self, name: str, vendor: str = "", kind: str = "other",
                     notes: str = "", user: str | None = None) -> int:
        """Добавляет программу в справочник."""
        text = str(name or "").strip()
        if not text:
            raise ValidationError("name", "Укажите название программы")
        if kind not in KIND_LABELS:
            kind = "other"
        author = user or self.user
        with self.db.transaction() as conn:
            exists = conn.execute(
                "SELECT software_id FROM software WHERE name = ?"
                " AND IFNULL(vendor, '') = ?",
                (text, (vendor or "").strip()),
            ).fetchone()
            if exists:
                raise ConflictError(f"Программа «{text}» уже есть в справочнике")
            cursor = conn.execute(
                "INSERT INTO software(name, vendor, kind, notes, created_at,"
                " created_by) VALUES (?,?,?,?,?,?)",
                (
                    text,
                    (vendor or "").strip() or None,
                    kind,
                    (notes or "").strip()[:500] or None,
                    now_utc(),
                    author,
                ),
            )
            software_id = int(cursor.lastrowid)
        logger.info("Программа добавлена: %s", text)
        return software_id

    def remove_software(self, software_id: int) -> None:
        """Убирает программу и её лицензии из учёта."""
        if self.db.query_one(
            "SELECT 1 FROM software WHERE software_id = ?", (int(software_id),)
        ) is None:
            raise NotFoundError("Программа не найдена")
        self.db.execute(
            "DELETE FROM software WHERE software_id = ?", (int(software_id),)
        )

    # ------------------------------------------------------------------ #
    #  Лицензии
    # ------------------------------------------------------------------ #
    def licenses(self, software_id: int | None = None) -> list[dict]:
        """Лицензии с программой, числом мест и занятыми местами."""
        sql = (
            "SELECT l.license_id, l.software_id, s.name AS software,"
            " s.vendor, s.kind, l.license_key, l.seats, l.valid_until,"
            " l.purchase_date, l.notes, l.is_active,"
            " (SELECT COUNT(*) FROM license_devices d"
            "   WHERE d.license_id = l.license_id) AS used"
            " FROM licenses l JOIN software s ON s.software_id = l.software_id"
        )
        params: tuple = ()
        if software_id is not None:
            sql += " WHERE l.software_id = ?"
            params = (int(software_id),)
        sql += " ORDER BY s.name, l.valid_until"
        result = []
        for row in self.db.query(sql, params):
            item = dict(row)
            seats = int(item.get("seats") or 0)
            used = int(item.get("used") or 0)
            item["free"] = max(0, seats - used)
            item["expired"] = _is_expired(str(item.get("valid_until") or ""))
            result.append(item)
        return result

    def add_license(
        self,
        software_id: int,
        license_key: str = "",
        seats: int = 1,
        valid_until: str = "",
        purchase_date: str = "",
        notes: str = "",
        user: str | None = None,
    ) -> int:
        """Добавляет лицензию программе."""
        if self.db.query_one(
            "SELECT 1 FROM software WHERE software_id = ?", (int(software_id),)
        ) is None:
            raise NotFoundError("Программа не найдена")
        try:
            seats = int(seats)
        except (TypeError, ValueError) as exc:
            raise ValidationError("seats", "Число мест: нужно целое число") from exc
        if seats < 0:
            raise ValidationError("seats", "Число мест не может быть отрицательным")
        author = user or self.user
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO licenses(software_id, license_key, seats,"
                " valid_until, purchase_date, notes, created_at, created_by)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    int(software_id),
                    (license_key or "").strip()[:200] or None,
                    seats,
                    _date_or_none(valid_until),
                    _date_or_none(purchase_date),
                    (notes or "").strip()[:500] or None,
                    now_utc(),
                    author,
                ),
            )
            license_id = int(cursor.lastrowid)
        logger.info("Лицензия добавлена: %s, мест %s", license_id, seats)
        return license_id

    def remove_license(self, license_id: int) -> None:
        """Удаляет лицензию вместе с привязками к устройствам."""
        if self.db.query_one(
            "SELECT 1 FROM licenses WHERE license_id = ?", (int(license_id),)
        ) is None:
            raise NotFoundError("Лицензия не найдена")
        self.db.execute(
            "DELETE FROM licenses WHERE license_id = ?", (int(license_id),)
        )

    # ------------------------------------------------------------------ #
    #  Устройства
    # ------------------------------------------------------------------ #
    def devices(self, license_id: int) -> list[dict]:
        """На каких устройствах стоит лицензия."""
        rows = self.db.query(
            "SELECT license_device_id, license_id, device_type, inventory_no,"
            " assigned_at, created_by FROM license_devices"
            " WHERE license_id = ? ORDER BY inventory_no",
            (int(license_id),),
        )
        return [dict(row) for row in rows]

    def assign(self, license_id: int, device_type: str, inventory_no: str,
               user: str | None = None) -> int:
        """Ставит лицензию на устройство."""
        license_row = self.db.query_one(
            "SELECT seats FROM licenses WHERE license_id = ?", (int(license_id),)
        )
        if license_row is None:
            raise NotFoundError("Лицензия не найдена")
        number = str(inventory_no or "").strip().upper()
        if not number:
            raise ValidationError("inventory_no", "Укажите инвентарный номер")
        if device_type not in ("pc", "laptop", "printer", "monitor", "phone"):
            raise ValidationError("device_type", "Неизвестный вид техники")
        used = int(
            self.db.scalar(
                "SELECT COUNT(*) FROM license_devices WHERE license_id = ?",
                (int(license_id),),
                default=0,
            )
        )
        seats = int(license_row["seats"] or 0)
        if seats and used >= seats:
            raise ConflictError(
                f"Свободных мест нет: оплачено {seats}, занято {used}. "
                "Добавьте лицензию или освободите место."
            )
        author = user or self.user
        with self.db.transaction() as conn:
            exists = conn.execute(
                "SELECT 1 FROM license_devices WHERE license_id = ?"
                " AND device_type = ? AND inventory_no = ?",
                (int(license_id), device_type, number),
            ).fetchone()
            if exists:
                raise ConflictError(
                    f"Лицензия уже стоит на {number}"
                )
            cursor = conn.execute(
                "INSERT INTO license_devices(license_id, device_type,"
                " inventory_no, assigned_at, created_by) VALUES (?,?,?,?,?)",
                (int(license_id), device_type, number, now_utc(), author),
            )
            return int(cursor.lastrowid)

    def unassign(self, license_device_id: int) -> None:
        """Снимает лицензию с устройства."""
        if self.db.query_one(
            "SELECT 1 FROM license_devices WHERE license_device_id = ?",
            (int(license_device_id),),
        ) is None:
            raise NotFoundError("Привязка не найдена")
        self.db.execute(
            "DELETE FROM license_devices WHERE license_device_id = ?",
            (int(license_device_id),),
        )

    # ------------------------------------------------------------------ #
    #  Сводка
    # ------------------------------------------------------------------ #
    def summary(self) -> dict:
        """Числа для отчёта: программ, лицензий, мест, истекающих."""
        soft = int(self.db.scalar("SELECT COUNT(*) FROM software"
                                  " WHERE is_active = 1", default=0))
        licenses = self.licenses()
        seats = sum(int(item["seats"] or 0) for item in licenses)
        used = sum(int(item["used"] or 0) for item in licenses)
        expired = sum(1 for item in licenses if item["expired"])
        return {
            "software": soft,
            "licenses": len(licenses),
            "seats": seats,
            "used": used,
            "free": max(0, seats - used),
            "expired": expired,
        }


def _date_or_none(value: str) -> str | None:
    """Дата в виде ГГГГ-ММ-ДД или None."""
    text = str(value or "").strip()[:10]
    if not text:
        return None
    from datetime import datetime

    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValidationError("date", f"Дата «{text}»: нужен вид ГГГГ-ММ-ДД") from exc
    return text


def _is_expired(value: str) -> bool:
    """Срок лицензии уже прошёл."""
    text = str(value or "").strip()[:10]
    if not text:
        return False
    from datetime import date

    return text < date.today().isoformat()


__all__ = ["LicenseService", "KINDS", "KIND_LABELS"]
