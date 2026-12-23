"""Модель таблицы мониторов."""
from __future__ import annotations

from services.monitor_service import MonitorService
from ui.models.base import Column, DictTableModel


class MonitorsModel(DictTableModel):
    """Актуальные версии мониторов."""

    COLUMNS = (
        Column("inventory_no", "Инвентарный №", 140),
        Column("name", "Название монитора", 180),
        Column("model", "Модель", 220),
        Column("diagonal", "Диагональ, \"", 110, "float"),
        Column("mac", "MAC-адрес", 150),
        Column("serial_no", "Серийный №", 160),
        Column("former_owner", "Бывший ответственный", 170),
        Column("cabinet", "Кабинет", 100),
        Column("is_draft", "Черновик", 90, "bool"),
        Column("status", "Статус", 100, "status"),
        Column("valid_from", "Действует с", 150, "datetime"),
    )

    def __init__(self, service: MonitorService, limit: int = 500, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        return self.service.list_current(search, status, self.limit, filters)
