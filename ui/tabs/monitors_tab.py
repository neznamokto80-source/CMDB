"""Вкладка «Мониторы»."""
from __future__ import annotations

from ui.dialogs.monitor_dialog import MonitorDialog
from ui.models.monitors_model import MonitorsModel
from ui.tabs.entity_tab import EntityTab


class MonitorsTab(EntityTab):
    """Список мониторов с историей и привязками."""

    ENTITY = "monitors"
    dialog_class = MonitorDialog

    def create_model(self) -> MonitorsModel:
        return MonitorsModel(self.service, self.services.table_limit)
