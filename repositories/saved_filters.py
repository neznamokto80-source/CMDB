"""Сохранённые условия поиска: у каждого пользователя свои.

Набор условий хранится в таблице `saved_filters` вместе с логином. Поэтому
при смене пользователя видны только его наборы.
"""
from __future__ import annotations

import json
import logging

from db.connection import Database
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

__all__ = ["SavedFilterRepository"]


class SavedFilterRepository:
    """Чтение, сохранение и удаление именованных условий поиска."""

    def __init__(self, database: Database):
        self.db = database

    def list(self, entity: str, login: str) -> list[dict]:
        """Сохранённые условия раздела для пользователя."""
        if not entity or not login:
            return []
        result: list[dict] = []
        for row in self.db.query(
            "SELECT name, values_json FROM saved_filters"
            " WHERE entity = ? AND login = ? ORDER BY name",
            (entity, login),
        ):
            try:
                values = json.loads(row["values_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if isinstance(values, dict):
                result.append({"name": str(row["name"]), "values": values})
        return result

    def save(self, entity: str, login: str, name: str,
             values: dict) -> None:
        """Сохраняет условия под именем; одноимённый набор заменяется."""
        title = str(name or "").strip()
        if not entity or not login or not title:
            return
        clean = {
            str(key): str(value)
            for key, value in (values or {}).items()
            if str(value or "").strip()
        }
        payload = json.dumps(clean, ensure_ascii=False)
        moment = now_utc()
        # Переносимый вариант upsert: UPDATE, а если строки нет — INSERT.
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE saved_filters SET values_json = ?, updated_at = ?"
                " WHERE entity = ? AND login = ? AND name = ?",
                (payload, moment, entity, login, title),
            )
            if not cursor.rowcount:
                conn.execute(
                    "INSERT INTO saved_filters(entity, login, name, values_json,"
                    " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (entity, login, title, payload, moment, moment),
                )

    def delete(self, entity: str, login: str, name: str) -> None:
        """Удаляет набор условий."""
        if not entity or not login or not name:
            return
        self.db.execute(
            "DELETE FROM saved_filters"
            " WHERE entity = ? AND login = ? AND name = ?",
            (entity, login, str(name).strip()),
        )
