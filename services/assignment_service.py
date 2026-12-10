"""
Сервис выдачи техники пользователям (многие ко многим).

Ограничения проверяет репозиторий в одной транзакции со вставкой:
пользователь и устройство существуют, повторная выдача запрещена.
Ограничения «одно устройство — один человек» здесь нет: сетевой принтер
может быть выдан нескольким сотрудникам.
"""
from __future__ import annotations

import logging

from db.connection import Database
from repositories.user_equipment import UserEquipmentRepository

logger = logging.getLogger(__name__)


class AssignmentService:
    """Выдача и отзыв техники."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"
        self.repo = UserEquipmentRepository(database)

    def attach(
        self,
        user_login: str,
        equipment_type: str,
        equipment_no: str,
        relation: str = "owner",
        comment: str = "",
        user: str | None = None,
    ) -> int:
        return self.repo.attach(
            user_login, equipment_type, equipment_no, relation, comment,
            user or self.user,
        )

    def detach_by_row(self, row_id: int, user: str | None = None) -> bool:
        return self.repo.detach_by_row(row_id, user or self.user)

    def list_active(self, search: str = "", equipment_type: str = "",
                    user_login: str = "", limit: int | None = None) -> list[dict]:
        return self.repo.list_active(search, equipment_type, user_login, limit)

    def list_history(self, user_login: str = "", equipment_type: str = "",
                     equipment_no: str = "") -> list[dict]:
        return self.repo.list_history(user_login, equipment_type, equipment_no)

    def devices_of_user(self, user_login: str) -> list[dict]:
        return self.repo.devices_of_user(user_login)

    def users_of_device(self, equipment_type: str, equipment_no: str) -> list[dict]:
        return self.repo.users_of_device(equipment_type, equipment_no)

    def users_of_workplace(self, workplace_code: str) -> list[dict]:
        """Пользователи, которым выдана техника этого рабочего места."""
        return self.repo.users_of_workplace(workplace_code)

    def equipment_choices(self, equipment_type: str) -> list[dict]:
        """Устройства типа для выпадающего списка."""
        return self.repo.equipment_choices(equipment_type)

    def count_active(self) -> int:
        return self.repo.count_active()
