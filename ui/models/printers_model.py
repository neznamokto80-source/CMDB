"""Модель таблицы принтеров."""
from __future__ import annotations

from services.printer_service import PrinterService
from ui.models.base import Column, DictTableModel


class PrintersModel(DictTableModel):
    """Актуальные версии принтеров."""

    COLUMNS = (
        Column("inventory_no", "Инвентарный №", 140),
        Column("name", "Название принтера", 180),
        Column("model", "Модель", 220),
        Column("ip", "IP-адрес", 130),
        Column("mac", "MAC-адрес", 150),
        Column("web_url", "Веб-интерфейс", 200),
        Column("serial_no", "Серийный №", 150),
        Column("former_owner", "Бывший ответственный", 170),
        Column("cabinet", "Кабинет", 100),
        Column("cartridge_model", "Картридж", 140),
        Column("is_draft", "Черновик", 90, "bool"),
        Column("status", "Статус", 100, "status"),
        Column("valid_from", "Действует с", 150, "datetime"),
    )

    def __init__(self, service: PrinterService, limit: int = 500, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        return self.service.list_current(search, status, self.limit, filters)
