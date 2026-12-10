"""
Сквозной поиск по всем сущностям.

Один параметризованный запрос на сущность с LIKE и лимитом строк: 500+ РМ
и несколько тысяч единиц техники ищутся мгновенно. Результат — плоский
список словарей с полем entity, чтобы UI мог открыть карточку.
"""
from __future__ import annotations

import logging

from db.connection import Database
from repositories.links import LinkRepository
from repositories.user_equipment import UserEquipmentRepository

logger = logging.getLogger(__name__)

SEARCH_KINDS: tuple[tuple[str, str], ...] = (
    ("all", "Все"),
    ("workplaces", "Рабочие места"),
    ("users", "Пользователи"),
    ("computers", "Компьютеры"),
    ("laptops", "Ноутбуки"),
    ("printers", "Принтеры"),
    ("monitors", "Мониторы"),
    ("phones", "Телефоны"),
    ("placements", "Размещение техники"),
    ("assignments", "Выдача пользователям"),
)

SEARCH_COLUMNS: tuple[tuple[str, str], ...] = (
    ("kind", "Тип"),
    ("key", "Ключ"),
    ("title", "Наименование"),
    ("details", "Детали"),
)

# Поля техники для поиска: сущность → заголовок и список колонок.
DEVICE_SEARCH: dict[str, tuple[str, tuple[str, ...]]] = {
    "computers": (
        "ПК",
        ("inventory_no", "name", "model", "cpu", "os", "ip", "serial_no", "owner"),
    ),
    "laptops": (
        "Ноутбук",
        ("inventory_no", "name", "model", "cpu", "os", "ip", "serial_no", "owner"),
    ),
    "printers": (
        "Принтер",
        ("inventory_no", "name", "model", "host_name", "ip", "serial_no",
         "cartridge_model"),
    ),
    "monitors": (
        "Монитор",
        ("inventory_no", "name", "model", "serial_no", "owner"),
    ),
    "phones": (
        "Телефон",
        ("inventory_no", "model", "phone_number", "imei", "serial_no"),
    ),
}


class SearchService:
    """Поиск по актуальным данным и связям."""

    def __init__(self, database: Database):
        self.db = database
        self.links = LinkRepository(database)
        self.assignments = UserEquipmentRepository(database)

    def search(self, text: str, kind: str = "all", limit: int = 500) -> list[dict]:
        """Ищет подстроку во всех значимых полях выбранных сущностей."""
        query = (text or "").strip()
        if not query:
            return []
        like = f"%{query}%"
        results: list[dict] = []

        if kind in ("all", "workplaces"):
            results.extend(self._workplaces(like, limit))
        if kind in ("all", "users"):
            results.extend(self._users(like, limit))
        for entity, (label, fields) in DEVICE_SEARCH.items():
            if kind in ("all", entity):
                results.extend(self._devices(entity, label, fields, like, limit))
        if kind in ("all", "placements"):
            results.extend(self._placements(query, limit))
        if kind in ("all", "assignments"):
            results.extend(self._assignments(query, limit))

        logger.info("Поиск «%s» (%s): найдено %s", query, kind, len(results))
        return results[:limit]

    # --- частные выборки ---------------------------------------------
    def _workplaces(self, like: str, limit: int) -> list[dict]:
        rows = self.db.query(
            "SELECT w.code, w.location, w.user_login, w.status, u.fio,"
            " (SELECT GROUP_CONCAT(e.equipment_no, ', ')"
            "   FROM workplace_equipment e"
            "   WHERE e.workplace_code = w.code AND e.valid_to IS NULL) AS devices"
            " FROM workplaces w"
            " LEFT JOIN users u ON u.login = w.user_login AND u.valid_to IS NULL"
            " WHERE w.valid_to IS NULL AND (w.code LIKE ? OR w.location LIKE ?"
            "   OR w.user_login LIKE ? OR u.fio LIKE ? OR devices LIKE ?)"
            " ORDER BY w.code LIMIT ?",
            (like, like, like, like, like, int(limit)),
        )
        return [
            {
                "kind": "Рабочее место",
                "key": row["code"],
                "title": row["fio"] or row["user_login"] or "— ответственный не назначен —",
                "details": f"{row['location'] or '—'} · {row['devices'] or 'техника не размещена'}",
                "entity": "workplaces",
            }
            for row in rows
        ]

    def _users(self, like: str, limit: int) -> list[dict]:
        rows = self.db.query(
            "SELECT login, fio, position, department, phone, email"
            " FROM users WHERE valid_to IS NULL AND (login LIKE ? OR fio LIKE ?"
            "   OR position LIKE ? OR department LIKE ? OR phone LIKE ? OR email LIKE ?)"
            " ORDER BY login LIMIT ?",
            (like, like, like, like, like, like, int(limit)),
        )
        return [
            {
                "kind": "Пользователь",
                "key": row["login"],
                "title": row["fio"] or "— ФИО не указано —",
                "details": " · ".join(
                    part for part in (
                        row["position"], row["department"],
                        row["phone"], row["email"],
                    ) if part
                ) or "—",
                "entity": "users",
            }
            for row in rows
        ]

    def _devices(self, entity: str, label: str, fields: tuple[str, ...],
                 like: str, limit: int) -> list[dict]:
        conditions = " OR ".join(f"{name} LIKE ?" for name in fields)
        rows = self.db.query(
            f"SELECT * FROM {entity} WHERE valid_to IS NULL AND ({conditions})"
            " ORDER BY inventory_no LIMIT ?",
            tuple([like] * len(fields)) + (int(limit),),
        )
        result = []
        for row in rows:
            keys = set(row.keys())
            details = []
            if row["model"]:
                details.append(str(row["model"]))
            if "ip" in keys and row["ip"]:
                details.append(f"IP {row['ip']}")
            if "ram_gb" in keys and row["ram_gb"]:
                details.append(f"ОЗУ {row['ram_gb']} ГБ")
            if "disk_gb" in keys and row["disk_gb"]:
                details.append(f"диск {row['disk_gb']} ГБ")
            if "os" in keys and row["os"]:
                details.append(str(row["os"]))
            if "cartridge_model" in keys and row["cartridge_model"]:
                details.append(f"картридж {row['cartridge_model']}")
            if "diagonal" in keys and row["diagonal"]:
                details.append(f"{row['diagonal']}\"")
            if "serial_no" in keys and row["serial_no"]:
                details.append(f"S/N {row['serial_no']}")
            if "cabinet" in keys and row["cabinet"]:
                details.append(f"каб. {row['cabinet']}")
            if "phone_number" in keys and row["phone_number"]:
                details.append(str(row["phone_number"]))
            if "imei" in keys and row["imei"]:
                details.append(f"IMEI {row['imei']}")
            result.append({
                "kind": label,
                "key": row["inventory_no"],
                "title": row["model"] or "— модель не указана —",
                "details": " · ".join(details) or "—",
                "entity": entity,
            })
        return result

    def _placements(self, query: str, limit: int) -> list[dict]:
        rows = self.links.list_active(search=query, limit=limit)
        return [
            {
                "kind": "Размещение",
                "key": row["workplace_code"],
                "title": f"{row['equipment_type']}: {row['equipment_no']}",
                "details": f"{row['location'] or '—'} · {row['user_fio'] or '—'}",
                "entity": "placements",
                "row_id": row["row_id"],
            }
            for row in rows
        ]

    def _assignments(self, query: str, limit: int) -> list[dict]:
        rows = self.assignments.list_active(search=query, limit=limit)
        return [
            {
                "kind": "Выдача",
                "key": row["equipment_no"],
                "title": f"{row['equipment_type']}: {row['equipment_no']}",
                "details": f"{row['user_login']} · {row['fio'] or '—'}",
                "entity": "assignments",
                "row_id": row["row_id"],
            }
            for row in rows
        ]
