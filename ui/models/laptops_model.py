"""Модель таблицы ноутбуков."""
from __future__ import annotations

from services.laptop_service import LaptopService
from ui.models.base import Column, DictTableModel


class LaptopsModel(DictTableModel):
    """Актуальные версии ноутбуков."""

    COLUMNS = (
        Column("inventory_no", "Инвентарный №", 130),
        Column("name", "Название ПК", 160),
        Column("model", "Модель", 190),
        Column("cpu", "Процессор", 150),
        Column("diagonal", "Диагональ, \"", 110, "float"),
        Column("ram_gb", "ОЗУ, ГБ", 80),
        Column("disk_gb", "Диск, ГБ", 90),
        Column("os", "ОС", 130),
        Column("ip", "IP-адрес", 120),
        Column("mac", "MAC-адрес", 150),
        Column("serial_no", "Серийный №", 140),
        Column("owner", "Ответственный", 180),
        Column("former_owner", "Бывший ответственный", 170),
        Column("cabinet", "Кабинет", 100),
        Column("is_draft", "Черновик", 90, "bool"),
        Column("status", "Статус", 100, "status"),
        Column("valid_from", "Действует с", 150, "datetime"),
    )

    def __init__(self, service: LaptopService, limit: int = 500, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        return self.service.list_current(search, status, self.limit, filters)
