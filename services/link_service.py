"""
Сервис размещения техники на рабочих местах.

Проверки выполняет репозиторий в одной транзакции со вставкой: РМ и
устройство существуют, пара не дублируется, устройство не стоит на двух РМ.
Несколько устройств одного типа на одном РМ разрешены.
"""
from __future__ import annotations

import logging

from db.connection import Database
from repositories.links import LinkRepository

logger = logging.getLogger(__name__)


class LinkService:
    """Размещение и снятие техники с рабочих мест."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"
        self.repo = LinkRepository(database)

    def attach(
        self,
        workplace_code: str,
        equipment_type: str,
        equipment_no: str,
        comment: str = "",
        user: str | None = None,
    ) -> int:
        """Размещает устройство на РМ."""
        return self.repo.attach(
            workplace_code, equipment_type, equipment_no, comment, user or self.user
        )

    def detach(self, workplace_code: str, equipment_type: str,
               equipment_no: str = "", user: str | None = None) -> bool:
        """Снимает размещение (конкретного устройства или все этого типа)."""
        return self.repo.detach(
            workplace_code, equipment_type, equipment_no, user or self.user
        )

    def detach_by_row(self, row_id: int, user: str | None = None) -> bool:
        """Снимает размещение по row_id."""
        return self.repo.detach_by_row(row_id, user or self.user)

    def list_active(self, search: str = "", equipment_type: str = "",
                    limit: int | None = None, workplace_code: str = "") -> list[dict]:
        return self.repo.list_active(search, equipment_type, limit, workplace_code)

    def list_history(self, workplace_code: str = "", equipment_type: str = "",
                     equipment_no: str = "") -> list[dict]:
        return self.repo.list_history(workplace_code, equipment_type, equipment_no)

    def free_equipment(self, equipment_type: str) -> list[dict]:
        """Устройства типа, не размещённые ни на одном РМ."""
        return self.repo.free_equipment(equipment_type)

    def owner_of(self, equipment_type: str, equipment_no: str) -> dict | None:
        return self.repo.owner_of(equipment_type, equipment_no)

    def get_active(self, workplace_code: str, equipment_type: str,
                   equipment_no: str = "") -> dict | None:
        """Активное размещение на РМ."""
        return self.repo.get_active(workplace_code, equipment_type, equipment_no)

    def count_active(self) -> int:
        return self.repo.count_active()

    def history_for_row(self, row_id: int) -> list[dict]:
        return self.repo.history_for_row(row_id)
