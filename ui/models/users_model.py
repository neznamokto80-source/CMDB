"""Модель таблицы пользователей."""
from __future__ import annotations

from services.user_service import UserService
from ui.models.base import Column, DictTableModel


class UsersModel(DictTableModel):
    """Актуальные записи справочника пользователей."""

    COLUMNS = (
        Column("login", "Логин", 110),
        Column("fio", "ФИО", 220),
        Column("position", "Должность", 180),
        Column("department", "Подразделение", 170),
        Column("cabinet", "Кабинет (КБ)", 110),
        Column("ke", "КЕ", 60),
        Column("phone", "Телефон", 130),
        Column("email", "Почта", 180),
        Column("is_draft", "Черновик", 90, "bool"),
        Column("status", "Статус", 100, "status"),
        Column("valid_from", "Действует с", 150, "datetime"),
    )

    def __init__(self, service: UserService, limit: int = 500, parent=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        return self.service.list_current(search, status, self.limit, filters)
