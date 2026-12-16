"""
Справочник значений атрибутов: модели, кабинеты, КЕ и прочее.

Значения лежат в общих таблицах `attr_<код>` — одна таблица на атрибут для
всех типов сущностей. Здесь значение можно переименовать сразу во всех
записях и удалить, если его никто не использует.
"""
from __future__ import annotations

import logging

from db.attrs import (
    ATTR_EXTRA_COLUMNS,
    ATTRS,
    DICT_TITLES,
    ENTITY_TYPE,
    FIELD_ATTRS,
    attr_column,
    attr_table,
    current_values,
    entities_for,
)
from repositories.attributes import AttributeValueRepository
from utils.errors import AccessDeniedError
from utils.fields import ENTITY_LABELS, ENTITY_LABELS_PLURAL, FIELDS, field_map

logger = logging.getLogger(__name__)


class ValueDictService:
    """Правка справочников атрибутов."""

    def __init__(self, services):
        self.services = services
        self.repo = AttributeValueRepository(services.database)

    def _require_admin(self) -> None:
        """Правка справочников доступна только администратору."""
        if not bool(getattr(self.services, "can_admin", True)):
            raise AccessDeniedError(
                "Недостаточно прав: справочники меняет только администратор"
            )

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

    def _usage_id(self, code: str, attr_id: int) -> int:
        """Сколько актуальных записей ссылаются на номер значения."""
        total = 0
        for entity, field in self._fields(code):
            if entity == "workplaces":
                table, extra = "workplaces_data", ""
            elif entity == "users":
                table, extra = "users_data", ""
            else:
                table = "devices_data"
                extra = f" AND device_type = '{ENTITY_TYPE.get(entity, '')}'"
            column = f"{field}_attr_id"
            count = self.services.database.scalar(
                f"SELECT COUNT(*) FROM {table}"
                f" WHERE {column} = ? AND valid_to IS NULL" + extra,
                (int(attr_id),),
                default=0,
            )
            total += int(count or 0)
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

    def title(self, code: str) -> str:
        """Название справочника для меню."""
        return DICT_TITLES.get(code, ATTRS.get(code, code))

    def default_applies(self, code: str) -> list[str]:
        """Типы сущностей, к которым по умолчанию применяется атрибут."""
        types: list[str] = []
        for entity in entities_for(code):
            entity_type = ENTITY_TYPE.get(entity)
            if entity_type and entity_type not in types:
                types.append(entity_type)
        return types

    def items_by_code(self, code: str) -> list[dict]:
        """Значения одного справочника с числом записей и применимостью."""
        result: list[dict] = []
        for row in self.repo.items_by_code(code):
            applies = list(row.get("applies") or [])
            result.append(
                {
                    "value_id": int(row["value_id"]),
                    "code": code,
                    "title": ATTRS.get(code, code),
                    "value": str(row["value"]),
                    "total": self._usage_id(code, int(row["value_id"])),
                    "applies": applies,
                    "applies_text": self._applies_text(applies),
                    **{
                        name: str(row.get(name) or "")
                        for name in ATTR_EXTRA_COLUMNS
                    },
                }
            )
        return result

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def add_code(self, code: str, value: str,
                 applies: list[str] | None = None,
                 details: dict | None = None) -> tuple[int, bool]:
        """Добавляет значение в справочник атрибута."""
        self._require_admin()
        if applies is None:
            applies = self.default_applies(code)
        return self.repo.add_code(
            code, value, applies, self.services.user, details=details
        )

    def update_code(self, code: str, attr_id: int, value: str,
                    applies: list[str] | None = None,
                    details: dict | None = None) -> bool:
        """Меняет значение справочника, его применимость и доп. поля."""
        self._require_admin()
        return self.repo.update_code(
            code, int(attr_id), value, applies, self.services.user,
            details=details,
        )

    def delete_code_by_id(self, code: str, attr_id: int) -> bool:
        """Удаляет значение из справочника (мягкое удаление)."""
        self._require_admin()
        return self.repo.delete_code_by_id(code, int(attr_id), self.services.user)

    def rename_code(self, code: str, old: str, new: str) -> int:
        """Переименовывает значение атрибута во всех записях всех сущностей."""
        self._require_admin()
        text_new = str(new or "").strip()
        if not text_new or text_new == old:
            return 0
        target = None
        for item in self.items_by_code(code):
            if str(item["value"]) == str(old):
                target = item
                break
        if target is None:
            return 0
        before = self._usage_id(code, int(target["value_id"]))
        self.repo.update_code(
            code, int(target["value_id"]), text_new,
            list(target.get("applies") or []), self.services.user,
        )
        return before

    def rename(self, entity: str, field: str, old: str, new: str) -> int:
        """Переименование по сущности и полю (совместимость с прежним вызовом)."""
        from db.attrs import code_for

        code = code_for(entity, field)
        if not code:
            return 0
        return self.rename_code(code, old, new)

    def delete_code(self, code: str, value: str) -> bool:
        """Удаляет значение из справочника (мягкое удаление)."""
        self._require_admin()
        target_id = None
        for item in self.items_by_code(code):
            if str(item["value"]) == str(value):
                target_id = int(item["value_id"])
                break
        if target_id is None:
            return False
        return self.repo.delete_code_by_id(code, target_id, self.services.user)

    def delete(self, entity: str, field: str, value: str) -> bool:
        """Удаление по сущности и полю (совместимость с прежним вызовом)."""
        from db.attrs import code_for

        code = code_for(entity, field)
        if not code:
            return False
        return self.delete_code(code, value)


__all__ = ["ValueDictService"]
