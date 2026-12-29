"""
Сервис рабочих мест.

Сервис — единственная точка записи для UI: проверка данных, SCD2-версия,
закрытие размещений при удалении. Ответственный пользователь проверяется
на существование в справочнике.
"""
from __future__ import annotations

import logging
from datetime import datetime

from db.connection import Database
from repositories.links import LinkRepository
from repositories.workplaces import WorkplaceRepository
from utils.errors import NotFoundError

logger = logging.getLogger(__name__)


class WorkplaceService:
    """Бизнес-операции над рабочими местами."""

    def __init__(self, database: Database, user: str = "", lenient_codes: bool = False):
        self.db = database
        self.user = user or "system"
        self.repo = WorkplaceRepository(database, lenient_codes)
        self.links = LinkRepository(database)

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
        """Удаляет РМ: сначала закрывает размещения, затем саму версию."""
        author = user or self.user
        closed = self.links.detach_all_for_workplace(business_key, author)
        if closed:
            logger.info("При удалении РМ %s закрыто размещений: %s", business_key, closed)
        self.repo.soft_delete(business_key, author)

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
        """Пары (код, подпись) для выпадающего списка рабочих мест.

        Подпись — «рабочее место | ответственный»: при заведении техники
        сразу видно, кто отвечает за выбранное РМ.
        """
        result: list[tuple[str, str]] = []
        for row in self.repo.list_current("", "", None):
            code = str(row["code"])
            who = str(row.get("user_fio") or row.get("user_login") or "").strip()
            result.append((code, f"{code} | {who or '—'}"))
        return result

    # --- карточка -----------------------------------------------------
    def card(self, business_key: str) -> dict | None:
        """Карточка РМ: реквизиты, ответственный, техника."""
        return self.repo.card(business_key)

    def workplace_users(self, workplace_code: str) -> list[dict]:
        """Пользователи, работающие на РМ."""
        return self.list_users(workplace_code)

    def list_users(self, workplace_code: str) -> list[dict]:
        code = str(workplace_code or "").strip().upper()
        rows = self.db.query(
            "SELECT u.user_id, u.login, u.fio, u.department, u.position"
            " FROM workplace_users wu"
            " JOIN users u ON u.user_id = wu.user_id AND u.valid_to IS NULL"
            " WHERE wu.workplace_code = ?"
            " ORDER BY u.fio, u.login",
            (code,),
        )
        return [dict(row) for row in rows]

    def _resolve_user_id(self, user) -> int:
        if isinstance(user, bool):
            raise ValueError("user")
        if isinstance(user, int):
            user_id = user
        else:
            text = str(user or "").strip()
            if text.isdigit():
                user_id = int(text)
            else:
                row = self.db.query_one(
                    "SELECT user_id FROM users WHERE valid_to IS NULL AND login = ?",
                    (text,),
                )
                if row is None:
                    raise NotFoundError(f"Пользователь «{text}» не найден")
                user_id = int(row["user_id"])
        exists = self.db.query_one(
            "SELECT 1 FROM users WHERE valid_to IS NULL AND user_id = ?",
            (int(user_id),),
        )
        if exists is None:
            raise NotFoundError("Пользователь не найден")
        return int(user_id)

    def add_user(self, workplace_code: str, user) -> None:
        code = str(workplace_code or "").strip().upper()
        user_id = self._resolve_user_id(user)
        self.db.execute(
            "INSERT OR IGNORE INTO workplace_users(workplace_code, user_id)"
            " VALUES (?, ?)",
            (code, user_id),
        )

    def remove_user(self, workplace_code: str, user) -> None:
        code = str(workplace_code or "").strip().upper()
        user_id = self._resolve_user_id(user)
        self.db.execute(
            "DELETE FROM workplace_users WHERE workplace_code = ? AND user_id = ?",
            (code, user_id),
        )

    def devices(self, business_key: str) -> list[dict]:
        """Техника, размещённая на РМ."""
        return self.repo.devices(business_key)

    def with_equipment(self, limit: int = 500, search: str = "") -> list[dict]:
        """Список РМ с перечнем техники (один запрос)."""
        return self.repo.with_equipment(limit, search)
