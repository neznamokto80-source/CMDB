"""Репозиторий принтеров."""
from __future__ import annotations

from repositories.base import VersionedRepository


class PrinterRepository(VersionedRepository):
    """Версионная таблица printers с бизнес-ключом inventory_no."""

    entity = "printers"
    table = "devices"
    write_table = "devices_data"
    entity_id_column = "device_id"
    type_field = "device_type"
    type_value = "printer"
    key_field = "inventory_no"
    label = "Принтер"
    key_prefix = "PRN"
