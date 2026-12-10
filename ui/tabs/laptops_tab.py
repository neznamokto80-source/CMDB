"""Вкладка «Ноутбуки»."""
from __future__ import annotations

from ui.dialogs.laptop_dialog import LaptopDialog
from ui.models.laptops_model import LaptopsModel
from ui.tabs.entity_tab import EntityTab


class LaptopsTab(EntityTab):
    """Список ноутбуков с карточкой и историей."""

    ENTITY = "laptops"
    dialog_class = LaptopDialog

    def create_model(self) -> LaptopsModel:
        return LaptopsModel(self.service, self.services.table_limit)
