"""Сервис принтеров."""
from __future__ import annotations

from repositories.printers import PrinterRepository
from services.equipment_service import EquipmentService
from services.model_service import ModelService


class PrinterService(EquipmentService):
    """Принтеры: модель, IP, картридж, статус, история версий."""

    entity = "printers"
    equipment_type = "printer"
    repo_class = PrinterRepository
    label = "Принтер"

    def _sync_model_cartridges(self, printer_no: str, model: str,
                               user: str | None = None) -> None:
        """Подтягивает совместимые картриджи модели в картриджи принтера."""
        if not str(model or "").strip() or not str(printer_no or "").strip():
            return
        try:
            ModelService(self.db, user or self.user).sync_printer(
                printer_no, model, user=user or self.user
            )
        except Exception:  # noqa: BLE001 - связь не должна ломать сохранение
            import logging

            logging.getLogger(__name__).warning(
                "Не удалось подтянуть картриджи модели %s к принтеру %s",
                model, printer_no, exc_info=True,
            )

    def create(self, entity: dict, user: str | None = None,
               draft: bool = False) -> int:
        result = super().create(entity, user or self.user, draft=draft)
        data = entity or {}
        self._sync_model_cartridges(
            str(data.get("inventory_no") or ""), str(data.get("model") or ""),
            user or self.user,
        )
        return result

    def update(self, business_key: str, changes: dict,
               user: str | None = None,
               expected_valid_from: str | None = None,
               draft: bool | None = None) -> tuple[int, bool]:
        result = super().update(
            business_key, changes or {}, user or self.user,
            expected_valid_from, draft=draft,
        )
        if "model" in (changes or {}):
            model = str((changes or {}).get("model") or "").strip()
            if model:
                self._sync_model_cartridges(
                    str(business_key or ""), model, user or self.user
                )
        return result
