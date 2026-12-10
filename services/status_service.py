"""
Сервис справочника статусов.

Держит кэш подписей (`utils.validators`) в согласии с БД: после любой правки
справочника кэш перечитывается, поэтому таблицы, карточки и выпадающие списки
сразу показывают новые подписи.
"""
from __future__ import annotations

import logging

from db.connection import Database
from repositories.statuses import StatusRepository, allowed_codes
from utils import validators

logger = logging.getLogger(__name__)


class StatusService:
    """Справочник статусов: чтение, правка и обновление кэша подписей."""

    def __init__(self, database: Database, user: str = "system"):
        self.db = database
        self.user = user or "system"
        self.repo = StatusRepository(database)
        self.reload()

    # ------------------------------------------------------------------ #
    #  Кэш подписей
    # ------------------------------------------------------------------ #
    def reload(self) -> None:
        """Перечитывает справочник в кэш подписей и областей применения."""
        try:
            rows = self.repo.list_all()
        except Exception as exc:  # noqa: BLE001 - без кэша остаются умолчания
            logger.warning("Не удалось прочитать справочник статусов: %s", exc)
            return
        validators.set_status_catalog(
            (row["code"], row["label"], row["applies_to"], row.get("is_system"))
            for row in rows
        )
        logger.info("Справочник статусов: %s записей", len(rows))

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def list_items(self) -> list[dict]:
        """Все статусы с числом актуальных записей."""
        return self.repo.list_all()

    def choices(self, applies_to: str = "") -> list[tuple[str, str]]:
        """Пары (код, подпись) для выпадающего списка."""
        return self.repo.choices(applies_to)

    def allowed_codes(self, applies_to: str = "") -> set[str] | None:
        """Коды, допустимые для объекта (None — ограничения нет)."""
        return allowed_codes(self.db.connection(), applies_to)

    def usage(self, code: str) -> int:
        """Сколько актуальных записей используют статус."""
        return self.repo.usage(code)

    def conflicts(self, status_id: int, applies_to: str) -> list[dict]:
        """Записи, которым статус перестанет подходить при новой области."""
        item = self.repo.get(int(status_id))
        if item is None:
            return []
        return self.repo.conflicts(str(item["code"]), applies_to)

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def create(self, code: str, label: str, applies_to: str = "all",
               comment: str = "") -> int:
        """Добавляет статус и обновляет кэш."""
        status_id = self.repo.create(
            code, label, applies_to, self.user, comment
        )
        self.reload()
        return status_id

    def update(self, status_id: int, label: str, applies_to: str,
               force: bool = False, comment: str = "") -> bool:
        """Меняет подпись и область применения. False — без изменений.

        force=True — сохранить, даже если статус есть у «чужих» записей:
        вызывающий код уже показал предупреждение.
        """
        changed = self.repo.update(
            status_id, label, applies_to, self.user, force, comment
        )
        self.reload()
        return changed

    def delete(self, status_id: int) -> None:
        """Удаляет статус, если он не используется в актуальных записях."""
        self.repo.delete(status_id, self.user)
        self.reload()
