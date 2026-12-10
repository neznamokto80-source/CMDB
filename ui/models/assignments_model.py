"""Модель таблицы выдачи техники пользователям."""
from __future__ import annotations

from services.assignment_service import AssignmentService
from ui.models.base import Column, DictTableModel


class AssignmentsModel(DictTableModel):
    """Активные связи «пользователь — техника»."""

    COLUMNS = (
        Column("user_login", "Логин", 110),
        Column("fio", "ФИО", 200),
        Column("equipment_type", "Тип", 100, "equipment"),
        Column("equipment_no", "Инвентарный №", 140),
        Column("relation", "Роль", 140, "relation"),
        Column("comment", "Комментарий", 160),
        Column("valid_from", "Выдано с", 150, "datetime"),
    )

    def __init__(self, service: AssignmentService, limit: int = 2000, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", equipment_type: str = "") -> list[dict]:
        return self.service.list_active(search, equipment_type, "", self.limit)
