"""Модель таблицы компьютеров."""
from __future__ import annotations

from services.computer_service import ComputerService
from ui.models.base import Column, DictTableModel


class ComputersModel(DictTableModel):
    """Актуальные версии компьютеров."""

    COLUMNS = (
        Column("inventory_no", "Инвентарный №", 140),
        Column("name", "Название ПК", 160),
        Column("model", "Модель", 200),
        Column("cpu", "Процессор", 160),
        Column("ram_gb", "ОЗУ, ГБ", 80),
        Column("disk_gb", "Диск, ГБ", 90),
        Column("os", "ОС", 140),
        Column("ip", "IP-адрес", 120),
        Column("mac", "MAC-адрес", 150),
        Column("serial_no", "Серийный №", 150),
        Column("former_owner", "Бывший ответственный", 170),
        Column("cabinet", "Кабинет", 100),
        Column("is_draft", "Черновик", 90, "bool"),
        Column("status", "Статус", 100, "status"),
        Column("valid_from", "Действует с", 150, "datetime"),
    )

    def __init__(self, service: ComputerService, limit: int = 500, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        return self.service.list_current(search, status, self.limit, filters)
