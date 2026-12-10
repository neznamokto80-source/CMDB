"""Репозиторий телефонов."""
from __future__ import annotations

from repositories.base import VersionedRepository


class PhoneRepository(VersionedRepository):
    """Версионная таблица phones с бизнес-ключом inventory_no."""

    entity = "phones"
    table = "phones"
    key_field = "inventory_no"
    label = "Телефон"
    key_prefix = "PH"
