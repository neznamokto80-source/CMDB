"""
Раздел «Программы и лицензии».

Одна строка — одна лицензия: программа, ключ, сколько мест оплачено и сколько
занято, срок действия. Устройства, где стоит лицензия, показываются в
отдельной таблице снизу.

Ключи видны только администратору: раздел читают все, меняет администратор.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PyQt5.QtCore import Qt

from services.license_service import KINDS
from utils.errors import CmdbError
from ui.tablefit import fit_columns

#: Колонки лицензий: подпись и ключ.
LICENSE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("software", "Программа"),
    ("vendor", "Изготовитель"),
    ("license_key", "Ключ"),
    ("seats", "Мест"),
    ("used", "Занято"),
    ("free", "Свободно"),
    ("valid_until", "Действует до"),
)
#: Колонки устройств.
DEVICE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("device_type", "Вид техники"),
    ("inventory_no", "Инвентарный номер"),
    ("assigned_at", "Поставлено"),
)


class SoftwareTab(QWidget):
    """Учёт программ и лицензий."""

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.items: list[dict] = []
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.summary = QLabel("")
        self.summary.setObjectName("hint")
        root.addWidget(self.summary)

        splitter = QSplitter(Qt.Vertical, self)

        self.table = QTableWidget(0, len(LICENSE_COLUMNS), self)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setHorizontalHeaderLabels([label for _key, label in LICENSE_COLUMNS])
        self.table.itemSelectionChanged.connect(self._reload_devices)
        splitter.addWidget(self.table)

        devices_page = QWidget(self)
        devices_layout = QVBoxLayout(devices_page)
        devices_layout.setContentsMargins(0, 8, 0, 0)
        devices_layout.addWidget(QLabel("На каких устройствах стоит лицензия:"))
        self.devices_table = QTableWidget(0, len(DEVICE_COLUMNS), self)
        self.devices_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.devices_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.devices_table.verticalHeader().setVisible(False)
        self.devices_table.horizontalHeader().setStretchLastSection(True)
        self.devices_table.setHorizontalHeaderLabels(
            [label for _key, label in DEVICE_COLUMNS]
        )
        devices_layout.addWidget(self.devices_table, 1)
        splitter.addWidget(devices_page)
        splitter.setSizes([400, 200])
        root.addWidget(splitter, 1)

        buttons = QHBoxLayout()
        self.add_software_button = QPushButton("Добавить программу…")
        self.add_software_button.setObjectName("secondary")
        self.add_software_button.clicked.connect(self.add_software)
        self.add_license_button = QPushButton("Добавить лицензию…")
        self.add_license_button.setObjectName("primary")
        self.add_license_button.clicked.connect(self.add_license)
        self.assign_button = QPushButton("Установить на устройство…")
        self.assign_button.setObjectName("secondary")
        self.assign_button.clicked.connect(self.assign_device)
        self.unassign_button = QPushButton("Снять с устройства")
        self.unassign_button.setObjectName("secondary")
        self.unassign_button.clicked.connect(self.unassign_device)
        self.remove_button = QPushButton("Удалить лицензию")
        self.remove_button.setObjectName("danger")
        self.remove_button.clicked.connect(self.remove_license)
        refresh = QPushButton("Обновить")
        refresh.setObjectName("secondary")
        refresh.clicked.connect(self.refresh)

        for button in (self.add_software_button, self.add_license_button,
                       self.assign_button, self.unassign_button,
                       self.remove_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(refresh)
        root.addLayout(buttons)

        self.apply_role()

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает лицензии и сводку."""
        service = self.services.licenses
        try:
            self.items = service.licenses()
            stats = service.summary()
        except CmdbError as exc:
            QMessageBox.warning(self, "Лицензии", str(exc))
            self.items, stats = [], {}
        if stats:
            self.summary.setText(
                f"Программ: {stats['software']} · лицензий: {stats['licenses']} · "
                f"мест: {stats['seats']} · занято: {stats['used']} · "
                f"свободно: {stats['free']} · истекло: {stats['expired']}"
            )
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            values = dict(item)
            if values.get("expired"):
                values["valid_until"] = f"{values.get('valid_until')} (истекла)"
            for column, (name, _label) in enumerate(LICENSE_COLUMNS):
                self.table.setItem(
                    row, column, QTableWidgetItem(str(values.get(name) or ""))
                )
        fit_columns(self.table)
        self._reload_devices()

    def _selected_license(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.items):
            return None
        return self.items[row]

    def _reload_devices(self) -> None:
        """Показывает устройства выбранной лицензии."""
        item = self._selected_license()
        if item is None:
            self.devices_table.setRowCount(0)
            return
        try:
            devices = self.services.licenses.devices(int(item["license_id"]))
        except CmdbError:
            devices = []
        self.devices_table.setRowCount(len(devices) if devices else 0)
        for row, device in enumerate(devices):
            for column, (name, _label) in enumerate(DEVICE_COLUMNS):
                self.devices_table.setItem(
                    row, column, QTableWidgetItem(str(device.get(name) or ""))
                )
        fit_columns(self.devices_table)

    def apply_role(self) -> None:
        """Менять лицензии может администратор; читать может любой."""
        editable = bool(getattr(self.services, "can_admin", False))
        for button in (self.add_software_button, self.add_license_button,
                       self.assign_button, self.unassign_button,
                       self.remove_button):
            button.setEnabled(editable)
        self.table.setColumnHidden(
            LICENSE_COLUMNS.index(("license_key", "Ключ")), not editable
        )

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def add_software(self) -> None:
        """Добавляет программу в справочник."""
        name, ok = QInputDialog.getText(self, "Новая программа", "Название:")
        if not ok or not str(name).strip():
            return
        vendor, ok = QInputDialog.getText(self, "Новая программа", "Изготовитель:")
        if not ok:
            return
        kind_label, ok = QInputDialog.getItem(
            self, "Новая программа", "Вид:", [label for _value, label in KINDS],
            0, False,
        )
        if not ok:
            return
        kind = next(value for value, label in KINDS if label == kind_label)
        try:
            self.services.licenses.add_software(str(name), str(vendor), kind)
        except CmdbError as exc:
            QMessageBox.warning(self, "Программа не добавлена", str(exc))
            return
        self.refresh()

    def add_license(self) -> None:
        """Добавляет лицензию выбранной или новой программе."""
        programs = self.services.licenses.software()
        if not programs:
            QMessageBox.information(
                self,
                "Лицензии",
                "Сначала добавьте программу кнопкой «Добавить программу…».",
            )
            return
        labels = [f"{item['name']} ({item['vendor'] or '—'})" for item in programs]
        label, ok = QInputDialog.getItem(
            self, "Новая лицензия", "Программа:", labels, 0, False
        )
        if not ok:
            return
        software_id = int(programs[labels.index(label)]["software_id"])
        key, ok = QInputDialog.getText(self, "Новая лицензия", "Ключ (необязательно):")
        if not ok:
            return
        seats, ok = QInputDialog.getInt(
            self, "Новая лицензия", "Оплачено мест:", 1, 0, 100000
        )
        if not ok:
            return
        until, ok = QInputDialog.getText(
            self, "Новая лицензия", "Действует до (ГГГГ-ММ-ДД):"
        )
        if not ok:
            return
        try:
            self.services.licenses.add_license(
                software_id, str(key), int(seats), str(until)
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Лицензия не добавлена", str(exc))
            return
        self.refresh()

    def assign_device(self) -> None:
        """Ставит выбранную лицензию на устройство."""
        item = self._selected_license()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        types = [
            ("pc", "ПК"),
            ("laptop", "Ноутбук"),
            ("printer", "Принтер"),
            ("monitor", "Монитор"),
            ("phone", "Телефон"),
        ]
        type_label, ok = QInputDialog.getItem(
            self, "Установить лицензию", "Вид техники:",
            [label for _value, label in types], 0, False,
        )
        if not ok:
            return
        device_type = next(value for value, label in types if label == type_label)
        number, ok = QInputDialog.getText(
            self, "Установить лицензию", "Инвентарный номер:"
        )
        if not ok or not str(number).strip():
            return
        try:
            self.services.licenses.assign(
                int(item["license_id"]), device_type, str(number)
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Лицензия не установлена", str(exc))
            return
        self.refresh()

    def unassign_device(self) -> None:
        """Снимает лицензию с выбранного устройства."""
        item = self._selected_license()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        row = self.devices_table.currentRow()
        devices = self.services.licenses.devices(int(item["license_id"]))
        if row < 0 or row >= len(devices):
            QMessageBox.information(self, "Лицензии", "Выберите устройство.")
            return
        try:
            self.services.licenses.unassign(
                int(devices[row]["license_device_id"])
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось снять", str(exc))
            return
        self.refresh()

    def remove_license(self) -> None:
        """Удаляет выбранную лицензию."""
        item = self._selected_license()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        if QMessageBox.question(
            self,
            "Удаление лицензии",
            f"Удалить лицензию программы «{item['software']}» "
            f"и её привязки к устройствам?",
        ) != QMessageBox.Yes:
            return
        try:
            self.services.licenses.remove_license(int(item["license_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось удалить", str(exc))
            return
        self.refresh()


__all__ = ["SoftwareTab", "LICENSE_COLUMNS", "DEVICE_COLUMNS"]
