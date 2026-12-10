"""Сервис принтеров."""
from __future__ import annotations

from repositories.printers import PrinterRepository
from services.equipment_service import EquipmentService


class PrinterService(EquipmentService):
    """Принтеры: модель, IP, картридж, статус, история версий."""

    entity = "printers"
    equipment_type = "printer"
    repo_class = PrinterRepository
    label = "Принтер"
