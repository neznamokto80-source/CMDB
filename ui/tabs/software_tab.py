"""
Раздел «Программы и лицензии».

Одна строка — программа с данными лицензии: ключ, места, срок действия.
Программа без лицензии тоже видна в списке: ключ и места пустые, пока
лицензию не заведут. Заведения, изменения и удаления — в отдельных окнах,
как у техники. Устройства лицензии показываются в таблице снизу.

Ключи видны только администратору: раздел читают все, меняет администратор.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PyQt5.QtCore import Qt

from services.license_service import display_date
from utils.errors import CmdbError
from utils.timeutil import parse_iso
from utils.validators import EQUIPMENT_LABELS
from ui.design.widgets import Card, PageHeader, make_button
from ui.tablefit import fit_columns
from ui.dialogs.software_dialog import (
    DeviceAssignDialog,
    LicenseDialog,
    SoftwareDialog,
)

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


def _assigned_text(value) -> str:
    """Момент установки лицензии: ДД/ММ/ГГГГ ЧЧ:ММ."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return parse_iso(text).astimezone().strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return text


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
        root.setSpacing(12)

        self.page_header = PageHeader(
            "Программы и лицензии", "Учёт программ, ключей, мест и устройств", self
        )
        root.addWidget(self.page_header)

        self.summary = QLabel("")
        self.summary.setObjectName("hint")
        root.addWidget(self.summary)

        table_card = Card(self)
        card_layout = QVBoxLayout(table_card)
        card_layout.setContentsMargins(8, 8, 8, 8)
        card_layout.setSpacing(6)
        splitter = QSplitter(Qt.Vertical, table_card)

        self.table = QTableWidget(0, len(LICENSE_COLUMNS), table_card)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setHorizontalHeaderLabels([label for _key, label in LICENSE_COLUMNS])
        self.table.itemSelectionChanged.connect(self._reload_devices)
        self.table.doubleClicked.connect(lambda _index: self.edit_selected())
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
        card_layout.addWidget(splitter, 1)
        root.addWidget(table_card, 1)

        # Два ряда кнопок: программы и лицензии. Иначе текст обрезается.
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.add_software_button = make_button("Добавить программу…", "secondary", parent=self)
        self.add_software_button.clicked.connect(self.add_software)
        self.edit_software_button = make_button("Изменить программу…", "secondary", parent=self)
        self.edit_software_button.clicked.connect(self.edit_software)
        self.remove_software_button = make_button("Удалить программу", "danger", parent=self)
        self.remove_software_button.clicked.connect(self.remove_software)
        self.add_license_button = make_button("Добавить лицензию…", "primary", parent=self)
        self.add_license_button.clicked.connect(self.add_license)
        self.edit_license_button = make_button("Изменить лицензию…", "secondary", parent=self)
        self.edit_license_button.clicked.connect(self.edit_license)
        self.assign_button = make_button("Установить на устройство…", "secondary", parent=self)
        self.assign_button.clicked.connect(self.assign_device)
        self.unassign_button = make_button("Снять с устройства", "secondary", parent=self)
        self.unassign_button.clicked.connect(self.unassign_device)
        self.remove_button = make_button("Удалить лицензию", "danger", parent=self)
        self.remove_button.clicked.connect(self.remove_license)
        self.licenses_button = make_button("Лицензии", "secondary", parent=self)
        self.licenses_button.clicked.connect(self.open_licenses)
        for button in (
            self.add_software_button, self.edit_software_button,
            self.remove_software_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch(1)
        root.addLayout(buttons)

        license_buttons = QHBoxLayout()
        license_buttons.setSpacing(6)
        for button in (
            self.add_license_button, self.edit_license_button,
            self.assign_button, self.unassign_button, self.remove_button,
        ):
            license_buttons.addWidget(button)
        license_buttons.addStretch(1)
        root.addLayout(license_buttons)

        self.apply_role()

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает программы, лицензии и сводку."""
        service = self.services.licenses
        try:
            licenses = service.licenses()
            programs = service.software()
            stats = service.summary()
        except CmdbError as exc:
            QMessageBox.warning(self, "Лицензии", str(exc))
            licenses, programs, stats = [], [], {}
        by_software: dict[int, list[dict]] = {}
        for license_item in licenses:
            by_software.setdefault(int(license_item["software_id"]), []).append(
                license_item
            )
        rows: list[dict] = []
        for program in programs:
            software_id = int(program["software_id"])
            program_licenses = by_software.get(software_id) or []
            if not program_licenses:
                rows.append({
                    "software_id": software_id,
                    "software": str(program.get("name") or ""),
                    "vendor": str(program.get("vendor") or ""),
                    "kind": str(program.get("kind") or ""),
                    "license_id": None,
                    "license_key": "",
                    "seats": "",
                    "used": "",
                    "free": "",
                    "valid_until": "",
                    "expired": False,
                })
            else:
                for license_item in program_licenses:
                    item = dict(license_item)
                    item["software_id"] = software_id
                    item["software"] = str(program.get("name") or "")
                    item["kind"] = str(program.get("kind") or "")
                    rows.append(item)
        rows.sort(key=lambda item: (
            str(item.get("software") or "").casefold(),
            str(item.get("valid_until") or ""),
        ))
        self.items = rows
        if stats:
            self.summary.setText(
                f"Программ: {stats['software']} · лицензий: {stats['licenses']} · "
                f"мест: {stats['seats']} · занято: {stats['used']} · "
                f"свободно: {stats['free']} · истекло: {stats['expired']}"
            )
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            values = dict(item)
            values["valid_until"] = display_date(item.get("valid_until") or "")
            if item.get("expired"):
                values["valid_until"] = f"{values['valid_until']} (истекла)"
            for column, (name, _label) in enumerate(LICENSE_COLUMNS):
                value = values.get(name)
                cell = QTableWidgetItem("" if value is None else str(value))
                if column == 0:
                    cell.setData(Qt.UserRole, item)
                self.table.setItem(row, column, cell)
        fit_columns(self.table)
        self._reload_devices()

    def _selected_item(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        row = rows[0].row()
        if row < 0 or row >= len(self.items):
            return None
        return self.items[row]

    def _selected_license(self) -> dict | None:
        item = self._selected_item()
        if item is None or not item.get("license_id"):
            return None
        return item

    def _program_item(self, software_id: int) -> dict | None:
        try:
            for program in self.services.licenses.software():
                if int(program["software_id"]) == int(software_id):
                    return dict(program)
        except CmdbError:
            return None
        return None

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
                value = device.get(name)
                if name == "device_type":
                    value = EQUIPMENT_LABELS.get(str(value or ""), value)
                elif name == "assigned_at":
                    value = _assigned_text(value)
                self.devices_table.setItem(
                    row, column, QTableWidgetItem(str(value or ""))
                )
        fit_columns(self.devices_table)

    def apply_role(self) -> None:
        """Менять лицензии может администратор; читать может любой."""
        editable = bool(getattr(self.services, "can_admin", False))
        for button in (
            self.add_software_button, self.edit_software_button,
            self.remove_software_button, self.add_license_button,
            self.edit_license_button, self.assign_button,
            self.unassign_button, self.remove_button,
            self.licenses_button,
        ):
            button.setEnabled(editable)
        self.table.setColumnHidden(
            LICENSE_COLUMNS.index(("license_key", "Ключ")), not editable
        )

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def add_software(self) -> None:
        """Добавляет программу: она сразу появляется в списке."""
        if SoftwareDialog(self.services, None, self).exec_() == SoftwareDialog.Accepted:
            self.refresh()

    def edit_software(self) -> None:
        """Изменяет выбранную программу в новом окне."""
        item = self._selected_item()
        if item is None:
            QMessageBox.information(self, "Программы", "Выберите строку.")
            return
        program = self._program_item(int(item["software_id"]))
        if program is None:
            QMessageBox.warning(self, "Программы", "Программа не найдена.")
            return
        if SoftwareDialog(self.services, program, self).exec_() == SoftwareDialog.Accepted:
            self.refresh()

    def remove_software(self) -> None:
        """Удаляет выбранную программу и её лицензии."""
        item = self._selected_item()
        if item is None:
            QMessageBox.information(self, "Программы", "Выберите строку.")
            return
        software_id = int(item["software_id"])
        name = str(item.get("software") or "")
        if QMessageBox.question(
            self,
            "Удаление программы",
            f"Удалить программу «{name}» и все её лицензии?",
        ) != QMessageBox.Yes:
            return
        try:
            self.services.licenses.remove_software(software_id)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось удалить", str(exc))
            return
        self.refresh()

    def edit_selected(self) -> None:
        """Двойной клик: лицензия — окно лицензии, программа — окно программы."""
        if self._selected_license() is not None:
            self.edit_license()
        else:
            self.edit_software()

    def open_licenses(self) -> None:
        """Открывает окно лицензий выбранной программы."""
        item = self._selected_item()
        if item is None:
            QMessageBox.information(self, "Программы", "Выберите строку.")
            return
        from ui.dialogs.software_dialog import ProgramLicensesDialog

        ProgramLicensesDialog(
            self.services, int(item["software_id"]), self
        ).exec_()
        self.refresh()

    def add_license(self) -> None:
        """Добавляет лицензию в отдельном окне."""
        programs = self.services.licenses.software()
        if not programs:
            QMessageBox.information(
                self,
                "Лицензии",
                "Сначала добавьте программу кнопкой «Добавить программу…».",
            )
            return
        item = self._selected_item()
        software_id = int(item["software_id"]) if item else None
        if LicenseDialog(
            self.services, None, software_id=software_id, parent=self
        ).exec_() == LicenseDialog.Accepted:
            self.refresh()

    def edit_license(self) -> None:
        """Изменяет выбранную лицензию в отдельном окне."""
        item = self._selected_license()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        if LicenseDialog(self.services, item, parent=self).exec_() == LicenseDialog.Accepted:
            self.refresh()

    def assign_device(self) -> None:
        """Ставит выбранную лицензию на устройство: номер из списка."""
        item = self._selected_license()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        if DeviceAssignDialog(
            self.services, int(item["license_id"]), self
        ).exec_() == DeviceAssignDialog.Accepted:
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
