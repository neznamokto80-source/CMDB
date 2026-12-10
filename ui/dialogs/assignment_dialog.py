"""
Выдача техники пользователю.

Пользователь выбирается из справочника выпадающим списком, тип техники —
из перечня, устройство — из актуальных устройств этого типа. Одно и то же
устройство можно выдать нескольким пользователям (сетевой принтер);
повторная выдача тому же человеку запрещена.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from services import AppServices
from utils.errors import CmdbError
from utils.fields import equipment_options, relation_options


class AssignmentDialog(QDialog):
    """Диалог выдачи устройства пользователю."""

    def __init__(
        self,
        services: AppServices,
        user_login: str = "",
        equipment_type: str = "",
        equipment_no: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.services = services
        self._preset_no = (equipment_no or "").strip().upper()
        self.setWindowTitle("Выдача техники пользователю")
        self.resize(560, 260)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        group = QGroupBox("Параметры выдачи")
        form = QFormLayout(group)
        form.setContentsMargins(16, 12, 16, 12)
        form.setSpacing(8)

        self.user_combo = QComboBox(self)
        for value, label in services.users.choices():
            self.user_combo.addItem(label, value)
        if user_login:
            index = self.user_combo.findData(user_login.strip().lower())
            if index >= 0:
                self.user_combo.setCurrentIndex(index)

        self.type_combo = QComboBox(self)
        for value, label in equipment_options():
            self.type_combo.addItem(label, value)
        if equipment_type:
            index = self.type_combo.findData(equipment_type)
            if index >= 0:
                self.type_combo.setCurrentIndex(index)

        self.device_combo = QComboBox(self)

        self.relation_combo = QComboBox(self)
        for value, label in relation_options():
            self.relation_combo.addItem(label, value)

        self.comment_edit = QLineEdit(self)
        self.comment_edit.setPlaceholderText("Необязательный комментарий")

        form.addRow("Пользователь", self.user_combo)
        form.addRow("Тип техники", self.type_combo)
        form.addRow("Устройство", self.device_combo)
        form.addRow("Роль", self.relation_combo)
        form.addRow("Комментарий", self.comment_edit)
        layout.addWidget(group)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Выдать")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.type_combo.currentIndexChanged.connect(self._refresh_devices)
        if not services.users.choices():
            self.hint.setText(
                "Справочник пользователей пуст: сначала добавьте пользователя "
                "на вкладке «Пользователи»."
            )
        self._refresh_devices()

    def _equipment_type(self) -> str:
        return str(self.type_combo.currentData() or "pc")

    def _refresh_devices(self) -> None:
        """Заполняет список актуальных устройств выбранного типа."""
        equipment_type = self._equipment_type()
        self.device_combo.clear()
        for device in self.services.assignments.equipment_choices(equipment_type):
            label = str(device["inventory_no"])
            if device.get("model"):
                label += f" — {device['model']}"
            self.device_combo.addItem(label, str(device["inventory_no"]))
        if self._preset_no:
            index = self.device_combo.findData(self._preset_no)
            if index >= 0:
                self.device_combo.setCurrentIndex(index)

    def _save(self) -> None:
        """Выдаёт технику; при ошибке диалог остаётся открытым."""
        login = self.user_combo.currentData()
        number = self.device_combo.currentData()
        if not login:
            QMessageBox.information(
                self, "Выдача", "Выберите пользователя из справочника."
            )
            return
        if not number:
            QMessageBox.information(
                self, "Выдача", "Выберите устройство для выдачи."
            )
            return
        try:
            self.services.assignments.attach(
                str(login),
                self._equipment_type(),
                str(number),
                str(self.relation_combo.currentData() or "owner"),
                self.comment_edit.text().strip(),
                self.services.user,
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось выдать", str(exc))
            return
        self.accept()
