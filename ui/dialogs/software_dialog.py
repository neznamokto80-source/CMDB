"""Окна программ, лицензий и установки лицензии на устройство.

Формы устроены как формы техники: сохранить и отмена, проверка полей
сервисом, дата — календарь в виде ДД/ММ/ГГГГ.
"""
from __future__ import annotations

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
)

from services.license_service import KINDS
from ui.dialogs.changes_dialog import (
    ReviewField,
    diff_fields,
    review_changes,
    snapshot,
)
from utils.errors import CmdbError


def _qdate_from_iso(value) -> QDate:
    """ГГГГ-ММ-ДД или ДД/ММ/ГГГГ → QDate (пустое — 01.01.2000)."""
    text = str(value or "").strip()
    if not text:
        return QDate(2000, 1, 1)
    for fmt in ("dd/MM/yyyy", "yyyy-MM-dd", "dd.MM.yyyy"):
        parsed = QDate.fromString(text[:10], fmt)
        if parsed.isValid():
            return parsed
    return QDate(2000, 1, 1)


class SoftwareDialog(QDialog):
    """Добавление и изменение программы."""

    def __init__(self, services, item: dict | None = None, parent=None):
        super().__init__(parent)
        self.services = services
        self.item = item
        self.setWindowTitle(
            f"Изменение программы: {item.get('name')}" if item else "Новая программа"
        )
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        form = QFormLayout()
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("Например: Windows 11 Pro")
        self.vendor_edit = QLineEdit(self)
        self.vendor_edit.setPlaceholderText("Например: Microsoft")
        self.kind_combo = QComboBox(self)
        for value, label in KINDS:
            self.kind_combo.addItem(label, value)
        self.notes_edit = QLineEdit(self)
        self.notes_edit.setPlaceholderText("Необязательно")
        if item is not None:
            self.name_edit.setText(str(item.get("name") or ""))
            self.vendor_edit.setText(str(item.get("vendor") or ""))
            index = self.kind_combo.findData(str(item.get("kind") or "other"))
            self.kind_combo.setCurrentIndex(index if index >= 0 else 0)
            self.notes_edit.setText(str(item.get("notes") or ""))
        form.addRow("Название *", self.name_edit)
        form.addRow("Изготовитель", self.vendor_edit)
        form.addRow("Вид", self.kind_combo)
        form.addRow("Примечание", self.notes_edit)
        layout.addLayout(form)
        self._initial_values = snapshot(self._review_fields())

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Проверить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.review)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _review_fields(self) -> list[ReviewField]:
        """Поля программы для окна изменений."""
        return [
            ReviewField("name", "Название", widget=self.name_edit),
            ReviewField("vendor", "Изготовитель", widget=self.vendor_edit),
            ReviewField("kind", "Вид", widget=self.kind_combo),
            ReviewField("notes", "Примечание", widget=self.notes_edit),
        ]

    def review(self) -> None:
        """Показывает изменения и сохраняет после подтверждения."""
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self.accept()

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        name = self.name_edit.text().strip()
        vendor = self.vendor_edit.text().strip()
        kind = str(self.kind_combo.currentData() or "other")
        notes = self.notes_edit.text().strip()
        if not name:
            QMessageBox.information(self, "Программа", "Укажите название программы.")
            return
        try:
            if self.item is not None:
                self.services.licenses.update_software(
                    int(self.item["software_id"]), name, vendor, kind, notes
                )
            else:
                self.services.licenses.add_software(
                    name, vendor, kind, notes, user=self.services.user
                )
        except CmdbError as exc:
            QMessageBox.warning(self, "Программа не сохранена", str(exc))
            return
        QDialog.accept(self)


class LicenseDialog(QDialog):
    """Добавление и изменение лицензии."""

    def __init__(self, services, item: dict | None = None,
                 software_id: int | None = None, parent=None):
        super().__init__(parent)
        self.services = services
        self.item = item
        self.setWindowTitle(
            f"Изменение лицензии: {item.get('software')}"
            if item else "Новая лицензия"
        )
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        form = QFormLayout()
        self.software_combo = QComboBox(self)
        self.software_combo.setMinimumWidth(320)
        programs = services.licenses.software()
        for program in programs:
            label = str(program.get("name") or "")
            if program.get("vendor"):
                label += f" ({program['vendor']})"
            self.software_combo.addItem(label, int(program["software_id"]))
        if software_id is not None:
            index = self.software_combo.findData(int(software_id))
            if index >= 0:
                self.software_combo.setCurrentIndex(index)
        self.key_edit = QLineEdit(self)
        self.key_edit.setPlaceholderText("Необязательно")
        self.seats_spin = QSpinBox(self)
        self.seats_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.seats_spin.setRange(0, 100000)
        self.seats_spin.setValue(1)
        self.until_edit = QDateEdit(self)
        self.until_edit.setCalendarPopup(True)
        self.until_edit.setDisplayFormat("dd/MM/yyyy")
        self.until_edit.setMinimumDate(QDate(2000, 1, 1))
        self.until_edit.setSpecialValueText("Не указана")
        self.until_edit.setDate(QDate(2000, 1, 1))
        self.notes_edit = QLineEdit(self)
        self.notes_edit.setPlaceholderText("Необязательно")

        if item is not None:
            index = self.software_combo.findData(int(item.get("software_id") or 0))
            if index >= 0:
                self.software_combo.setCurrentIndex(index)
            self.key_edit.setText(str(item.get("license_key") or ""))
            self.seats_spin.setValue(int(item.get("seats") or 0))
            self.until_edit.setDate(_qdate_from_iso(item.get("valid_until")))
            self.notes_edit.setText(str(item.get("notes") or ""))

        form.addRow("Программа *", self.software_combo)
        form.addRow("Ключ", self.key_edit)
        form.addRow("Оплачено мест", self.seats_spin)
        form.addRow("Действует до", self.until_edit)
        form.addRow("Примечание", self.notes_edit)
        layout.addLayout(form)

        hint = QLabel("Дата срока — в виде ДД/ММ/ГГГГ. Пустая дата — без срока.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self._initial_values = snapshot(self._review_fields())

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Проверить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.review)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _review_fields(self) -> list[ReviewField]:
        """Поля лицензии для окна изменений."""
        return [
            ReviewField("software", "Программа", widget=self.software_combo),
            ReviewField("key", "Ключ", widget=self.key_edit),
            ReviewField("seats", "Оплачено мест", widget=self.seats_spin),
            ReviewField("until", "Действует до", widget=self.until_edit),
            ReviewField("notes", "Примечание", widget=self.notes_edit),
        ]

    def review(self) -> None:
        """Показывает изменения и сохраняет после подтверждения."""
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self.accept()

    def _until_text(self) -> str:
        if self.until_edit.date() == QDate(2000, 1, 1):
            return ""
        return self.until_edit.date().toString("dd/MM/yyyy")

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        software_id = self.software_combo.currentData()
        if not software_id:
            QMessageBox.information(self, "Лицензия", "Выберите программу.")
            return
        try:
            if self.item is not None:
                self.services.licenses.update_license(
                    int(self.item["license_id"]), int(software_id),
                    self.key_edit.text().strip(), int(self.seats_spin.value()),
                    self._until_text(),
                    str(self.item.get("purchase_date") or ""),
                    self.notes_edit.text().strip(),
                )
            else:
                self.services.licenses.add_license(
                    int(software_id), self.key_edit.text().strip(),
                    int(self.seats_spin.value()), self._until_text(),
                    notes=self.notes_edit.text().strip(),
                    user=self.services.user,
                )
        except CmdbError as exc:
            QMessageBox.warning(self, "Лицензия не сохранена", str(exc))
            return
        QDialog.accept(self)


class DeviceAssignDialog(QDialog):
    """Установка лицензии на устройство: номер из выпадающего списка."""

    def __init__(self, services, license_id: int, parent=None):
        super().__init__(parent)
        self.services = services
        self.license_id = int(license_id)
        self.setWindowTitle("Установить лицензию на устройство")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        form = QFormLayout()
        self.type_combo = QComboBox(self)
        for value, label in (
            ("pc", "ПК"), ("laptop", "Ноутбук"), ("printer", "Принтер"),
            ("monitor", "Монитор"), ("phone", "Телефон"),
        ):
            self.type_combo.addItem(label, value)
        self.device_combo = QComboBox(self)
        self.device_combo.setMinimumWidth(300)
        self.device_combo.setEditable(True)
        self.device_combo.setInsertPolicy(QComboBox.NoInsert)
        self.type_combo.currentIndexChanged.connect(self._reload_devices)
        form.addRow("Вид техники", self.type_combo)
        form.addRow("Инвентарный номер", self.device_combo)
        layout.addLayout(form)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        layout.addWidget(self.hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Установить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._reload_devices()

    def _reload_devices(self) -> None:
        device_type = str(self.type_combo.currentData() or "pc")
        numbers = self.services.licenses.device_numbers(device_type)
        self.device_combo.clear()
        for number in numbers:
            self.device_combo.addItem(number, number)
        if numbers:
            self.hint.setText(
                f"Свободных номеров: {len(numbers)}. Выберите устройство из списка."
            )
        else:
            self.hint.setText(
                "Устройств этого вида в базе нет. Добавьте технику или введите номер."
            )

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        device_type = str(self.type_combo.currentData() or "pc")
        number = self.device_combo.currentText().strip().upper()
        if not number:
            QMessageBox.information(
                self, "Лицензия", "Выберите инвентарный номер из списка."
            )
            return
        try:
            self.services.licenses.assign(
                self.license_id, device_type, number,
                user=self.services.user,
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Лицензия не установлена", str(exc))
            return
        QDialog.accept(self)


__all__ = ["SoftwareDialog", "LicenseDialog", "DeviceAssignDialog"]
