"""
Учёт программ и лицензий.

Раньше «ОС» была просто текстом, а лицензий не было совсем. Здесь отдельная
сущность: программа, ключ, число мест, срок и на каких устройствах стоит.

Считается остаток мест: seats минус число устройств. По сроку видно, что
пора продлевать.
"""
from __future__ import annotations

import logging
from datetime import date, datetime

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

#: Вид техники → таблица (представление) с инвентарными номерами.
_DEVICE_VIEWS = {
    "pc": "computers", "laptop": "laptops", "printer": "printers",
    "monitor": "monitors", "phone": "phones",
}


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

    def update_software(self, software_id: int, name: str, vendor: str = "",
                        kind: str = "other", notes: str = "") -> bool:
        """Меняет запись программы в справочнике."""
        text = str(name or "").strip()
        if not text:
            raise ValidationError("name", "Укажите название программы")
        if kind not in KIND_LABELS:
            kind = "other"
        vendor_text = str(vendor or "").strip()
        if self.db.query_one(
            "SELECT 1 FROM software WHERE software_id = ?", (int(software_id),)
        ) is None:
            raise NotFoundError("Программа не найдена")
        duplicate = self.db.query_one(
            "SELECT software_id FROM software WHERE name = ?"
            " AND IFNULL(vendor, '') = ? AND software_id <> ?",
            (text, vendor_text, int(software_id)),
        )
        if duplicate is not None:
            raise ConflictError(f"Программа «{text}» уже есть в справочнике")
        self.db.execute(
            "UPDATE software SET name = ?, vendor = ?, kind = ?, notes = ?"
            " WHERE software_id = ?",
            (text, vendor_text or None, kind,
             str(notes or "").strip()[:500] or None, int(software_id)),
        )
        logger.info("Программа изменена: %s", text)
        return True

    def remove_software(self, software_id: int) -> None:
        """Убирает программу и её лицензии из учёта."""
        if self.db.query_one(
            "SELECT 1 FROM software WHERE software_id = ?", (int(software_id),)
        ) is None:
            raise NotFoundError("Программа не найдена")
        used = int(self.db.scalar(
            "SELECT COUNT(*) FROM licenses WHERE software_id = ? AND deleted = 0",
            (int(software_id),), default=0,
        ))
        if used:
            raise ConflictError(
                "Сначала удалите лицензии программы: их " + str(used)
            )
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
            sql += " WHERE l.software_id = ? AND l.deleted = 0"
            params = (int(software_id),)
        else:
            sql += " WHERE l.deleted = 0"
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
        key, seats, until, purchased, note = _license_fields(
            license_key, seats, valid_until, purchase_date, notes
        )
        author = user or self.user
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO licenses(software_id, license_key, seats,"
                " valid_until, purchase_date, notes, created_at, created_by)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    int(software_id), key, seats, until, purchased, note,
                    now_utc(), author,
                ),
            )
            license_id = int(cursor.lastrowid)
        logger.info("Лицензия добавлена: %s, мест %s", license_id, seats)
        return license_id

    def update_license(
        self,
        license_id: int,
        software_id: int,
        license_key: str = "",
        seats: int = 1,
        valid_until: str = "",
        purchase_date: str = "",
        notes: str = "",
    ) -> bool:
        """Меняет лицензию в новом окне."""
        if self.db.query_one(
            "SELECT 1 FROM licenses WHERE license_id = ? AND deleted = 0",
            (int(license_id),),
        ) is None:
            raise NotFoundError("Лицензия не найдена")
        if self.db.query_one(
            "SELECT 1 FROM software WHERE software_id = ?", (int(software_id),)
        ) is None:
            raise NotFoundError("Программа не найдена")
        key, seats, until, purchased, note = _license_fields(
            license_key, seats, valid_until, purchase_date, notes
        )
        self.db.execute(
            "UPDATE licenses SET software_id = ?, license_key = ?,"
            " seats = ?, valid_until = ?, purchase_date = ?, notes = ?"
            " WHERE license_id = ?",
            (int(software_id), key, seats, until, purchased, note,
             int(license_id)),
        )
        logger.info("Лицензия изменена: %s", license_id)
        return True

    def remove_license(self, license_id: int) -> None:
        """Мягко удаляет лицензию, если нет активных привязок."""
        if self.db.query_one(
            "SELECT 1 FROM licenses WHERE license_id = ? AND deleted = 0",
            (int(license_id),),
        ) is None:
            raise NotFoundError("Лицензия не найдена")
        used = int(self.db.scalar(
            "SELECT COUNT(*) FROM license_devices WHERE license_id = ?",
            (int(license_id),), default=0,
        ))
        if used:
            raise ConflictError(
                "Сначала освободите места: лицензия привязана к устройствам"
            )
        self.db.execute(
            "UPDATE licenses SET deleted = 1 WHERE license_id = ?",
            (int(license_id),),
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

    def device_numbers(self, device_type: str) -> list[str]:
        """Инвентарные номера техники вида: для выпадающего списка."""
        view = _DEVICE_VIEWS.get(str(device_type), "")
        if not view:
            return []
        try:
            rows = self.db.query(
                f"SELECT inventory_no FROM {view}" 
                " WHERE valid_to IS NULL ORDER BY inventory_no"
            )
        except Exception:  # noqa: BLE001 - старая база без представления
            return []
        return [str(row["inventory_no"]) for row in rows
                if str(row["inventory_no"] or "").strip()]

    def assign(self, license_id: int, device_type: str, inventory_no: str,
               user: str | None = None) -> int:
        """Ставит лицензию на устройство."""
        license_row = self.db.query_one(
            "SELECT seats FROM licenses WHERE license_id = ? AND deleted = 0",
            (int(license_id),),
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
    #  Три блока: программы → лицензии → устройства
    # ------------------------------------------------------------------ #
    def assignment(self, license_id: int, device_type: str,
                   inventory_no: str) -> dict | None:
        """Привязка лицензии к устройству (если уже стоит)."""
        row = self.db.query_one(
            "SELECT license_device_id, license_id, device_type, inventory_no,"
            " assigned_at, created_by FROM license_devices"
            " WHERE license_id = ? AND device_type = ? AND inventory_no = ?",
            (int(license_id), str(device_type or ""),
             str(inventory_no or "").strip().upper()),
        )
        return dict(row) if row else None

    def update_assignment(self, license_device_id: int, license_id: int,
                          device_type: str, inventory_no: str) -> bool:
        """Меняет привязку: лицензию или устройство у существующей установки."""
        row = self.db.query_one(
            "SELECT license_id FROM license_devices WHERE license_device_id = ?",
            (int(license_device_id),),
        )
        if row is None:
            raise NotFoundError("Привязка не найдена")
        license_row = self.db.query_one(
            "SELECT seats FROM licenses WHERE license_id = ? AND deleted = 0",
            (int(license_id),),
        )
        if license_row is None:
            raise NotFoundError("Лицензия не найдена")
        number = str(inventory_no or "").strip().upper()
        if not number:
            raise ValidationError("inventory_no", "Укажите инвентарный номер")
        if device_type not in _DEVICE_VIEWS:
            raise ValidationError("device_type", "Неизвестный вид техники")
        duplicate = self.db.query_one(
            "SELECT 1 FROM license_devices WHERE license_id = ?"
            " AND device_type = ? AND inventory_no = ?"
            " AND license_device_id <> ?",
            (int(license_id), device_type, number, int(license_device_id)),
        )
        if duplicate is not None:
            raise ConflictError(f"Лицензия уже стоит на {number}")
        old_license = int(row["license_id"])
        if int(license_id) != old_license:
            used = int(self.db.scalar(
                "SELECT COUNT(*) FROM license_devices WHERE license_id = ?",
                (int(license_id),), default=0,
            ))
            seats = int(license_row["seats"] or 0)
            if seats and used >= seats:
                raise ConflictError(
                    f"Свободных мест нет: оплачено {seats}, занято {used}. "
                    "Добавьте лицензию или освободите место."
                )
        self.db.execute(
            "UPDATE license_devices SET license_id = ?, device_type = ?,"
            " inventory_no = ? WHERE license_device_id = ?",
            (int(license_id), device_type, number, int(license_device_id)),
        )
        logger.info("Привязка изменена: %s", license_device_id)
        return True

    def installations(self, device_type: str, inventory_no: str) -> list[dict]:
        """Что установлено на устройстве: программы, лицензии и ключи."""
        number = str(inventory_no or "").strip().upper()
        rows = self.db.query(
            "SELECT ld.license_device_id, ld.license_id, ld.device_type,"
            " ld.inventory_no, ld.assigned_at, l.software_id, s.name AS software,"
            " s.vendor, l.license_key, l.seats, l.valid_until,"
            " (SELECT COUNT(*) FROM license_devices x"
            "   WHERE x.license_id = l.license_id) AS used"
            " FROM license_devices ld"
            " JOIN licenses l ON l.license_id = ld.license_id"
            " JOIN software s ON s.software_id = l.software_id"
            " WHERE ld.device_type = ? AND ld.inventory_no = ?"
            "   AND l.deleted = 0"
            " ORDER BY s.name, l.valid_until",
            (str(device_type or ""), number),
        )
        result = []
        for row in rows:
            item = dict(row)
            item["expired"] = _is_expired(str(item.get("valid_until") or ""))
            result.append(item)
        return result

    def installation_list(self, software_id: int | None = None,
                          license_id: int | None = None) -> list[dict]:
        """Установки для третьего блока: устройство, программа и лицензия.

        Фильтр по программе — все её лицензии на любых устройствах;
        фильтр по лицензии — устройства выбранной лицензии. Без фильтра — все.
        """
        sql = (
            "SELECT ld.license_device_id, ld.license_id, ld.device_type,"
            " ld.inventory_no, ld.assigned_at, l.software_id, s.name AS software,"
            " s.vendor, l.license_key, l.seats, l.valid_until"
            " FROM license_devices ld"
            " JOIN licenses l ON l.license_id = ld.license_id"
            " JOIN software s ON s.software_id = l.software_id"
            " WHERE l.deleted = 0"
        )
        params: list = []
        if software_id is not None:
            sql += " AND l.software_id = ?"
            params.append(int(software_id))
        if license_id is not None:
            sql += " AND ld.license_id = ?"
            params.append(int(license_id))
        sql += " ORDER BY ld.inventory_no, ld.device_type, s.name, l.valid_until"
        result = []
        for row in self.db.query(sql, params):
            item = dict(row)
            item["expired"] = _is_expired(str(item.get("valid_until") or ""))
            result.append(item)
        return result

    def assignment_by_id(self, license_device_id: int) -> dict | None:
        """Установка по номеру привязки (для окна изменения)."""
        row = self.db.query_one(
            "SELECT license_device_id, license_id, device_type, inventory_no,"
            " assigned_at, created_by FROM license_devices"
            " WHERE license_device_id = ?",
            (int(license_device_id),),
        )
        return dict(row) if row else None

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


def _clean_seats(seats) -> int:
    """Число мест лицензии: целое и не меньше нуля."""
    try:
        value = int(seats)
    except (TypeError, ValueError) as exc:
        raise ValidationError("seats", "Число мест: нужно целое число") from exc
    if value < 0:
        raise ValidationError("seats", "Число мест не может быть отрицательным")
    return value


def _license_fields(license_key, seats, valid_until, purchase_date, notes):
    """Поля лицензии, приведённые к виду для записи в базу."""
    return (
        (license_key or "").strip()[:200] or None,
        _clean_seats(seats),
        _date_or_none(valid_until),
        _date_or_none(purchase_date),
        (notes or "").strip()[:500] or None,
    )


def _date_or_none(value: str) -> str | None:
    """Дата в виде ДД/ММ/ГГГГ (или ГГГГ-ММ-ДД) → ГГГГ-ММ-ДД или None."""
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValidationError(
        "date", f"Дата «{text}»: нужен вид ДД/ММ/ГГГГ"
    )


def display_date(value: str) -> str:
    """Дата срока для интерфейса: ГГГГ-ММ-ДД → ДД/ММ/ГГГГ."""
    text = str(value or "").strip()[:10]
    if not text:
        return ""
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return text


def _is_expired(value: str) -> bool:
    """Срок лицензии уже прошёл."""
    text = str(value or "").strip()[:10]
    if not text:
        return False
    return text < date.today().isoformat()


__all__ = ["LicenseService", "KINDS", "KIND_LABELS"]
