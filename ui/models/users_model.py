"""Модель таблицы пользователей."""
from __future__ import annotations

from services.user_service import UserService
from ui.models.base import Column, DictTableModel


class UsersModel(DictTableModel):
    """Актуальные записи справочника пользователей."""

    BASE_COLUMNS = (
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

    def __init__(self, service: UserService, limit: int = 500, parent=None,
                 show_tickets: bool = False, archive_service=None):
        super().__init__(parent)
        self.service = service
        self.limit = int(limit)
        self.show_tickets = bool(show_tickets)
        self.archive_service = archive_service
        cols = list(self.BASE_COLUMNS)
        if self.show_tickets:
            cols.append(Column("tickets", "Заявки: активные/всего", 150))
        self.COLUMNS = tuple(cols)

    def load_rows(self, search: str = "", status: str = "",
                  filters: dict | None = None) -> list[dict]:
        rows = self.service.list_current(search, status, self.limit, filters)
        if not self.show_tickets or self.archive_service is None:
            return rows
        try:
            stats = {int(r["user_id"]): r
                     for r in self.archive_service.user_stats_list()}
        except Exception:
            stats = {}
        for row in rows:
            uid = row.get("user_id")
            st = stats.get(int(uid)) if uid is not None else None
            if st is not None:
                row["tickets"] = f"{st.get('active_tickets', 0)}/{st.get('total_tickets', 0)}"
            else:
                row["tickets"] = "0/0"
        return rows
