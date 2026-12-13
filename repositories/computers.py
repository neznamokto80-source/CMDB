"""Репозиторий компьютеров."""
from __future__ import annotations

from repositories.base import VersionedRepository


class ComputerRepository(VersionedRepository):
    """Версионная таблица computers с бизнес-ключом inventory_no."""

    entity = "computers"
    table = "devices"
    write_table = "devices_data"
    entity_id_column = "device_id"
    type_field = "device_type"
    type_value = "pc"
    key_field = "inventory_no"
    label = "Компьютер"
    key_prefix = "PC"
