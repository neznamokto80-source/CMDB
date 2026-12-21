"""
Журнал действий (audit_log).

История значений живёт в самих версионных таблицах, а audit_log отвечает на
вопрос «кто и когда что сделал» и хранит diff в JSON. Запись в журнал идёт
в той же транзакции, что и изменение данных.
"""
from __future__ import annotations

import logging
import sqlite3

from db.connection import Database
from utils.diff import diff_from_json

logger = logging.getLogger(__name__)


#: Виды техники в единой таблице ``devices`` и их коды ``device_type``.
DEVICE_AUDIT_TYPES = {
    "computers": "pc",
    "laptops": "laptop",
    "printers": "printer",
    "monitors": "monitor",
    "phones": "phone",
}


class AuditRepository:
    """Чтение и запись журнала действий."""

    table = "audit_log"

    def __init__(self, database: Database):
        self.db = database

    @staticmethod
    def write(
        conn: sqlite3.Connection,
        table_name: str,
        business_key: str,
        action: str,
        changed_at: str,
        changed_by: str,
        details: dict | None = None,
        device_id: int | None = None,
    ) -> None:
        """Пишет запись журнала в переданной транзакции.

        details: словарь {поле: [было, стало]} или None.
        device_id: ID техники; для записей техники находится по ключу.
        """
        import json

        payload = json.dumps(details, ensure_ascii=False) if details else None
        if device_id is None and (
            table_name == "devices" or table_name in DEVICE_AUDIT_TYPES
        ):
            try:
                row = conn.execute(
                    "SELECT device_id FROM devices WHERE inventory_no = ?",
                    (business_key,),
                ).fetchone()
                if row is not None:
                    device_id = int(row[0])
            except sqlite3.Error:
                device_id = None
        conn.execute(
            "INSERT INTO audit_log(table_name, business_key, action, changed_at,"
            " changed_by, details, device_id) VALUES (?,?,?,?,?,?,?)",
            (
                table_name, business_key, action, changed_at, changed_by,
                payload, device_id,
            ),
        )

    def list_recent(
        self,
        limit: int = 500,
        table_name: str = "",
        business_key: str = "",
        device_id: int | None = None,
    ) -> list[dict]:
        """Последние записи журнала (новые сверху)."""
        sql = "SELECT * FROM audit_log WHERE 1=1"
        params: list = []
        if device_id is not None:
            sql += (
                " AND (device_id = ? OR (device_id IS NULL AND business_key ="
                " (SELECT inventory_no FROM devices WHERE device_id = ?)))"
            )
            params.extend([int(device_id), int(device_id)])
        device_type = DEVICE_AUDIT_TYPES.get(table_name)
        if device_type is not None:
            # Записи всей техники пишутся под именем таблицы ``devices``,
            # а вид техники хранится в колонке ``device_type`` таблицы
            # ``devices``. Отбираем по реальному признаку вида, сохраняя
            # старые записи, где table_name равен имени вида (до нормализации).
            sql += (
                " AND (table_name = ? OR (table_name = 'devices'"
                " AND business_key IN (SELECT inventory_no FROM devices"
                " WHERE device_type = ?)))"
            )
            params.extend([table_name, device_type])
        elif table_name:
            sql += " AND table_name = ?"
            params.append(table_name)
        if business_key:
            sql += " AND business_key LIKE ?"
            params.append(f"%{business_key.strip()}%")
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))

        rows = self.db.query(sql, params)
        result = []
        for row in rows:
            item = dict(row)
            item["diff"] = diff_from_json(item.get("details"))
            result.append(item)
        return result

    def count(self) -> int:
        """Всего записей в журнале."""
        return int(self.db.scalar("SELECT COUNT(*) FROM audit_log", default=0))


def record_settings_change(database: Database, actor: str,
                           fields: list[str] | tuple[str, ...]) -> None:
    """Пишет в audit_log факт изменения настроек без значений полей."""
    from utils.timeutil import now_utc

    names = sorted({str(name) for name in fields if str(name)})
    if not names:
        return
    try:
        with database.transaction() as conn:
            AuditRepository.write(
                conn, "settings", "database", "UPDATE", now_utc(),
                str(actor or "system"), {"changed_fields": names},
            )
    except Exception:  # noqa: BLE001 - журнал не должен мешать сохранению
        logger.warning("Не удалось записать изменение настроек в audit_log")
