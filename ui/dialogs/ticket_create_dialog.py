"""Диалог создания нового тикета из программы."""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QTextEdit,
)

from services import AppServices
from services.itsm_service import PRIORITY_LABELS, TICKET_TYPES
from utils.errors import CmdbError
from utils.validators import EQUIPMENT_LABELS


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
        # Мультивыбор техники: отмечена техника, связанная с создателем.
        self.devices_list = QListWidget()
        self.devices_list.setMinimumHeight(120)
        self.devices_list.setMaximumHeight(180)
        self._load_devices()
        self.risk_edit = QLineEdit()
        self.rollback_edit = QLineEdit()
        root.addRow("Тип", self.type_combo)
        root.addRow("Краткое описание", self.title_edit)
        root.addRow("Описание", self.description_edit)
        root.addRow("Приоритет", self.priority_combo)
        root.addRow("Рабочая группа", self.group_combo)
        root.addRow("КЕ", self.devices_list)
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

    def _load_devices(self) -> None:
        """Заполняет список всей техникой; связанная с создателем — отмечена."""
        login = str(getattr(self.services, "user", "") or "")
        try:
            items = self.services.itsm.ticket_devices(login)
        except CmdbError:
            items = []
        for device in items:
            number = str(device.get("inventory_no") or "")
            name = str(device.get("name") or "")
            kind = EQUIPMENT_LABELS.get(
                str(device.get("device_type") or ""),
                str(device.get("device_type") or ""),
            )
            label = f"{number} {name} ({kind})".replace("  ", " ").strip()
            row = QListWidgetItem(label)
            row.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable
                         | Qt.ItemIsUserCheckable)
            row.setCheckState(
                Qt.Checked if device.get("linked") else Qt.Unchecked
            )
            row.setData(Qt.UserRole, number)
            self.devices_list.addItem(row)

    def selected_devices(self) -> list[str]:
        """Отмеченные инвентарные номера."""
        result = []
        for row in range(self.devices_list.count()):
            item = self.devices_list.item(row)
            if item.checkState() == Qt.Checked:
                result.append(str(item.data(Qt.UserRole) or ""))
        return [value for value in result if value]

    def _create(self) -> None:
        devices = self.selected_devices()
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
