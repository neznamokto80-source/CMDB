"""
Добавление аксессуара в комплект устройства.

Выбирается тип и свободное устройство этого типа. Список свободных — это
техника, которая ещё не входит ни в один комплект.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from utils.errors import CmdbError
from utils.fields import equipment_options
from utils.validators import EQUIPMENT_LABELS


class KitDialog(QDialog):
    """Выбор аксессуара для комплекта."""

    def __init__(self, services, device_type: str, device_no: str, parent=None):
        super().__init__(parent)
        self.services = services
        self.device_type = device_type
        self.device_no = device_no
        label = EQUIPMENT_LABELS.get(device_type, device_type)
        self.setWindowTitle(f"Комплект: {label} {device_no}")
        self.resize(520, 260)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel(f"Основное устройство: {label} {device_no}"))

        form = QFormLayout()
        self.type_combo = QComboBox(self)
        for value, title in equipment_options():
            if value == device_type:
                continue  # свой тип не добавляем
            self.type_combo.addItem(title, value)
        self.device_combo = QComboBox(self)
        self.comment_edit = QLineEdit(self)
        self.comment_edit.setPlaceholderText("Необязательный комментарий")
        form.addRow("Тип аксессуара", self.type_combo)
        form.addRow("Аксессуар", self.device_combo)
        form.addRow("Комментарий", self.comment_edit)
        layout.addLayout(form)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        layout.addWidget(self.hint)
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Добавить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.type_combo.currentIndexChanged.connect(self._reload_devices)
        self._reload_devices()

    def _part_type(self) -> str:
        return str(self.type_combo.currentData() or "monitor")

    def _reload_devices(self) -> None:
        """Свободные устройства выбранного типа."""
        part_type = self._part_type()
        self.device_combo.clear()
        try:
            items = self.services.kit.free_parts(part_type)
        except Exception:  # noqa: BLE001 - список не должен ломать форму
            items = []
        for item in items:
            text = str(item["inventory_no"])
            if item.get("model"):
                text += f" — {item['model']}"
            self.device_combo.addItem(text, str(item["inventory_no"]))
        if items:
            self.hint.setText("Выберите аксессуар и нажмите «Добавить».")
        else:
            self.hint.setText(
                "Свободных устройств этого типа нет: все уже в комплектах."
            )

    def _save(self) -> None:
        """Добавляет аксессуар; при ошибке диалог остаётся открытым."""
        part_no = self.device_combo.currentData()
        if not part_no:
            QMessageBox.information(self, "Комплект", "Нет свободного аксессуара.")
            return
        try:
            self.services.kit.attach(
                self.device_type,
                self.device_no,
                self._part_type(),
                str(part_no),
                self.comment_edit.text().strip(),
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось добавить", str(exc))
            return
        self.accept()


__all__ = ["KitDialog"]
