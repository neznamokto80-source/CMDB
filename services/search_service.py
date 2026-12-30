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
        ("inventory_no", "name", "model", "cpu", "os", "ip", "mac",
         "serial_no", "owner"),
    ),
    "laptops": (
        "Ноутбук",
        ("inventory_no", "name", "model", "cpu", "os", "ip", "mac",
         "serial_no", "owner"),
    ),
    "printers": (
        "Принтер",
        ("inventory_no", "name", "model", "host_name", "ip", "mac",
         "serial_no", "cartridge_model"),
    ),
    "monitors": (
        "Монитор",
        ("inventory_no", "name", "model", "mac", "serial_no", "owner"),
    ),
    "phones": (
        "Телефон",
        ("inventory_no", "model", "phone_number", "imei", "mac", "serial_no"),
    ),
}


class SearchService:
    """Поиск по актуальным данным и связям."""

    def __init__(self, database: Database):
        self.db = database
        self.links = LinkRepository(database)
        self.assignments = UserEquipmentRepository(database)

    def search(self, text: str, kind: str = "all", limit: int = 500) -> list[dict]:
        """Ищет подстроку без учёта регистра во всех полях раздела.

        Пустой запрос — показываются все записи выбранного раздела (или всех
        разделов, если выбран «Все»).
        """
        query = (text or "").strip()
        like = f"%{query.casefold()}%" if query else None
        # MAC-адрес ищется в любом виде: с двоеточиями, дефисами или без них.
        mac_like = None
        if query and all(ch in "0123456789abcdefABCDEF:-" for ch in query) \
                and any(ch.isdigit() or ch.lower() in "abcdef" for ch in query):
            compact = query.replace(":", "").replace("-", "")
            if compact:
                mac_like = f"%{compact.casefold()}%"
        results: list[dict] = []

        if kind in ("all", "workplaces"):
            results.extend(self._workplaces(like, limit))
        if kind in ("all", "users"):
            results.extend(self._users(like, limit))
        for entity, (label, fields) in DEVICE_SEARCH.items():
            if kind in ("all", entity):
                results.extend(
                    self._devices(entity, label, fields, like, limit, mac_like)
                )
        if kind in ("all", "placements"):
            results.extend(self._placements(like, limit))
        if kind in ("all", "assignments"):
            results.extend(self._assignments(like, limit))

        logger.info("Поиск «%s» (%s): найдено %s", query, kind, len(results))
        return results[:limit]

    # --- частные выборки ---------------------------------------------
    def _workplaces(self, like: str | None, limit: int) -> list[dict]:
        # Подзапрос в обёртке: псевдоним devices нельзя использовать в WHERE
        # (PostgreSQL и MSSQL требуют здесь имя колонки или выражение).
        sql = (
            "SELECT * FROM (SELECT w.code, w.location, w.user_login, w.status, u.fio,"
            " (SELECT GROUP_CONCAT(e.equipment_no, ', ')"
            "   FROM workplace_equipment e"
            "   WHERE e.workplace_code = w.code AND e.valid_to IS NULL) AS devices,"
            " w.valid_to, w.is_draft"
            " FROM workplaces w"
            " LEFT JOIN users u ON u.login = w.user_login AND u.valid_to IS NULL"
            ") AS w_all"
            " WHERE w_all.valid_to IS NULL AND IFNULL(w_all.is_draft, 0) = 0"
        )
        params: list = []
        if like is not None:
            sql += (
                " AND (cf(w_all.code) LIKE ? OR cf(w_all.location) LIKE ?"
                " OR cf(w_all.user_login) LIKE ? OR cf(w_all.fio) LIKE ?"
                " OR cf(w_all.devices) LIKE ?)"
            )
            params.extend([like] * 5)
        sql += " ORDER BY w_all.code LIMIT ?"
        params.append(int(limit))
        rows = self.db.query(sql, params)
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

    def _users(self, like: str | None, limit: int) -> list[dict]:
        sql = (
            "SELECT login, fio, position, department, phone, email"
            " FROM users WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 0"
        )
        params: list = []
        if like is not None:
            sql += (
                " AND (cf(login) LIKE ? OR cf(fio) LIKE ?"
                " OR cf(position) LIKE ? OR cf(department) LIKE ?"
                " OR cf(phone) LIKE ? OR cf(email) LIKE ?)"
            )
            params.extend([like] * 6)
        sql += " ORDER BY login LIMIT ?"
        params.append(int(limit))
        rows = self.db.query(sql, params)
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
                 like: str | None, limit: int,
                 mac_like: str | None = None) -> list[dict]:
        sql = (
            f"SELECT * FROM {entity} WHERE valid_to IS NULL"
            " AND IFNULL(is_draft, 0) = 0"
        )
        params: list = []
        if like is not None:
            conditions = " OR ".join(
                f"cf({name}) LIKE ?" for name in fields
            )
            params.extend([like] * len(fields))
            if mac_like and "mac" in fields:
                conditions += (
                    " OR REPLACE(REPLACE(cf(mac), ':', ''), '-', '') LIKE ?"
                )
                params.append(mac_like)
            sql += f" AND ({conditions})"
        sql += " ORDER BY inventory_no LIMIT ?"
        params.append(int(limit))
        rows = self.db.query(sql, params)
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
            if "mac" in keys and row["mac"]:
                details.append(f"MAC {row['mac']}")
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

    def _placements(self, query: str | None, limit: int) -> list[dict]:
        rows = self.links.list_active(
            search="" if query is None else str(query), limit=limit
        )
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

    def _assignments(self, query: str | None, limit: int) -> list[dict]:
        rows = self.assignments.list_active(
            search="" if query is None else str(query), limit=limit
        )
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
