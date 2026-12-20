"""Диалог создания нового тикета из программы."""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
    QMessageBox, QTextEdit,
)

from services import AppServices
from services.itsm_service import PRIORITY_LABELS, TICKET_TYPES
from utils.errors import CmdbError


class TicketCreateDialog(QDialog):
    """Создаёт заявку, инцидент или изменение."""

    def __init__(self, services: AppServices, parent=None):
        super().__init__(parent)
        self.services = services
        self.created_number = ""
        self.setWindowTitle("Новый тикет")
        self.resize(520, 420)
        root = QFormLayout(self)
        self.type_combo = QComboBox()
        for code, info in TICKET_TYPES.items():
            self.type_combo.addItem(info[0], code)
        self.title_edit = QLineEdit()
        self.description_edit = QTextEdit()
        self.description_edit.setMinimumHeight(90)
        self.priority_combo = QComboBox()
        for code, label in PRIORITY_LABELS.items():
            self.priority_combo.addItem(label, code)
        self.group_combo = QComboBox()
        self.group_combo.addItem("—", None)
        for group in services.itsm.list_groups():
            self.group_combo.addItem(group["name"], int(group["group_id"]))
        self.devices_edit = QLineEdit()
        self.devices_edit.setPlaceholderText("Инвентарные номера через запятую")
        self.risk_edit = QLineEdit()
        self.rollback_edit = QLineEdit()
        root.addRow("Тип", self.type_combo)
        root.addRow("Краткое описание", self.title_edit)
        root.addRow("Описание", self.description_edit)
        root.addRow("Приоритет", self.priority_combo)
        root.addRow("Рабочая группа", self.group_combo)
        root.addRow("КЕ", self.devices_edit)
        root.addRow("Риск изменения", self.risk_edit)
        root.addRow("План отката", self.rollback_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Создать")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._create)
        buttons.rejected.connect(self.reject)
        root.addRow(buttons)

    def _create(self) -> None:
        devices = [
            item.strip() for item in self.devices_edit.text().split(",")
            if item.strip()
        ]
        try:
            created = self.services.itsm.create_ticket(
                str(self.type_combo.currentData() or "interaction"),
                self.title_edit.text(),
                self.description_edit.toPlainText(),
                priority=str(self.priority_combo.currentData() or "medium"),
                assignment_group_id=self.group_combo.currentData(),
                change_risk=self.risk_edit.text(),
                rollback_plan=self.rollback_edit.text(),
                devices=devices,
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Тикет", str(exc))
            return
        self.created_number = str(created["ticket_number"])
        self.accept()
