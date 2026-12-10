"""Сервис комплекта техники."""
from __future__ import annotations

from db.connection import Database
from repositories.kit import KitRepository


class KitService:
    """Аксессуары основного устройства."""

    def __init__(self, database: Database, user: str = "system"):
        self.db = database
        self.user = user or "system"
        self.repo = KitRepository(database)

    def parts(self, device_type: str, device_no: str) -> list[dict]:
        """Аксессуары устройства."""
        return self.repo.list_parts(device_type, device_no)

    def free_parts(self, part_type: str) -> list[dict]:
        """Свободные устройства типа."""
        return self.repo.free_parts(part_type)

    def attach(
        self,
        device_type: str,
        device_no: str,
        part_type: str,
        part_no: str,
        comment: str = "",
        user: str | None = None,
    ) -> int:
        """Добавляет аксессуар в комплект."""
        return self.repo.attach(
            device_type, device_no, part_type, part_no, comment, user or self.user
        )

    def detach_by_row(self, row_id: int, user: str | None = None) -> bool:
        """Убирает аксессуар из комплекта."""
        return self.repo.detach_by_row(row_id, user or self.user)

    def count_active(self) -> int:
        return self.repo.count_active()


__all__ = ["KitService"]
