"""Репозиторий принтеров."""
from __future__ import annotations

from repositories.base import VersionedRepository


class PrinterRepository(VersionedRepository):
    """Версионная таблица printers с бизнес-ключом inventory_no."""

    entity = "printers"
    table = "printers"
    key_field = "inventory_no"
    label = "Принтер"
    key_prefix = "PRN"
