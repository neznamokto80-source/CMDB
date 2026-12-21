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
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from PyQt5.QtCore import Qt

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
        self.licenses_button = QPushButton("Лицензии", self)
        self.licenses_button.setObjectName("secondary")
        self.licenses_button.setEnabled(self.item is not None)
        self.licenses_button.clicked.connect(self.open_licenses)
        layout.addWidget(self.licenses_button)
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

    def open_licenses(self) -> None:
        if self.item is None:
            return
        from ui.dialogs.software_dialog import ProgramLicensesDialog

        ProgramLicensesDialog(
            self.services, int(self.item["software_id"]), self
        ).exec_()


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
    """Установка лицензии на устройство или изменение установки.

    assignment — существующая привязка: окно меняет лицензию или устройство.
    license_id — заранее выбранная лицензия; software_id — только лицензии
    выбранной программы (для установки из блока устройств).
    """

    TYPES = (
        ("pc", "ПК"), ("laptop", "Ноутбук"), ("printer", "Принтер"),
        ("monitor", "Монитор"), ("phone", "Телефон"),
    )

    def __init__(self, services, license_id: int | None = None, parent=None,
                 assignment: dict | None = None,
                 software_id: int | None = None):
        super().__init__(parent)
        self.services = services
        self.assignment = dict(assignment) if assignment else None
        if license_id:
            self.license_id = int(license_id)
        elif self.assignment:
            self.license_id = int(self.assignment["license_id"])
        else:
            self.license_id = None
        self.setWindowTitle(
            "Изменить установку лицензии" if self.assignment
            else "Установить лицензию на устройство"
        )
        self.setMinimumWidth(500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        form = QFormLayout()
        self.license_combo = QComboBox(self)
        self.license_combo.setMinimumWidth(380)
        try:
            licenses = services.licenses.licenses(software_id)
        except CmdbError:
            licenses = []
        for item in licenses:
            key = _mask_key(item.get("license_key")) or "без ключа"
            self.license_combo.addItem(
                f"{item.get('software') or ''} — {key} "
                f"(свободно {item.get('free')})",
                int(item["license_id"]),
            )
        if self.license_id is not None:
            index = self.license_combo.findData(self.license_id)
            if index >= 0:
                self.license_combo.setCurrentIndex(index)
        self.type_combo = QComboBox(self)
        for value, label in self.TYPES:
            self.type_combo.addItem(label, value)
        if self.assignment:
            index = self.type_combo.findData(
                str(self.assignment.get("device_type") or "pc")
            )
            if index >= 0:
                self.type_combo.setCurrentIndex(index)
        self.device_combo = QComboBox(self)
        self.device_combo.setMinimumWidth(300)
        self.device_combo.setEditable(True)
        self.device_combo.setInsertPolicy(QComboBox.NoInsert)
        self._initial_number = str(
            (self.assignment or {}).get("inventory_no") or ""
        )
        self.type_combo.currentIndexChanged.connect(self._reload_devices)
        form.addRow("Лицензия", self.license_combo)
        form.addRow("Вид техники", self.type_combo)
        form.addRow("Инвентарный номер", self.device_combo)
        layout.addLayout(form)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        layout.addWidget(self.hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText(
            "Сохранить" if self.assignment else "Установить"
        )
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Ok).setEnabled(bool(licenses))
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
        if self._initial_number:
            index = self.device_combo.findText(self._initial_number)
            if index >= 0:
                self.device_combo.setCurrentIndex(index)
            else:
                self.device_combo.setEditText(self._initial_number)
            self._initial_number = ""
        if numbers:
            self.hint.setText(
                f"Доступных номеров: {len(numbers)}. "
                "Выберите устройство из списка."
            )
        else:
            self.hint.setText(
                "Устройств этого вида в базе нет. Добавьте технику или введите номер."
            )

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        chosen = self.license_combo.currentData()
        if not chosen:
            QMessageBox.information(self, "Лицензия", "Выберите лицензию.")
            return
        device_type = str(self.type_combo.currentData() or "pc")
        number = self.device_combo.currentText().strip().upper()
        if not number:
            QMessageBox.information(
                self, "Лицензия", "Выберите инвентарный номер из списка."
            )
            return
        try:
            if self.assignment:
                self.services.licenses.update_assignment(
                    int(self.assignment["license_device_id"]),
                    int(chosen), device_type, number,
                )
            else:
                self.services.licenses.assign(
                    int(chosen), device_type, number,
                    user=self.services.user,
                )
        except CmdbError as exc:
            title = ("Установка не сохранена" if self.assignment
                     else "Лицензия не установлена")
            QMessageBox.warning(self, title, str(exc))
            return
        QDialog.accept(self)


__all__ = ["SoftwareDialog", "LicenseDialog", "DeviceAssignDialog"]


def _mask_key(value) -> str:
    """Маскирует ключ лицензии, оставляя только последние символы."""
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 4:
        return "•" * len(text)
    return "•" * (len(text) - 4) + text[-4:]


class ProgramLicensesDialog(QDialog):
    """Список лицензий одной программы и действия с ними."""

    COLUMNS = (
        ("license_key", "Ключ"),
        ("seats", "Мест всего"),
        ("used", "Занято"),
        ("valid_until", "Срок действия"),
        ("is_active", "Активна"),
        ("notes", "Примечание"),
    )

    def __init__(self, services, software_id: int, parent=None):
        super().__init__(parent)
        self.services = services
        self.software_id = int(software_id)
        program = None
        for item in services.licenses.software():
            if int(item["software_id"]) == self.software_id:
                program = item
                break
        name = str((program or {}).get("name") or "")
        self.setWindowTitle(f"Лицензии: {name}" if name else "Лицензии")
        self.resize(760, 420)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        from PyQt5.QtWidgets import QAbstractItemView

        self.table = QTableWidget(0, len(self.COLUMNS), self)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setHorizontalHeaderLabels([label for _key, label in self.COLUMNS])
        root.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.add_button = QPushButton("Добавить")
        self.add_button.setObjectName("primary")
        self.add_button.clicked.connect(self.add_license)
        self.edit_button = QPushButton("Изменить")
        self.edit_button.setObjectName("secondary")
        self.edit_button.clicked.connect(self.edit_license)
        self.remove_button = QPushButton("Удалить")
        self.remove_button.setObjectName("danger")
        self.remove_button.clicked.connect(self.remove_license)
        self.assign_button = QPushButton("Привязать устройство")
        self.assign_button.setObjectName("secondary")
        self.assign_button.clicked.connect(self.assign_device)
        self.unassign_button = QPushButton("Освободить устройство")
        self.unassign_button.setObjectName("secondary")
        self.unassign_button.clicked.connect(self.unassign_device)
        close_button = QPushButton("Закрыть")
        close_button.setObjectName("secondary")
        close_button.clicked.connect(self.accept)
        for button in (
            self.add_button, self.edit_button, self.remove_button,
            self.assign_button, self.unassign_button, close_button,
        ):
            buttons.addWidget(button)
        root.addLayout(buttons)

    def refresh(self) -> None:
        items = [
            item for item in self.services.licenses.licenses(self.software_id)
        ]
        self.items = items
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            values = {
                "license_key": _mask_key(item.get("license_key")),
                "seats": item.get("seats"),
                "used": item.get("used"),
                "valid_until": item.get("valid_until") or "",
                "is_active": "да" if item.get("is_active") else "нет",
                "notes": item.get("notes") or "",
            }
            for column, (name, _label) in enumerate(self.COLUMNS):
                self.table.setItem(
                    row, column, QTableWidgetItem(str(values.get(name) or ""))
                )
            if row == 0:
                pass
        from ui.tablefit import fit_columns

        fit_columns(self.table)

    def _selected(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(getattr(self, "items", [])):
            return None
        return self.items[row]

    def add_license(self) -> None:
        if LicenseDialog(
            self.services, None, software_id=self.software_id, parent=self
        ).exec_() == LicenseDialog.Accepted:
            self.refresh()

    def edit_license(self) -> None:
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        if LicenseDialog(self.services, item, parent=self).exec_() == LicenseDialog.Accepted:
            self.refresh()

    def remove_license(self) -> None:
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        if QMessageBox.question(
            self, "Удаление лицензии", "Удалить выбранную лицензию?"
        ) != QMessageBox.Yes:
            return
        try:
            self.services.licenses.remove_license(int(item["license_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось удалить", str(exc))
            return
        self.refresh()

    def assign_device(self) -> None:
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        if DeviceAssignDialog(
            self.services, int(item["license_id"]), self
        ).exec_() == DeviceAssignDialog.Accepted:
            self.refresh()

    def unassign_device(self) -> None:
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        devices = self.services.licenses.devices(int(item["license_id"]))
        if not devices:
            QMessageBox.information(self, "Лицензии", "Нет привязанных устройств.")
            return
        if len(devices) == 1:
            device = devices[0]
        else:
            labels = [
                f"{d['device_type']}: {d['inventory_no']}" for d in devices
            ]
            choice, ok = QInputDialog.getItem(
                self, "Освободить устройство", "Устройство:", labels, 0, False
            )
            if not ok:
                return
            device = devices[labels.index(choice)]
        try:
            self.services.licenses.unassign(int(device["license_device_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось снять", str(exc))
            return
        self.refresh()
