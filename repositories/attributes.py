"""
Справочники атрибутов: одна общая таблица на атрибут.

Модель, серийный номер, кабинет и другие значения лежат в таблицах
`attr_<код>` (см. `db/attrs.py`). Таблица общая для всех типов сущностей:
модель ПК и модель принтера — значения одного справочника. Применимость
значения к типу сущности хранится в `attr_applies`, поэтому форма ПК
показывает только значения, применимые к ПК.

Класс повторяет прежний интерфейс AttributeValueRepository, поэтому формы,
фильтры и раздел «Значения» работают без правок.
"""
from __future__ import annotations

import logging

from db.attrs import (
    ATTRS,
    ENTITY_TYPE,
    applies_types,
    attr_table,
    code_for,
    current_values,
    entities_for,
    link_value,
    resolve_value,
    values_for,
)
from db.connection import Database
from repositories.audit import AuditRepository
from utils.errors import ValidationError
from utils.fields import FIELDS, field_map
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

__all__ = ["AttributeValueRepository"]


class AttributeValueRepository:
    """Чтение и правка общего справочника атрибута."""

    def __init__(self, database: Database):
        self.db = database

    # ------------------------------------------------------------------ #
    #  Служебное
    # ------------------------------------------------------------------ #
    def _code(self, entity: str, field: str) -> str:
        """Код атрибута для поля сущности."""
        code = code_for(str(entity), str(field))
        if not code:
            raise ValidationError(
                "field", f"У поля {entity}.{field} нет общего справочника"
            )
        return code

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def list_values(self, entity: str, field: str) -> list[str]:
        """Значения атрибута, применимые к типу сущности."""
        try:
            code = self._code(entity, field)
            entity_type = ENTITY_TYPE.get(str(entity), "")
            return values_for(self.db.connection(), code, entity_type)
        except Exception as exc:  # noqa: BLE001 - справочник не должен ломать форму
            logger.warning("Справочник %s.%s не прочитан: %s", entity, field, exc)
            return []

    def list_all(self) -> list[dict]:
        """Все актуальные значения всех атрибутов."""
        result: list[dict] = []
        conn = self.db.connection()
        for code, title in ATTRS.items():
            entities = entities_for(code)
            entity = entities[0] if entities else ""
            field = ""
            if entity:
                mapping = {value: key for key, value in
                           _field_map(entity).items()}
                field = mapping.get(code, "")
            for attr_id, value in current_values(conn, code):
                result.append(
                    {
                        "value_id": attr_id,
                        "code": code,
                        "title": title,
                        "entity": entity,
                        "field": field,
                        "value": value,
                        "table": attr_table(code),
                        "applies": applies_types(conn, code, attr_id),
                    }
                )
        return result

    def registry(self) -> list[dict]:
        """Справочники атрибутов: таблица и подпись."""
        return [
            {
                "dict_id": index,
                "entity": (entities_for(code) or [""])[0],
                "field": code,
                "table_name": attr_table(code),
                "title": title,
            }
            for index, (code, title) in enumerate(ATTRS.items(), start=1)
        ]

    def get(self, value_id: int) -> dict | None:
        """Значение по номеру записи справочника."""
        for item in self.list_all():
            if int(item["value_id"]) == int(value_id):
                return item
        return None

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def add(self, entity: str, field: str, value: str, user: str = "") -> bool:
        """Добавляет значение. False — значение уже есть в справочнике."""
        code = self._code(entity, field)
        text = str(value or "").strip()
        if not text:
            raise ValidationError("value", "Значение не может быть пустым")
        entity_type = ENTITY_TYPE.get(str(entity), "")
        moment = now_utc()
        with self.db.transaction() as conn:
            exists = conn.execute(
                f"SELECT id FROM {attr_table(code)}"
                " WHERE value_text = ? AND valid_to IS NULL",
                (text,),
            ).fetchone()
            attr_id = resolve_value(conn, code, text, entity_type, user, moment)
            if exists is None:
                AuditRepository.write(
                    conn,
                    attr_table(code),
                    code,
                    "CREATE",
                    moment,
                    user,
                    {"value": [None, text]},
                )
        return exists is None

    def rename(self, old: str, new: str, entity: str, field: str,
               user: str = "") -> bool:
        """Переименовывает значение: старая версия закрывается, новая — текущая."""
        code = self._code(entity, field)
        text_old = str(old or "").strip()
        text_new = str(new or "").strip()
        if not text_new:
            raise ValidationError("value", "Значение не может быть пустым")
        if text_old == text_new:
            return False
        table = attr_table(code)
        moment = now_utc()
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT id FROM {table} WHERE value_text = ? AND valid_to IS NULL",
                (text_old,),
            ).fetchone()
            if row is None:
                return False
            attr_id = int(row[0])
            types = applies_types(conn, code, attr_id)
            conn.execute(
                f"UPDATE {table} SET valid_to = ? WHERE id = ?", (moment, attr_id)
            )
            conn.execute(
                "DELETE FROM attr_applies WHERE attr_table = ? AND attr_id = ?",
                (table, attr_id),
            )
            new_id = resolve_value(conn, code, text_new, "", user, moment)
            for entity_type in types:
                link_value(conn, code, new_id, entity_type)
            AuditRepository.write(
                conn, table, code, "UPDATE", moment, user,
                {"value": [text_old, text_new]},
            )
        logger.info("Справочник %s: %s → %s", code, text_old, text_new)
        return True

    def delete(self, entity: str, field: str, value: str, user: str = "") -> bool:
        """Закрывает версию значения: запись остаётся в истории."""
        code = self._code(entity, field)
        text = str(value or "").strip()
        table = attr_table(code)
        moment = now_utc()
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT id FROM {table} WHERE value_text = ? AND valid_to IS NULL",
                (text,),
            ).fetchone()
            if row is None:
                return False
            attr_id = int(row[0])
            conn.execute(
                f"UPDATE {table} SET valid_to = ? WHERE id = ?", (moment, attr_id)
            )
            conn.execute(
                "DELETE FROM attr_applies WHERE attr_table = ? AND attr_id = ?",
                (table, attr_id),
            )
            AuditRepository.write(
                conn, table, code, "DELETE", moment, user,
                {"value": [text, None]},
            )
        return True


def _field_map(entity: str) -> dict[str, str]:
    """Поле сущности → код атрибута (только известные поля)."""
    from db.attrs import FIELD_ATTRS

    known = field_map(entity) if entity in FIELDS else {}
    return {
        field: code
        for field, code in FIELD_ATTRS.get(entity, {}).items()
        if field in known
    }
