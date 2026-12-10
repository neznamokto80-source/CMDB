"""Сервис ноутбуков."""
from __future__ import annotations

from repositories.laptops import LaptopRepository
from services.equipment_service import EquipmentService


class LaptopService(EquipmentService):
    """Ноутбуки: обычно выдаются пользователю, могут стоять на РМ."""

    entity = "laptops"
    equipment_type = "laptop"
    repo_class = LaptopRepository
    label = "Ноутбук"
