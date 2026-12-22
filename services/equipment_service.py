"""
Общий сервис для техники: компьютеры, ноутбуки, принтеры, мониторы, телефоны.

Перед soft-delete закрываются обе связи: размещение на РМ и выдача
пользователям. Иначе остались бы «висячие» ссылки на несуществующую
технику.
"""
from __future__ import annotations

import logging
from datetime import datetime

from db.connection import Database
from repositories.base import VersionedRepository
from repositories.kit import KitRepository
from repositories.links import LinkRepository
from repositories.user_equipment import UserEquipmentRepository

logger = logging.getLogger(__name__)


class EquipmentService:
    """Базовые операции над версионной единицей техники."""

    entity: str = ""
    equipment_type: str = ""
    repo_class: type[VersionedRepository] = VersionedRepository
    label: str = "Техника"

    def __init__(self, database: Database, user: str = "", lenient_codes: bool = False):
        self.db = database
        self.user = user or "system"
        self.repo = self.repo_class(database, lenient_codes)
        self.links = LinkRepository(database)
        self.user_links = UserEquipmentRepository(database)
        self.kit = KitRepository(database)

    # --- запись -------------------------------------------------------
    def create(self, entity: dict, user: str | None = None,
               draft: bool = False) -> int:
        return self.repo.create(entity or {}, user or self.user, draft=draft)

    def update(self, business_key: str, changes: dict,
               user: str | None = None,
               expected_valid_from: str | None = None,
               draft: bool | None = None) -> tuple[int, bool]:
        result = self.repo.update(
            business_key, changes or {}, user or self.user,
            expected_valid_from, draft=draft,
        )
        # Списание КЕ закрывает все его актуальные связи в графе.
        if str((changes or {}).get("status") or "") == "written_off":
            from services.ci_relationships import CIRelationshipService

            CIRelationshipService(self.db, user or self.user).close_for_inventory(
                business_key
            )
        return result

    def mass_update(self, keys, changes: dict, user: str | None = None):
        """Массовое изменение техники в одной транзакции."""
        result = self.repo.mass_update(keys, changes or {}, user or self.user)
        if str((changes or {}).get("status") or "") == "written_off":
            from services.ci_relationships import CIRelationshipService

            for key in keys:
                CIRelationshipService(self.db, user or self.user).close_for_inventory(
                    str(key)
                )
        return result

    def soft_delete(self, business_key: str, user: str | None = None) -> None:
        """Закрывает связи (РМ и пользователи), затем саму версию."""
        author = user or self.user
        placements = self.links.detach_all_for_equipment(
            self.equipment_type, business_key, author
        )
        assignments = self.user_links.detach_all_for_equipment(
            self.equipment_type, business_key, author
        )
        kit_links = self.kit.detach_all_for_device(
            self.equipment_type, business_key, author
        )
        from services.ci_relationships import CIRelationshipService

        relations = CIRelationshipService(self.db, author).close_for_inventory(
            business_key
        )
        if placements or assignments or kit_links or relations:
            logger.info(
                "При удалении %s %s закрыто: размещений %s, выдач %s, "
                "связей комплекта %s, связей КЕ %s",
                self.equipment_type,
                business_key,
                placements,
                assignments,
                kit_links,
                relations,
            )
        self.repo.soft_delete(business_key, author)

    # --- чтение -------------------------------------------------------
    def get_current(self, business_key: str) -> dict | None:
        """Актуальная версия с добавленными связями (РМ и пользователи)."""
        data = self.repo.get_current(business_key)
        if data is None:
            return None
        number = str(data.get(self.repo.key_field, business_key))
        data["placement"] = self.links.owner_of(self.equipment_type, number)
        data["users"] = self.user_links.users_of_device(self.equipment_type, number)
        data["kit"] = self.kit.list_parts(self.equipment_type, number)
        return data

    def get_current_by_serial(self, serial: str) -> dict | None:
        """Актуальная версия по серийному номеру (или None)."""
        data = self.repo.get_current_by_serial(serial)
        if data is None:
            return None
        number = str(data.get(self.repo.key_field, serial))
        data["placement"] = self.links.owner_of(self.equipment_type, number)
        data["users"] = self.user_links.users_of_device(self.equipment_type, number)
        data["kit"] = self.kit.list_parts(self.equipment_type, number)
        return data

    def get_at(self, business_key: str, moment: str | datetime) -> dict | None:
        return self.repo.get_at(business_key, moment)

    def get_history(self, business_key: str) -> list[dict]:
        return self.repo.get_history(business_key)

    def list_current(self, search: str = "", status: str = "",
                     limit: int | None = None,
                     filters: dict | None = None) -> list[dict]:
        return self.repo.list_current(search, status, limit, filters)

    def count_current(self) -> int:
        return self.repo.count_current()

    def list_keys(self) -> list[str]:
        return self.repo.list_keys()

    # --- связи --------------------------------------------------------
    def owner(self, business_key: str) -> dict | None:
        """Рабочее место устройства."""
        return self.links.owner_of(self.equipment_type, business_key)

    def users(self, business_key: str) -> list[dict]:
        """Пользователи устройства."""
        return self.user_links.users_of_device(self.equipment_type, business_key)
