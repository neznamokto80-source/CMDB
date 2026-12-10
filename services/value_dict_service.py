"""
Справочник значений атрибутов: кабинеты, КЕ, модели и прочее.

Значения хранятся в `attribute_values` и уже подсказываются в формах.
Здесь их можно переименовать сразу во всех записях и удалить неиспользуемые.
"""
from __future__ import annotations

import logging

from repositories.attributes import AttributeValueRepository
from utils.fields import FIELDS, field_map

logger = logging.getLogger(__name__)


class ValueDictService:
    """Правка справочника значений."""

    def __init__(self, services):
        self.services = services
        self.repo = AttributeValueRepository(services.database)

    def items(self) -> list[dict]:
        """Значения с числом актуальных записей."""
        result: list[dict] = []
        for row in self.repo.list_all():
            entity = str(row["entity"])
            field = str(row["field"])
            if entity not in FIELDS or field not in field_map(entity):
                continue
            service = self.services.entity_service(entity)
            rows = service.list_current("", "", None)
            value = str(row["value"])
            total = sum(1 for item in rows if str(item.get(field) or "") == value)
            result.append(
                {
                    "value_id": int(row["value_id"]),
                    "entity": entity,
                    "field": field,
                    "value": value,
                    "total": total,
                }
            )
        return result

    def rename(self, entity: str, field: str, old: str, new: str) -> int:
        """Переименовывает значение в справочнике и во всех актуальных записях."""
        text_new = str(new or "").strip()
        service = self.services.entity_service(entity)
        keys = [
            str(row[service.repo.key_field])
            for row in service.list_current("", "", None)
            if str(row.get(field) or "") == old
        ]
        updated = 0
        for key in keys:
            try:
                service.update(key, {field: text_new}, self.services.user)
            except Exception:  # noqa: BLE001 - одна запись не должна рушить переименование
                logger.warning("Не удалось переименовать значение в %s %s", entity, key)
                continue
            updated += 1
        self.repo.rename(old, text_new, entity, field, self.services.user)
        return updated

    def delete(self, entity: str, field: str, value: str) -> bool:
        """Удаляет неиспользуемое значение."""
        service = self.services.entity_service(entity)
        used = any(
            str(row.get(field) or "") == value
            for row in service.list_current("", "", None)
        )
        if used:
            return False
        return self.repo.delete(entity, field, value, self.services.user)


__all__ = ["ValueDictService"]
