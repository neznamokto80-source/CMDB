"""Модель таблицы рабочих мест."""
from __future__ import annotations

from services.workplace_service import WorkplaceService
from ui.models.base import Column, DictTableModel


class WorkplacesModel(DictTableModel):
    """Актуальные версии рабочих мест."""

    COLUMNS = (
        Column("code", "Код РМ", 110),
        Column("location", "Расположение", 240),
        Column("user_fio", "Ответственный", 220),
        Column("user_login", "Логин", 110),
        Column("devices", "Техника", 220),
        Column("is_draft", "Черновик", 90, "bool"),
        Column("status", "Статус", 110, "status"),
        Column("valid_from", "Действует с", 150, "datetime"),
    )

    def __init__(self, service: WorkplaceService, limit: int = 500, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        """Читает актуальные РМ с учётом фильтра по полям."""
        return self.service.list_current(search, status, self.limit, filters)


class WorkplacesCardModel(DictTableModel):
    """Список РМ с номерами привязанной техники (для обзора)."""

    COLUMNS = (
        Column("code", "Код РМ", 110),
        Column("user_fio", "Ответственный", 200),
        Column("location", "Расположение", 200),
        Column("devices", "Техника", 320),
    )

    def __init__(self, service: WorkplaceService, limit: int = 500, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        return self.service.with_equipment(self.limit, search)
