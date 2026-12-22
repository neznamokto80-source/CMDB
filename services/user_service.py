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
from utils.errors import ValidationError
from utils.numbering import number_prefix
from utils.soft_hints import normalize_value
from utils.validators import validate_fio

logger = logging.getLogger(__name__)


class UserService:
    """Бизнес-операции над справочником пользователей."""

    def __init__(self, database: Database, user: str = "",
                 lenient_codes: bool = False, config=None):
        self.db = database
        self.user = user or "system"
        self.config = config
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

    def mass_update(self, keys, changes: dict, user: str | None = None):
        return self.repo.mass_update(keys, changes or {}, user or self.user)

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

    # --- ответственный по имени ---------------------------------------
    def find_by_name(self, name: str) -> str | None:
        """Логин сотрудника по логину или ФИО (без учёта регистра)."""
        text = normalize_value(name)
        if not text:
            return None
        rows = self.db.query(
            "SELECT login, fio FROM users"
            " WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 0"
        )
        for row in rows:
            login = str(row["login"] or "").strip()
            fio = str(row["fio"] or "").strip()
            if normalize_value(login) == text:
                return login
            if fio and normalize_value(fio) == text:
                return login
        return None

    def ensure_by_name(self, name: str, user: str | None = None) -> str:
        """Логин для поля «Ответственный»: находит или заводит сотрудника.

        Если введено уже известное имя или логин — возвращается логин.
        Новое имя сохраняется в справочнике пользователей (ФИО), чтобы
        ответственный отображался и находился поиском. Пустое значение
        возвращает пустую строку: ответственного можно снять.
        """
        text = " ".join(str(name or "").split())
        if not text:
            return ""
        found = self.find_by_name(text)
        if found:
            return found
        try:
            fio = validate_fio(text, "user_login")
        except ValidationError as exc:
            raise ValidationError(
                "user_login", f"Ответственный: {exc.message}"
            ) from exc
        prefix = number_prefix(self.config, "users")
        login = self.repo.next_key(prefix)
        self.create(
            {"login": login, "fio": fio or text, "status": "active"},
            user or self.user,
        )
        return login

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
