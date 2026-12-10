"""Модель таблицы активных связей «РМ — оборудование»."""
from __future__ import annotations

from services.link_service import LinkService
from ui.models.base import Column, DictTableModel


class LinksModel(DictTableModel):
    """Активные привязки техники к рабочим местам."""

    COLUMNS = (
        Column("workplace_code", "Код РМ", 110),
        Column("equipment_type", "Тип", 100, "equipment"),
        Column("equipment_no", "Инвентарный №", 150),
        Column("user_fio", "Ответственный на РМ", 200),
        Column("location", "Расположение", 200),
        Column("comment", "Комментарий", 160),
        Column("valid_from", "Привязано с", 150, "datetime"),
    )

    def __init__(self, service: LinkService, limit: int = 2000, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", equipment_type: str = "") -> list[dict]:
        return self.service.list_active(search, equipment_type, self.limit)
