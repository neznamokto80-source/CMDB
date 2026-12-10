"""Сервис мониторов."""
from __future__ import annotations

from repositories.monitors import MonitorRepository
from services.equipment_service import EquipmentService


class MonitorService(EquipmentService):
    """Мониторы: модель, диагональ, серийный номер, история версий."""

    entity = "monitors"
    equipment_type = "monitor"
    repo_class = MonitorRepository
    label = "Монитор"
