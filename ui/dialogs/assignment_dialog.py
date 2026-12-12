"""
Выдача техники пользователю.

Пользователь выбирается из справочника выпадающим списком, рабочее место —
из актуальных РМ, тип техники — из перечня, устройство — из актуальных
устройств этого типа. Одно и то же устройство можно выдать нескольким
пользователям (сетевой принтер); повторная выдача тому же человеку
запрещена. Если выбрано рабочее место, устройство сразу ставится на него.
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

        self.workplace_combo = QComboBox(self)
        self.workplace_combo.addItem("— без рабочего места —", "")
        for value, label in services.workplaces.choices():
            self.workplace_combo.addItem(label, value)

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
        form.addRow("Рабочее место", self.workplace_combo)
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
        self.device_combo.currentIndexChanged.connect(self._show_current_place)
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
        self._show_current_place()

    def _show_current_place(self) -> None:
        """Подставляет текущее рабочее место устройства в список."""
        number = str(self.device_combo.currentData() or "")
        if not number:
            return
        owner = self.services.links.owner_of(self._equipment_type(), number)
        if not owner:
            return
        index = self.workplace_combo.findData(str(owner.get("workplace_code") or ""))
        if index >= 0:
            self.workplace_combo.setCurrentIndex(index)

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
        equipment_type = self._equipment_type()
        workplace = str(self.workplace_combo.currentData() or "")
        owner = self.services.links.owner_of(equipment_type, str(number))
        if workplace and owner and str(owner.get("workplace_code")) != workplace:
            QMessageBox.warning(
                self,
                "Рабочее место занято",
                f"Устройство уже стоит на РМ {owner.get('workplace_code')}. "
                "Снимите его с этого РМ или выберите это РМ в списке.",
            )
            return
        placed = False
        try:
            if workplace and not owner:
                self.services.links.attach(
                    workplace, equipment_type, str(number), "", self.services.user
                )
                placed = True
            self.services.assignments.attach(
                str(login),
                equipment_type,
                str(number),
                str(self.relation_combo.currentData() or "owner"),
                self.comment_edit.text().strip(),
                self.services.user,
            )
        except CmdbError as exc:
            if placed:
                self.services.links.detach(
                    workplace, equipment_type, str(number), self.services.user
                )
            QMessageBox.warning(self, "Не удалось выдать", str(exc))
            return
        self.accept()
