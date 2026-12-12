"""
Справочники значений атрибутов: своя таблица у каждого поля.

Раньше значения всех атрибутов лежали в одной таблице. Теперь у каждого
атрибута свой справочник: `dict_computers_model` для моделей ПК,
`dict_users_department` для подразделений и так далее. Реестр `dictionaries`
хранит, какая таблица относится к какому полю, — по нему интерфейс и код
находят нужный справочник.

Класс повторяет прежний интерфейс AttributeValueRepository, поэтому формы,
фильтры и раздел «Значения» работают без правок.
"""
from __future__ import annotations

import logging
import re

from db.connection import Database
from repositories.audit import AuditRepository
from utils.errors import ValidationError
from utils.fields import dictionary_table, field_map
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

__all__ = ["AttributeValueRepository"]

#: Имя таблицы-справочника: только латиница, цифры и подчёркивания.
_TABLE_PATTERN = re.compile(r"^dict_[a-z0-9_]+$")


class AttributeValueRepository:
    """Чтение и правка справочника конкретного атрибута."""

    def __init__(self, database: Database):
        self.db = database

    # ------------------------------------------------------------------ #
    #  Служебное
    # ------------------------------------------------------------------ #
    def _check(self, entity: str, field: str) -> str:
        """Проверяет поле и возвращает имя его таблицы-справочника."""
        fields = field_map(str(entity))
        if str(field) not in fields:
            raise ValidationError("field", f"Неизвестное поле: {entity}.{field}")
        table = dictionary_table(str(entity), str(field))
        if not _TABLE_PATTERN.match(table):
            raise ValidationError("field", f"Недопустимое имя справочника: {table}")
        return table

    def _ensure(self, conn, entity: str, field: str) -> str:
        """Создаёт таблицу справочника и запись реестра, если их ещё нет."""
        table = self._check(entity, field)
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {table} ("
            " value TEXT PRIMARY KEY,"
            " label TEXT,"
            " sort_order INTEGER NOT NULL DEFAULT 0,"
            " created_at TEXT NOT NULL,"
            " created_by TEXT NOT NULL DEFAULT '')"
        )
        moment = now_utc()
        conn.execute(
            "INSERT OR IGNORE INTO dictionaries"
            "(entity, field, table_name, title, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (str(entity), str(field), table, f"{field} ({entity})", moment),
        )
        return table

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def list_values(self, entity: str, field: str) -> list[str]:
        """Значения справочника поля, по порядку и алфавиту."""
        try:
            self._check(entity, field)
            # Таблицу создаём на месте: справочник может появиться позже,
            # чем поле, например при обновлении со старой базы.
            with self.db.transaction() as conn:
                table = self._ensure(conn, entity, field)
            rows = self.db.query(
                f"SELECT value FROM {table} ORDER BY sort_order, value"
            )
        except Exception as exc:  # noqa: BLE001 - справочник не должен ломать форму
            logger.warning("Справочник %s.%s не прочитан: %s", entity, field, exc)
            return []
        return [str(row[0]) for row in rows]

    def list_all(self) -> list[dict]:
        """Все значения всех справочников: сущность, поле, значение."""
        result: list[dict] = []
        for item in self.registry():
            entity = str(item["entity"])
            field = str(item["field"])
            table = str(item["table_name"])
            if not _TABLE_PATTERN.match(table):
                continue
            try:
                rows = self.db.query(
                    f"SELECT value, created_at FROM {table}"
                    " ORDER BY sort_order, value"
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Справочник %s не прочитан: %s", table, exc)
                continue
            for row in rows:
                result.append(
                    {
                        "value_id": int(item["dict_id"]),
                        "entity": entity,
                        "field": field,
                        "value": str(row["value"]),
                        "table": table,
                        "created_at": str(row["created_at"]),
                    }
                )
        return result

    def registry(self) -> list[dict]:
        """Все справочники: какая таблица относится к какому полю."""
        try:
            rows = self.db.query(
                "SELECT dict_id, entity, field, table_name, title"
                " FROM dictionaries ORDER BY entity, field"
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Реестр справочников не прочитан: %s", exc)
            return []
        return [dict(row) for row in rows]

    def get(self, value_id: int) -> dict | None:
        """Справочник по номеру записи реестра."""
        row = self.db.query_one(
            "SELECT dict_id AS value_id, entity, field, table_name"
            " FROM dictionaries WHERE dict_id = ?",
            (int(value_id),),
        )
        return dict(row) if row else None

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def add(self, entity: str, field: str, value: str, user: str = "") -> bool:
        """Добавляет значение. False — значение уже есть в справочнике."""
        text = str(value or "").strip()
        if not text:
            raise ValidationError("value", "Значение не может быть пустым")
        moment = now_utc()
        with self.db.transaction() as conn:
            table = self._ensure(conn, entity, field)
            cursor = conn.execute(
                f"INSERT OR IGNORE INTO {table}"
                "(value, label, sort_order, created_at, created_by)"
                " VALUES (?, ?, 0, ?, ?)",
                (text, text, moment, user),
            )
            added = cursor.rowcount > 0
            if added:
                AuditRepository.write(
                    conn,
                    table,
                    f"{entity}.{field}",
                    "CREATE",
                    moment,
                    user,
                    {"value": [None, text]},
                )
        if added:
            logger.info("Справочник %s.%s: добавлено %s", entity, field, text)
        return added

    def rename(self, old: str, new: str, entity: str, field: str,
               user: str = "") -> bool:
        """Переименовывает значение в справочнике поля."""
        text_old = str(old or "").strip()
        text_new = str(new or "").strip()
        if not text_new:
            raise ValidationError("value", "Значение не может быть пустым")
        moment = now_utc()
        with self.db.transaction() as conn:
            table = self._ensure(conn, entity, field)
            cursor = conn.execute(
                f"UPDATE {table} SET value = ?, label = ? WHERE value = ?",
                (text_new, text_new, text_old),
            )
            changed = cursor.rowcount > 0
            if changed:
                AuditRepository.write(
                    conn,
                    table,
                    f"{entity}.{field}",
                    "UPDATE",
                    moment,
                    user,
                    {"value": [text_old, text_new]},
                )
        return changed

    def delete(self, entity: str, field: str, value: str, user: str = "") -> bool:
        """Удаляет значение из справочника поля."""
        moment = now_utc()
        with self.db.transaction() as conn:
            table = self._ensure(conn, entity, field)
            cursor = conn.execute(
                f"DELETE FROM {table} WHERE value = ?",
                (str(value or "").strip(),),
            )
            removed = cursor.rowcount > 0
            if removed:
                AuditRepository.write(
                    conn,
                    table,
                    f"{entity}.{field}",
                    "DELETE",
                    moment,
                    user,
                    {"value": [value, None]},
                )
        return removed
