"""Репозиторий мониторов."""
from __future__ import annotations

from repositories.base import VersionedRepository


class MonitorRepository(VersionedRepository):
    """Версионная таблица monitors с бизнес-ключом inventory_no."""

    entity = "monitors"
    table = "devices"
    type_field = "device_type"
    type_value = "monitor"
    key_field = "inventory_no"
    label = "Монитор"
    key_prefix = "MON"
