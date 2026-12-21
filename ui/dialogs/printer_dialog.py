"""Диалог принтера."""
from __future__ import annotations

from PyQt5.QtWidgets import QDialog, QHBoxLayout, QPushButton, QWidget

from ui.dialogs.entity_dialog import EntityDialog


class PrinterDialog(EntityDialog):
    """Форма принтера: модель, IP, картридж, статус."""

    ENTITY = "printers"

    def _build_ui(self) -> None:
        super()._build_ui()
        if not self.key:
            return
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        button = QPushButton("Совместимые картриджи…")
        button.setObjectName("secondary")
        button.clicked.connect(self._open_cartridges)
        layout.addWidget(button)
        layout.addStretch(1)
        # Ставим перед подсказками и кнопками «Сохранить».
        self.main_layout.insertWidget(1, row)
        self.fit_to_content()

    def _open_cartridges(self) -> None:
        from ui.dialogs.printer_cartridges_dialog import PrinterCartridgesDialog

        dialog = PrinterCartridgesDialog(self.services, self.key, self)
        dialog.exec_()


__all__ = ["PrinterDialog"]
