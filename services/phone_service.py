"""Сервис телефонов."""
from __future__ import annotations

from repositories.phones import PhoneRepository
from services.equipment_service import EquipmentService


class PhoneService(EquipmentService):
    """Телефоны: номер и IMEI, выдача пользователю."""

    entity = "phones"
    equipment_type = "phone"
    repo_class = PhoneRepository
    label = "Телефон"
