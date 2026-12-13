"""
Групповые операции над записями.

Массовая правка поля была, а связи менялись по одной. Здесь одна команда
делает одно действие нескольким устройствам: поставить на рабочее место,
снять с него, выдать пользователю, снять выдачу или сменить статус.

Каждая правка идёт через сервис сущности, поэтому попадает в историю и в
журнал: групповое действие не обходит правила учёта.
"""
from __future__ import annotations

import logging

from utils.errors import CmdbError

logger = logging.getLogger(__name__)

#: Действия групповой операции: значение и подпись.
ACTIONS: tuple[tuple[str, str], ...] = (
    ("place", "Поставить на рабочее место"),
    ("unplace", "Снять с рабочего места"),
    ("assign", "Выдать пользователю"),
    ("unassign", "Снять выдачу"),
    ("status", "Сменить статус"),
)
ACTION_LABELS = dict(ACTIONS)


class BulkService:
    """Групповые операции для техники одного вида."""

    def __init__(self, services):
        self.services = services
        self.user = services.user

    def equipment_type(self, entity: str) -> str:
        from utils.fields import ENTITY_EQUIPMENT_TYPE

        code = ENTITY_EQUIPMENT_TYPE.get(entity, "")
        if not code:
            raise CmdbError("Групповые операции по связям есть только у техники.")
        return code

    def apply(self, entity: str, keys, action: str, value: str = "") -> tuple[int, list[str]]:
        """Выполняет действие для всех ключей. Возвращает (число, ошибки)."""
        text_keys = [str(key) for key in keys if str(key or "").strip()]
        if not text_keys:
            return 0, ["Не выбрано ни одной записи."]
        if action not in ACTION_LABELS:
            return 0, [f"Неизвестное действие: {action}"]
        if action in ("place", "assign", "status") and not str(value or "").strip():
            return 0, ["Не указано значение для операции."]

        handler = getattr(self, f"_{action}")
        done = 0
        errors: list[str] = []
        for key in text_keys:
            try:
                handler(entity, key, str(value))
                done += 1
            except CmdbError as exc:
                errors.append(f"{key}: {exc}")
        logger.info(
            "Групповая операция %s для %s: выполнено %s из %s",
            action,
            entity,
            done,
            len(text_keys),
        )
        return done, errors

    # ------------------------------------------------------------------ #
    #  Связи
    # ------------------------------------------------------------------ #
    def _place(self, entity: str, key: str, workplace_code: str) -> None:
        equipment = self.equipment_type(entity)
        current = self.services.links.owner_of(equipment, key)
        if current and str(current["workplace_code"]) == workplace_code:
            return
        if current:
            self.services.links.detach_by_row(int(current["row_id"]), self.user)
        self.services.links.attach(workplace_code, equipment, key, user=self.user)

    def _unplace(self, entity: str, key: str, value: str = "") -> None:
        equipment = self.equipment_type(entity)
        current = self.services.links.owner_of(equipment, key)
        if current is None:
            return
        self.services.links.detach_by_row(int(current["row_id"]), self.user)

    def _assign(self, entity: str, key: str, login: str) -> None:
        equipment = self.equipment_type(entity)
        links = self.services.assignments.users_of_device(equipment, key)
        if any(str(link["user_login"]) == login for link in links):
            return
        self.services.assignments.attach(login, equipment, key, "owner", "", self.user)
        for link in links:
            self.services.assignments.detach_by_row(int(link["row_id"]), self.user)

    def _unassign(self, entity: str, key: str, value: str = "") -> None:
        equipment = self.equipment_type(entity)
        for link in self.services.assignments.users_of_device(equipment, key):
            self.services.assignments.detach_by_row(int(link["row_id"]), self.user)

    # ------------------------------------------------------------------ #
    #  Статус
    # ------------------------------------------------------------------ #
    def _status(self, entity: str, key: str, status: str) -> None:
        service = self.services.entity_service(entity)
        service.update(key, {"status": status}, self.user)


__all__ = ["BulkService", "ACTIONS", "ACTION_LABELS"]
