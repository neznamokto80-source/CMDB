"""Сервис компьютеров."""
from __future__ import annotations

from repositories.computers import ComputerRepository
from services.equipment_service import EquipmentService


class ComputerService(EquipmentService):
    """Компьютеры: одна запись на инвентарный номер, полная история версий."""

    entity = "computers"
    equipment_type = "pc"
    repo_class = ComputerRepository
    label = "Компьютер"
