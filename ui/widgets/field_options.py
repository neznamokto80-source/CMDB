"""
Значения для выпадающих списков полей и фильтров.

Одно место решает, откуда брать список:

  * `source="users"` — ФИО из справочника пользователей (кто отвечает
    за технику);
  * `source="rooms"` — кабинеты и помещения из справочника `attr_room`;
  * пусто — значения атрибута из справочника и из самих записей.

К списку справочника добавляются значения, которые уже стоят в записях:
ручной текст тоже видно и можно выбрать в фильтре.

Форма, фильтры и массовая правка берут список здесь, поэтому состав
списков совпадает.
"""
from __future__ import annotations

from utils.fields import Field

__all__ = ["field_values"]


def field_values(
    services,
    entity: str,
    field: Field,
    filters: dict | None = None,
    limit: int = 500,
) -> list[str]:
    """Значения поля для выпадающего списка."""
    try:
        known = [
            str(item["value"])
            for item in services.entity_service(entity).repo.known_values(
                field.name, limit, filters
            )
        ]
        if field.source == "users":
            return _unique(_user_names(services) + known)
        if field.source == "rooms":
            rooms = services.values_dict.values("room")
            return _unique(rooms + known)
        if field.source == "cartridges":
            try:
                models = services.maintenance.cartridge_models()
            except Exception:  # noqa: BLE001 - справочник не ломает форму
                models = []
            return _unique(models + known)
        return known
    except Exception:  # noqa: BLE001 - список не должен ломать форму
        return []


def _user_names(services) -> list[str]:
    """ФИО пользователей в порядке справочника."""
    names: list[str] = []
    for row in services.users.list_current("", "", 1000):
        name = str(row.get("fio") or "").strip()
        if name:
            names.append(name)
    return names


def _unique(values: list[str]) -> list[str]:
    """Значения без повторов; первым остаётся первое вхождение."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        result.append(text)
    return result
