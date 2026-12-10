"""Вкладка «Телефоны»."""
from __future__ import annotations

from ui.dialogs.phone_dialog import PhoneDialog
from ui.models.phones_model import PhonesModel
from ui.tabs.entity_tab import EntityTab


class PhonesTab(EntityTab):
    """Список телефонов с карточкой и историей."""

    ENTITY = "phones"
    dialog_class = PhoneDialog

    def create_model(self) -> PhonesModel:
        return PhonesModel(self.service, self.services.table_limit)
