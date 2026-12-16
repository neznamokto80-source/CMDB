"""
Сервис справочника пользователей.

Пользователь — самостоятельная сущность: на него ссылаются рабочие места
(ответственный) и выдача техники. Удаление пользователя:
  1) закрывает все выдачи техники;
  2) снимает его с рабочих мест (каждое РМ получает новую версию);
  3) закрывает версию самого пользователя.
"""
from __future__ import annotations

import logging
from datetime import datetime

from db.connection import Database
from repositories.user_equipment import UserEquipmentRepository
from repositories.users import UserRepository
from repositories.workplaces import WorkplaceRepository

logger = logging.getLogger(__name__)


class UserService:
    """Бизнес-операции над справочником пользователей."""

    def __init__(self, database: Database, user: str = "", lenient_codes: bool = False):
        self.db = database
        self.user = user or "system"
        self.repo = UserRepository(database, lenient_codes)
        self.workplaces = WorkplaceRepository(database, lenient_codes)
        self.assignments = UserEquipmentRepository(database)

    # --- запись -------------------------------------------------------
    def create(self, entity: dict, user: str | None = None,
               draft: bool = False) -> int:
        return self.repo.create(entity or {}, user or self.user, draft=draft)

    def update(self, business_key: str, changes: dict,
               user: str | None = None,
               expected_valid_from: str | None = None,
               draft: bool | None = None) -> tuple[int, bool]:
        return self.repo.update(
            business_key, changes or {}, user or self.user,
            expected_valid_from, draft=draft,
        )

    def soft_delete(self, business_key: str, user: str | None = None) -> None:
        """Удаляет пользователя и снимает все его связи."""
        author = user or self.user
        login = self.repo.normalize_key(business_key)

        closed = self.assignments.detach_all_for_user(login, author)
        if closed:
            logger.info("При удалении пользователя %s закрыто выдач: %s", login, closed)

        for workplace in self.repo.workplaces(login):
            self.workplaces.update(str(workplace["code"]), {"user_login": None}, author)

        self.repo.soft_delete(login, author)

    # --- чтение -------------------------------------------------------
    def get_current(self, business_key: str) -> dict | None:
        return self.repo.get_current(business_key)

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

    def choices(self) -> list[tuple[str, str]]:
        """Пары (логин, подпись) для выпадающих списков."""
        return self.repo.choices()

    # --- карточка -----------------------------------------------------
    def card(self, business_key: str) -> dict | None:
        """Карточка: реквизиты + техника + рабочие места."""
        current = self.get_current(business_key)
        if current is None:
            return None
        card = dict(current)
        card["devices"] = self.repo.devices(business_key)
        card["workplaces"] = self.repo.workplaces(business_key)
        return card
