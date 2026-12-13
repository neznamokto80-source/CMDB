"""Репозиторий ноутбуков."""
from __future__ import annotations

from repositories.base import VersionedRepository


class LaptopRepository(VersionedRepository):
    """Версионная таблица laptops с бизнес-ключом inventory_no."""

    entity = "laptops"
    table = "devices"
    write_table = "devices_data"
    entity_id_column = "device_id"
    type_field = "device_type"
    type_value = "laptop"
    key_field = "inventory_no"
    label = "Ноутбук"
    key_prefix = "LT"
