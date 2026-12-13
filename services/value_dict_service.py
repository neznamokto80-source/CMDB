"""
Справочник значений атрибутов: модели, кабинеты, КЕ и прочее.

Значения лежат в общих таблицах `attr_<код>` — одна таблица на атрибут для
всех типов сущностей. Здесь значение можно переименовать сразу во всех
записях и удалить, если его никто не использует.
"""
from __future__ import annotations

import logging

from db.attrs import (
    ATTRS,
    FIELD_ATTRS,
    attr_table,
    current_values,
    entities_for,
)
from repositories.attributes import AttributeValueRepository
from utils.fields import ENTITY_LABELS, ENTITY_LABELS_PLURAL, FIELDS, field_map

logger = logging.getLogger(__name__)


class ValueDictService:
    """Правка справочников атрибутов."""

    def __init__(self, services):
        self.services = services
        self.repo = AttributeValueRepository(services.database)

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def _fields(self, code: str) -> list[tuple[str, str]]:
        """Пары (сущность, поле), которые используют атрибут."""
        pairs: list[tuple[str, str]] = []
        for entity in entities_for(code):
            for field, field_code in FIELD_ATTRS.get(entity, {}).items():
                if field_code == code and entity in FIELDS:
                    pairs.append((entity, field))
        return pairs

    def _usage(self, code: str, value: str) -> int:
        """Сколько актуальных записей используют значение."""
        total = 0
        for entity, field in self._fields(code):
            table = self.services.database.scalar(
                f"SELECT COUNT(*) FROM {entity}"
                f" WHERE {field} = ? AND valid_to IS NULL",
                (value,),
                default=0,
            )
            total += int(table or 0)
        return total

    def _applies_text(self, types: list[str]) -> str:
        """Подписи типов сущностей для колонки «Применимо к»."""
        labels = {
            "pc": "ПК",
            "laptop": "Ноутбуки",
            "printer": "Принтеры",
            "monitor": "Мониторы",
            "phone": "Телефоны",
            "user": "Пользователи",
            "workplace": "Рабочие места",
        }
        return ", ".join(labels.get(code, code) for code in types)

    def values(self, code: str) -> list[str]:
        """Все актуальные значения атрибута: для выпадающих списков.

        Фильтра по типу сущности нет: кабинет один для ПК и для РМ.
        """
        conn = self.services.database.connection()
        return [value for _attr_id, value in current_values(conn, code)]

    def items(self) -> list[dict]:
        """Значения всех атрибутов с числом записей и применимостью."""
        result: list[dict] = []
        for row in self.repo.list_all():
            code = str(row["code"])
            value = str(row["value"])
            result.append(
                {
                    "value_id": int(row["value_id"]),
                    "code": code,
                    "title": ATTRS.get(code, code),
                    "value": value,
                    "total": self._usage(code, value),
                    "applies": list(row.get("applies") or []),
                    "applies_text": self._applies_text(list(row.get("applies") or [])),
                    "entity": str(row.get("entity") or ""),
                    "field": str(row.get("field") or ""),
                }
            )
        return result

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def rename_code(self, code: str, old: str, new: str) -> int:
        """Переименовывает значение атрибута во всех записях всех сущностей."""
        text_new = str(new or "").strip()
        if not text_new or text_new == old:
            return 0
        updated = 0
        for entity, field in self._fields(code):
            service = self.services.entity_service(entity)
            keys = [
                str(row[service.repo.key_field])
                for row in service.list_current("", "", None)
                if str(row.get(field) or "") == old
            ]
            for key in keys:
                try:
                    service.update(key, {field: text_new}, self.services.user)
                except Exception:  # noqa: BLE001 - одна запись не должна рушить переименование
                    logger.warning(
                        "Не удалось переименовать значение в %s %s", entity, key
                    )
                    continue
                updated += 1
        entity, field = (self._fields(code) or [("", "")])[0]
        self.repo.rename(old, text_new, entity, field, self.services.user)
        return updated

    def rename(self, entity: str, field: str, old: str, new: str) -> int:
        """Переименование по сущности и полю (совместимость с прежним вызовом)."""
        from db.attrs import code_for

        code = code_for(entity, field)
        if not code:
            return 0
        return self.rename_code(code, old, new)

    def delete_code(self, code: str, value: str) -> bool:
        """Удаляет значение, если его не использует ни одна запись."""
        if self._usage(code, value):
            return False
        entity, field = (self._fields(code) or [("", "")])[0]
        return self.repo.delete(entity, field, value, self.services.user)

    def delete(self, entity: str, field: str, value: str) -> bool:
        """Удаление по сущности и полю (совместимость с прежним вызовом)."""
        from db.attrs import code_for

        code = code_for(entity, field)
        if not code:
            return False
        return self.delete_code(code, value)


__all__ = ["ValueDictService"]
