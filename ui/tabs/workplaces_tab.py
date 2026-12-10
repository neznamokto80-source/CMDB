"""Вкладка «Рабочие места»: карточка РМ с привязкой техники."""
from __future__ import annotations

from ui.dialogs.workplace_dialog import WorkplaceDialog
from ui.models.workplaces_model import WorkplacesModel
from ui.tabs.entity_tab import EntityTab


class WorkplacesTab(EntityTab):
    """Список РМ; двойной клик открывает карточку с оборудованием."""

    ENTITY = "workplaces"
    dialog_class = WorkplaceDialog

    def create_model(self) -> WorkplacesModel:
        return WorkplacesModel(self.service, self.services.table_limit)
