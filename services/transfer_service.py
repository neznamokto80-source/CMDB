"""
Увольнение и перевод сотрудника.

Одна операция вместо пяти ручных шагов: закрыть выдачи техники, освободить
или передать рабочие места, снять ответственного и поставить статус. Всё
пишется в историю: у каждой правки свой автор и время.

Сценарии:
  * «На склад» — техника возвращается, РМ освобождаются, сотрудник уволен;
  * «Другому сотруднику» — техника и РМ переходят к нему, прежний уволен;
  * «Только статус» — связи остаются, меняется статус (например, отпуск).
"""
from __future__ import annotations

import logging

from utils.errors import CmdbError
from utils.validators import EQUIPMENT_LABELS

logger = logging.getLogger(__name__)

STATUS_FIRED = "fired"
STATUS_ACTIVE = "active"


class TransferService:
    """Передача дел сотрудника: техника, рабочие места, статус."""

    def __init__(self, services):
        self.services = services
        self.db = services.database
        self.user = services.user

    # ------------------------------------------------------------------ #
    #  Что есть у сотрудника
    # ------------------------------------------------------------------ #
    def card(self, login: str) -> dict | None:
        """Сотрудник, его техника и рабочие места."""
        user = self.services.users.get_current(login)
        if user is None:
            return None
        return {
            "user": user,
            "devices": self.services.assignments.devices_of_user(login),
            "workplaces": self.services.users.repo.workplaces(login),
        }

    # ------------------------------------------------------------------ #
    #  Выполнение
    # ------------------------------------------------------------------ #
    def run(
        self,
        login: str,
        mode: str = "storage",
        target_login: str = "",
        status: str = STATUS_FIRED,
        comment: str = "",
        author: str | None = None,
    ) -> dict:
        """Выполняет передачу и возвращает счётчики и ошибки.

        mode:
          storage  — техника возвращается (выдачи закрыты), РМ свободны;
          transfer — техника и РМ переходят к target_login;
          status   — меняется только статус сотрудника.
        """
        author = author or self.user
        card = self.card(login)
        if card is None:
            raise CmdbError(f"Сотрудник «{login}» не найден")
        mode = str(mode or "storage").strip().lower()
        if mode not in ("storage", "transfer", "status"):
            raise CmdbError(f"Неизвестный режим передачи: {mode}")
        if mode == "transfer" and not str(target_login or "").strip():
            raise CmdbError("Выберите сотрудника, которому передаются техника и РМ")
        if mode == "transfer" and target_login.strip().lower() == login.strip().lower():
            raise CmdbError("Нельзя передать технику тому же сотруднику")

        summary = {
            "devices": 0,
            "workplaces": 0,
            "status": "",
            "errors": [],
        }
        devices = card["devices"]
        workplaces = card["workplaces"]

        if mode != "status":
            for device in devices:
                equipment_type = str(device["equipment_type"])
                number = str(device["equipment_no"])
                label = (
                    f"{EQUIPMENT_LABELS.get(equipment_type, equipment_type)} {number}"
                )
                try:
                    if mode == "transfer":
                        # Сначала выдаём новому: техника не остаётся без владельца.
                        self.services.assignments.attach(
                            target_login.strip().lower(),
                            equipment_type,
                            number,
                            str(device.get("relation") or "owner"),
                            comment,
                            author,
                        )
                    for link in self.services.assignments.users_of_device(
                        equipment_type, number
                    ):
                        if str(link["user_login"]) == login.strip().lower():
                            self.services.assignments.detach_by_row(
                                int(link["row_id"]), author
                            )
                    summary["devices"] += 1
                except CmdbError as exc:
                    summary["errors"].append(f"{label}: {exc}")

            for workplace in workplaces:
                code = str(workplace["code"])
                try:
                    self.services.workplaces.update(
                        code,
                        {
                            "user_login": (
                                target_login.strip().lower()
                                if mode == "transfer"
                                else None
                            )
                        },
                        author,
                    )
                    summary["workplaces"] += 1
                except CmdbError as exc:
                    summary["errors"].append(f"РМ {code}: {exc}")

        new_status = str(status or "").strip()
        if new_status:
            try:
                self.services.users.update(
                    login, {"status": new_status}, author
                )
                summary["status"] = new_status
            except CmdbError as exc:
                summary["errors"].append(f"Статус: {exc}")

        logger.info(
            "Передача %s: режим %s, техники %s, РМ %s, ошибок %s",
            login,
            mode,
            summary["devices"],
            summary["workplaces"],
            len(summary["errors"]),
        )
        return summary


__all__ = ["TransferService"]
