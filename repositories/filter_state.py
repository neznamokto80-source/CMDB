"""
Последние условия фильтра.

Программа и веб-версия запоминают условия поиска в таблице `filter_state`:
раздел плюс логин. При следующем входе в раздел условия возвращаются, а
кнопка «Сбросить» их стирает. Общая база — общая память: условия видны и в
программе, и в браузере.
"""
from __future__ import annotations

import json
import logging

from db.connection import Database
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)


class FilterStateRepository:
    """Чтение, запись и сброс условий фильтра по разделу и логину."""

    def __init__(self, database: Database):
        self.db = database

    def get(self, entity: str, login: str) -> dict[str, str]:
        """Условия, сохранённые в прошлый раз: {поле: значение}."""
        if not entity or not login:
            return {}
        row = self.db.query_one(
            "SELECT values_json FROM filter_state WHERE entity = ? AND login = ?",
            (entity, login),
        )
        if row is None:
            return {}
        try:
            data = json.loads(row["values_json"] or "{}")
        except (TypeError, ValueError):
            logger.warning("Условия фильтра %s/%s испорчены", entity, login)
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            str(name): str(value)
            for name, value in data.items()
            if str(value or "").strip()
        }

    def save(self, entity: str, login: str, values: dict) -> None:
        """Запоминает условия; пустой словарь стирает запись."""
        if not entity or not login:
            return
        clean = {
            str(name): str(value)
            for name, value in (values or {}).items()
            if str(value or "").strip()
        }
        if not clean:
            self.clear(entity, login)
            return
        payload = json.dumps(clean, ensure_ascii=False)
        moment = now_utc()
        # Переносимый вариант upsert: UPDATE, а если строки нет — INSERT.
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE filter_state SET values_json = ?, updated_at = ?"
                " WHERE entity = ? AND login = ?",
                (payload, moment, entity, login),
            )
            if not cursor.rowcount:
                conn.execute(
                    "INSERT INTO filter_state"
                    "(entity, login, values_json, updated_at)"
                    " VALUES (?, ?, ?, ?)",
                    (entity, login, payload, moment),
                )

    def clear(self, entity: str, login: str) -> None:
        """Стирает условия раздела."""
        if not entity or not login:
            return
        self.db.execute(
            "DELETE FROM filter_state WHERE entity = ? AND login = ?",
            (entity, login),
        )


__all__ = ["FilterStateRepository"]
