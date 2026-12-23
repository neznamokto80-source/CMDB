"""Модель таблицы телефонов."""
from __future__ import annotations

from services.phone_service import PhoneService
from ui.models.base import Column, DictTableModel


class PhonesModel(DictTableModel):
    """Актуальные версии телефонов."""

    COLUMNS = (
        Column("inventory_no", "Инвентарный №", 130),
        Column("model", "Модель", 190),
        Column("phone_number", "Номер", 150),
        Column("imei", "IMEI", 150),
        Column("mac", "MAC-адрес", 150),
        Column("serial_no", "Серийный №", 150),
        Column("former_owner", "Бывший ответственный", 170),
        Column("cabinet", "Кабинет", 100),
        Column("is_draft", "Черновик", 90, "bool"),
        Column("status", "Статус", 100, "status"),
        Column("valid_from", "Действует с", 150, "datetime"),
    )

    def __init__(self, service: PhoneService, limit: int = 500, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        return self.service.list_current(search, status, self.limit, filters)
