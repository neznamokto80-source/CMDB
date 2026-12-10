"""Репозиторий ноутбуков."""
from __future__ import annotations

from repositories.base import VersionedRepository


class LaptopRepository(VersionedRepository):
    """Версионная таблица laptops с бизнес-ключом inventory_no."""

    entity = "laptops"
    table = "laptops"
    key_field = "inventory_no"
    label = "Ноутбук"
    key_prefix = "LT"
