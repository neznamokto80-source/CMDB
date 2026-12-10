"""Вкладка «Компьютеры»."""
from __future__ import annotations

from ui.dialogs.computer_dialog import ComputerDialog
from ui.models.computers_model import ComputersModel
from ui.tabs.entity_tab import EntityTab


class ComputersTab(EntityTab):
    """Список ПК с историей и привязками."""

    ENTITY = "computers"
    dialog_class = ComputerDialog

    def create_model(self) -> ComputersModel:
        return ComputersModel(self.service, self.services.table_limit)
