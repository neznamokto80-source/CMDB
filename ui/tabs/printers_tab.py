"""Вкладка «Принтеры»."""
from __future__ import annotations

from ui.dialogs.printer_dialog import PrinterDialog
from ui.models.printers_model import PrintersModel
from ui.tabs.entity_tab import EntityTab


class PrintersTab(EntityTab):
    """Список принтеров с историей и привязками."""

    ENTITY = "printers"
    dialog_class = PrinterDialog

    def create_model(self) -> PrintersModel:
        return PrintersModel(self.service, self.services.table_limit)
