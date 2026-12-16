"""
Привязка и отвязка оборудования (РМ — техника).

Слева выбирается рабочее место и тип техники, справа — свободное устройство
этого типа. Внизу показаны все устройства этого типа, уже размещённые на РМ:
можно добавить второе, третье устройство и снять любое из них.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from services import AppServices
from utils.errors import CmdbError
from utils.fields import equipment_options
from utils.validators import EQUIPMENT_LABELS


class LinkDialog(QDialog):
    """Диалог работы со связью РМ и устройства."""

    def __init__(
        self,
        services: AppServices,
        workplace_code: str = "",
        parent=None,
        equipment_type: str = "",
        equipment_no: str = "",
    ):
        super().__init__(parent)
        self.services = services
        self._preset_no = (equipment_no or "").strip().upper()
        self.setWindowTitle("Размещение оборудования")
        self.resize(600, 380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        group = QGroupBox("Параметры связи")
        form = QFormLayout(group)
        form.setContentsMargins(16, 12, 16, 12)

        self.workplace_combo = QComboBox(self)
        for code, label in services.workplaces.choices():
            self.workplace_combo.addItem(label, code)
        if workplace_code:
            index = self.workplace_combo.findData(workplace_code.strip().upper())
            if index >= 0:
                self.workplace_combo.setCurrentIndex(index)

        self.type_combo = QComboBox(self)
        for value, label in equipment_options():
            self.type_combo.addItem(label, value)
        if equipment_type:
            index = self.type_combo.findData(equipment_type)
            if index >= 0:
                self.type_combo.setCurrentIndex(index)

        self.device_combo = QComboBox(self)
        # В списке видно номер и модель: по одному номеру устройство
        # не опознать. Выпадающий список шире поля, чтобы текст не обрезался.
        self.device_combo.setMinimumWidth(320)
        self.device_combo.setMinimumContentsLength(40)
        self.device_combo.view().setMinimumWidth(420)
        self.comment_edit = QLineEdit(self)
        self.comment_edit.setPlaceholderText("Необязательный комментарий")

        form.addRow("Рабочее место", self.workplace_combo)
        form.addRow("Тип оборудования", self.type_combo)
        form.addRow("Устройство", self.device_combo)
        form.addRow("Комментарий", self.comment_edit)
        layout.addWidget(group)

        self.current_combo = QComboBox(self)
        current_group = QGroupBox("Размещено на РМ")
        current_form = QFormLayout(current_group)
        current_form.setContentsMargins(16, 12, 16, 12)
        current_form.addRow("Устройства", self.current_combo)
        layout.addWidget(current_group)

        self.current_label = QLabel("")
        self.current_label.setObjectName("hint")
        layout.addWidget(self.current_label)
        layout.addStretch(1)

        buttons_row = QHBoxLayout()
        self.attach_button = QPushButton("Установить")
        self.attach_button.setObjectName("primary")
        self.attach_button.clicked.connect(self._attach)
        self.detach_button = QPushButton("Снять выбранное")
        self.detach_button.setObjectName("danger")
        self.detach_button.clicked.connect(self._detach)
        buttons_row.addWidget(self.attach_button)
        buttons_row.addWidget(self.detach_button)
        buttons_row.addStretch(1)

        close_box = QDialogButtonBox(QDialogButtonBox.Close, self)
        close_box.button(QDialogButtonBox.Close).setText("Закрыть")
        close_box.rejected.connect(self.reject)
        buttons_row.addWidget(close_box)
        layout.addLayout(buttons_row)

        self.workplace_combo.currentIndexChanged.connect(self._refresh_state)
        self.type_combo.currentIndexChanged.connect(self._refresh_state)
        self._refresh_state()

    # ------------------------------------------------------------------ #
    #  Состояние
    # ------------------------------------------------------------------ #
    def _workplace(self) -> str:
        return str(self.workplace_combo.currentData() or "")

    def _equipment_type(self) -> str:
        return str(self.type_combo.currentData() or "pc")

    def _refresh_state(self) -> None:
        """Обновляет свободные устройства и список размещённых на РМ."""
        workplace = self._workplace()
        equipment_type = self._equipment_type()

        self.device_combo.clear()
        free = self.services.links.free_equipment(equipment_type)
        for device in free:
            label = str(device["inventory_no"])
            if device.get("model"):
                label += f" — {device['model']}"
            self.device_combo.addItem(label, str(device["inventory_no"]))
        if self._preset_no:
            index = self.device_combo.findData(self._preset_no)
            if index >= 0:
                self.device_combo.setCurrentIndex(index)

        self.current_combo.clear()
        placed = self.services.workplaces.devices(workplace) if workplace else []
        placed = [
            link for link in placed if str(link["equipment_type"]) == equipment_type
        ]
        self.current_combo.setMinimumContentsLength(40)
        self.current_combo.view().setMinimumWidth(420)
        for link in placed:
            text = str(link["equipment_no"])
            if link.get("model"):
                text += f" — {link['model']}"
            if link.get("comment"):
                text += f" ({link['comment']})"
            self.current_combo.addItem(text, int(link["row_id"]))

        label = EQUIPMENT_LABELS.get(equipment_type, equipment_type)
        if not workplace:
            self.current_label.setText("Нет рабочих мест: сначала создайте РМ.")
        elif placed:
            self.current_label.setText(
                f"На РМ {workplace} размещено устройств типа «{label}»: {len(placed)}. "
                "Можно добавить ещё одно."
            )
        else:
            self.current_label.setText(
                f"На РМ {workplace} нет устройств типа «{label}»."
            )

        self.detach_button.setEnabled(bool(placed))
        self.attach_button.setEnabled(bool(free) and bool(workplace))

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def _attach(self) -> None:
        workplace = self._workplace()
        equipment_type = self._equipment_type()
        number = self.device_combo.currentData()
        if not workplace or not number:
            QMessageBox.information(
                self, "Размещение", "Выберите рабочее место и устройство."
            )
            return
        # Устройство стоит только на одном РМ: если оно уже размещено
        # в другом месте, предлагаем перенести его, а не отказываем молча.
        owner = self.services.links.owner_of(equipment_type, str(number))
        if owner and str(owner["workplace_code"]).strip().upper() != workplace.strip().upper():
            question = (
                f"Устройство {number} уже размещено на РМ {owner['workplace_code']}.\n"
                f"Перенести его на РМ {workplace}?"
            )
            if QMessageBox.question(
                self, "Перенос устройства", question
            ) != QMessageBox.Yes:
                return
            try:
                self.services.links.detach_by_row(
                    int(owner["row_id"]), self.services.user
                )
            except CmdbError as exc:
                QMessageBox.warning(self, "Не удалось перенести", str(exc))
                return
        try:
            self.services.links.attach(
                workplace,
                equipment_type,
                str(number),
                self.comment_edit.text().strip(),
                self.services.user,
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось разместить", str(exc))
            return
        self._preset_no = ""
        self.comment_edit.clear()
        self._refresh_state()
        self.accept()

    def _detach(self) -> None:
        workplace = self._workplace()
        row_id = self.current_combo.currentData()
        if not workplace or row_id is None:
            return
        question = (
            f"Снять устройство «{self.current_combo.currentText()}» с РМ {workplace}?\n"
            "История размещения сохранится."
        )
        if QMessageBox.question(self, "Снять оборудование", question) != QMessageBox.Yes:
            return
        try:
            self.services.links.detach_by_row(int(row_id), self.services.user)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось снять", str(exc))
            return
        self._refresh_state()
        self.accept()
