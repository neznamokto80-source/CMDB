"""Репозиторий телефонов."""
from __future__ import annotations

from repositories.base import VersionedRepository


class PhoneRepository(VersionedRepository):
    """Версионная таблица phones с бизнес-ключом inventory_no."""

    entity = "phones"
    table = "devices"
    write_table = "devices_data"
    entity_id_column = "device_id"
    type_field = "device_type"
    type_value = "phone"
    key_field = "inventory_no"
    label = "Телефон"
    key_prefix = "PH"
