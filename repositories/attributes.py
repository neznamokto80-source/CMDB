"""
Справочник значений атрибутов.

Кнопка «…» у поля формы показывает значения, которые уже введены в записях,
и позволяет добавить новое. Добавленное значение хранится здесь, чтобы
появиться в выпадающем списке, даже когда ни одна запись его ещё не
использует. Пара «сущность — поле» отделяет, например, модель ПК от модели
принтера.
"""
from __future__ import annotations

import logging

from db.connection import Database
from repositories.audit import AuditRepository
from utils.errors import ValidationError
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

__all__ = ["AttributeValueRepository"]


class AttributeValueRepository:
    """Чтение и добавление значений атрибутов."""

    def __init__(self, database: Database):
        self.db = database

    def list_values(self, entity: str, field: str) -> list[str]:
        """Значения поля, добавленные в справочник, по алфавиту."""
        rows = self.db.query(
            "SELECT value FROM attribute_values WHERE entity = ? AND field = ?"
            " ORDER BY value",
            (str(entity), str(field)),
        )
        return [str(row[0]) for row in rows]

    def list_all(self) -> list[dict]:
        """Все значения справочника: сущность, поле, значение."""
        rows = self.db.query(
            "SELECT value_id, entity, field, value FROM attribute_values"
            " ORDER BY entity, field, value"
        )
        return [dict(row) for row in rows]

    def get(self, value_id: int) -> dict | None:
        """Значение по номеру."""
        row = self.db.query_one(
            "SELECT value_id, entity, field, value FROM attribute_values"
            " WHERE value_id = ?",
            (int(value_id),),
        )
        return dict(row) if row else None

    def rename(self, old: str, new: str, entity: str, field: str,
               user: str = "") -> bool:
        """Переименовывает значение в справочнике."""
        text_old = str(old or "").strip()
        text_new = str(new or "").strip()
        if not text_new:
            raise ValidationError("value", "Значение не может быть пустым")
        moment = now_utc()
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE attribute_values SET value = ?"
                " WHERE entity = ? AND field = ? AND value = ?",
                (text_new, str(entity), str(field), text_old),
            )
            changed = cursor.rowcount > 0
            if changed:
                AuditRepository.write(
                    conn,
                    "attribute_values",
                    f"{entity}.{field}",
                    "UPDATE",
                    moment,
                    user,
                    {"value": [text_old, text_new]},
                )
        return changed

    def delete(self, entity: str, field: str, value: str, user: str = "") -> bool:
        """Удаляет значение из справочника."""
        moment = now_utc()
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM attribute_values"
                " WHERE entity = ? AND field = ? AND value = ?",
                (str(entity), str(field), str(value or "").strip()),
            )
            removed = cursor.rowcount > 0
            if removed:
                AuditRepository.write(
                    conn,
                    "attribute_values",
                    f"{entity}.{field}",
                    "DELETE",
                    moment,
                    user,
                    {"value": [value, None]},
                )
        return removed

    def add(self, entity: str, field: str, value: str, user: str = "") -> bool:
        """Добавляет значение. False — значение уже есть в справочнике."""
        text = str(value or "").strip()
        if not text:
            raise ValidationError("value", "Значение не может быть пустым")
        moment = now_utc()
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO attribute_values"
                "(entity, field, value, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (str(entity), str(field), text, user, moment),
            )
            added = cursor.rowcount > 0
            if added:
                AuditRepository.write(
                    conn,
                    "attribute_values",
                    f"{entity}.{field}",
                    "CREATE",
                    moment,
                    user,
                    {"value": [None, text]},
                )
        if added:
            logger.info(
                "Справочник значений: добавлено %s.%s = %s", entity, field, text
            )
        return added
