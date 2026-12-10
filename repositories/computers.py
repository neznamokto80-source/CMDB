"""Репозиторий компьютеров."""
from __future__ import annotations

from repositories.base import VersionedRepository


class ComputerRepository(VersionedRepository):
    """Версионная таблица computers с бизнес-ключом inventory_no."""

    entity = "computers"
    table = "computers"
    key_field = "inventory_no"
    label = "Компьютер"
    key_prefix = "PC"
