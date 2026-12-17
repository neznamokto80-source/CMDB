"""
Инвентаризация: сессия проверки и отметки по каждой единице техники.

Сессия — одна проверка. Область проверки задаёт, что попадает в список:
все РМ, один кабинет или одно рабочее место. Каждую единицу отмечают как
найденную, отсутствующую или лишнюю; протокол показывает расхождения.

Отметка не меняет реквизиты и не создаёт версий записи: инвентаризация
фиксирует факт, а исправления делаются потом обычной правкой.
"""
from __future__ import annotations

import logging

from db.connection import Database
from db.keys import device_id as key_device_id
from utils.errors import CmdbError
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

#: Результат проверки: значение и подпись.
RESULTS: tuple[tuple[str, str], ...] = (
    ("ok", "Найдено"),
    ("missing", "Не найдено"),
    ("extra", "Лишнее"),
)
RESULT_LABELS = dict(RESULTS)

#: Тип оборудования → таблица и подпись.
TABLES: dict[str, tuple[str, str]] = {
    "pc": ("computers", "ПК"),
    "laptop": ("laptops", "Ноутбук"),
    "printer": ("printers", "Принтер"),
    "monitor": ("monitors", "Монитор"),
    "phone": ("phones", "Телефон"),
}


class InventoryService:
    """Сессии инвентаризации и отметки проверки."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"

    # ------------------------------------------------------------------ #
    #  Сессии
    # ------------------------------------------------------------------ #
    def sessions(self, limit: int = 50) -> list[dict]:
        """Все сессии, новые сверху."""
        rows = self.db.query(
            "SELECT s.session_id, s.title, s.scope, s.started_at, s.closed_at,"
            " s.created_by,"
            " (SELECT COUNT(*) FROM inventory_checks c"
            "   WHERE c.session_id = s.session_id) AS checked"
            " FROM inventory_sessions s ORDER BY s.session_id DESC LIMIT ?",
            (int(limit),),
        )
        return [dict(row) for row in rows]

    def current(self) -> dict | None:
        """Последняя незакрытая сессия."""
        row = self.db.query_one(
            "SELECT session_id, title, scope, started_at, created_by"
            " FROM inventory_sessions WHERE closed_at IS NULL"
            " ORDER BY session_id DESC LIMIT 1"
        )
        return dict(row) if row else None

    def start(self, title: str, scope: str = "") -> int:
        """Открывает новую сессию проверки."""
        name = (title or "").strip()[:120] or "Инвентаризация"
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO inventory_sessions(title, scope, started_at, created_by)"
                " VALUES (?,?,?,?)",
                (name, (scope or "").strip()[:120], now_utc(), self.user),
            )
            session_id = int(cursor.lastrowid)
        logger.info("Начата инвентаризация %s: %s", session_id, name)
        return session_id

    def close(self, session_id: int) -> None:
        """Закрывает сессию."""
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE inventory_sessions SET closed_at = ?"
                " WHERE session_id = ? AND closed_at IS NULL",
                (now_utc(), int(session_id)),
            )
        logger.info("Инвентаризация %s закрыта", session_id)

    # ------------------------------------------------------------------ #
    #  Список к проверке
    # ------------------------------------------------------------------ #
    def _scope(self, scope: str) -> tuple[str, list]:
        """Условие SQL по области проверки."""
        text = (scope or "").strip()
        if not text:
            return "", []
        if text.lower().startswith("cabinet:"):
            return " AND x.cabinet = ?", [text.split(":", 1)[1].strip()]
        return " AND e.workplace_code = ?", [text.upper()]

    def expected(self, session_id: int) -> list[dict]:
        """Техника, которую надо найти при этой проверке, с отметками."""
        session = self.db.query_one(
            "SELECT session_id, scope, closed_at FROM inventory_sessions"
            " WHERE session_id = ?",
            (int(session_id),),
        )
        if session is None:
            raise CmdbError("Проверка не найдена")
        condition, params = self._scope(str(session["scope"] or ""))
        checked = {
            (str(row["equipment_type"]), str(row["equipment_no"])): dict(row)
            for row in self.db.query(
                "SELECT equipment_type, equipment_no, result, checked_at,"
                " checked_by, comment FROM inventory_checks WHERE session_id = ?",
                (int(session_id),),
            )
        }
        items: list[dict] = []
        for equipment_type, (table, label) in TABLES.items():
            rows = self.db.query(
                f"SELECT x.inventory_no, x.model, x.serial_no, x.cabinet, x.status,"
                " e.workplace_code, w.location"
                f" FROM {table} x"
                " LEFT JOIN workplace_equipment e"
                "   ON e.equipment_type = ? AND e.equipment_no = x.inventory_no"
                "  AND e.valid_to IS NULL"
                " LEFT JOIN workplaces w ON w.code = e.workplace_code"
                "  AND w.valid_to IS NULL"
                " WHERE x.valid_to IS NULL"
                "   AND x.status NOT IN ('written_off', 'deleted')"
                + condition
                + " ORDER BY x.inventory_no",
                [equipment_type, *params],
            )
            for row in rows:
                item = dict(row)
                mark = checked.get((equipment_type, str(item["inventory_no"])))
                item.update(
                    {
                        "equipment_type": equipment_type,
                        "type_label": label,
                        "checked": mark is not None,
                        "result": (mark or {}).get("result", ""),
                        "result_label": RESULT_LABELS.get(
                            str((mark or {}).get("result", "")), ""
                        ),
                        "checked_at": (mark or {}).get("checked_at", ""),
                        "checked_by": (mark or {}).get("checked_by", ""),
                    }
                )
                items.append(item)
        return items

    # ------------------------------------------------------------------ #
    #  Отметки
    # ------------------------------------------------------------------ #
    def mark(
        self,
        session_id: int,
        equipment_type: str,
        equipment_no: str,
        result: str = "ok",
        comment: str = "",
    ) -> str:
        """Ставит отметку проверки и возвращает её подпись."""
        if equipment_type not in TABLES:
            raise CmdbError("Неизвестный тип оборудования")
        result = str(result or "ok").strip().lower()
        if result not in RESULT_LABELS:
            raise CmdbError("Неизвестный результат проверки")
        number = (equipment_no or "").strip().upper()
        if not number:
            raise CmdbError("Не указан инвентарный номер")
        with self.db.transaction() as conn:
            target = key_device_id(conn, equipment_type, number)
            moment = now_utc()
            note = (comment or "").strip()[:200] or None
            cursor = conn.execute(
                "UPDATE inventory_checks_data SET result = ?, checked_at = ?,"
                " checked_by = ?, comment = ?"
                " WHERE session_id = ? AND device_id = ?",
                (result, moment, self.user, note, int(session_id), target),
            )
            if not cursor.rowcount:
                conn.execute(
                    "INSERT INTO inventory_checks_data"
                    "(session_id, device_id, workplace_id, result,"
                    " checked_at, checked_by, comment)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (
                        int(session_id),
                        target,
                        None,
                        result,
                        moment,
                        self.user,
                        note,
                    ),
                )
        return RESULT_LABELS[result]

    def unmark(self, session_id: int, equipment_type: str,
               equipment_no: str) -> bool:
        """Снимает отметку."""
        with self.db.transaction() as conn:
            target = key_device_id(
                conn, equipment_type, (equipment_no or "").strip().upper(),
                required=False,
            )
            if target is None:
                return False
            cursor = conn.execute(
                "DELETE FROM inventory_checks_data WHERE session_id = ?"
                " AND device_id = ?",
                (int(session_id), target),
            )
            return cursor.rowcount > 0

    def find_by_code(self, code: str) -> dict | None:
        """Находит устройство по номеру (наклейка или QR): без отметки."""
        number = (code or "").strip().upper()
        if not number:
            return None
        for equipment_type, (table, label) in TABLES.items():
            row = self.db.query_one(
                f"SELECT inventory_no, model, cabinet, status FROM {table}"
                " WHERE valid_to IS NULL AND UPPER(inventory_no) = ?",
                (number,),
            )
            if row is None:
                continue
            return {
                "equipment_type": equipment_type,
                "type_label": label,
                "equipment_no": str(row["inventory_no"]),
                "model": str(row["model"] or ""),
                "cabinet": str(row["cabinet"] or ""),
                "status": str(row["status"] or ""),
            }
        return None

    def mark_by_code(self, session_id: int, code: str,
                     result: str = "ok") -> dict | None:
        """Отмечает устройство по введённому или отсканированному номеру."""
        found = self.find_by_code(code)
        if found is None:
            return None
        self.mark(
            session_id, str(found["equipment_type"]),
            str(found["equipment_no"]), result,
        )
        return found

    def totals(self, session_id: int) -> dict:
        """Итоги проверки: найдено, не найдено, лишнее."""
        rows = self.db.query(
            "SELECT result, COUNT(*) AS total FROM inventory_checks"
            " WHERE session_id = ? GROUP BY result",
            (int(session_id),),
        )
        totals = {"ok": 0, "missing": 0, "extra": 0, "total": 0}
        for row in rows:
            key = str(row["result"])
            if key in totals:
                totals[key] = int(row["total"])
                totals["total"] += int(row["total"])
        return totals

    def checked_rows(self, session_id: int) -> list[dict]:
        """Отметки проверки для протокола."""
        rows = self.db.query(
            "SELECT equipment_type, equipment_no, workplace_code, result,"
            " checked_at, checked_by, comment FROM inventory_checks"
            " WHERE session_id = ? ORDER BY result, equipment_type, equipment_no",
            (int(session_id),),
        )
        result = []
        for row in rows:
            item = dict(row)
            item["type_label"] = TABLES.get(str(item["equipment_type"]), ("", ""))[1]
            item["result_label"] = RESULT_LABELS.get(str(item["result"]), "")
            result.append(item)
        return result


__all__ = ["RESULTS", "RESULT_LABELS", "InventoryService"]
