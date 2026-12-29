"""
Раздел «Программы и лицензии»: три блока на одном экране.

1. Программы — выбор программы показывает её лицензии (блок 2) и устройства,
   где стоит любая её лицензия (блок 3).
2. Лицензии — выбор лицензии показывает устройства именно этой лицензии.
3. На каких устройствах установлено — строки установок (устройство, программа,
   лицензия). Выбор устройства показывает все его программы и лицензии.

У каждого блока свои кнопки: программы — добавить/изменить/удалить,
лицензии — добавить/изменить/удалить, устройства — установить/изменить/снять.
Списки прокручиваются, все три блока видны одновременно (вертикальный
разделитель). Ключи видит только администратор, меняет — тоже он.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.license_service import display_date
from utils.errors import CmdbError
from utils.timeutil import parse_iso
from utils.validators import EQUIPMENT_LABELS
from ui.design.widgets import Card, FlowLayout, PageHeader, SectionHeader, make_button
from ui.tablefit import fit_columns
from ui.dialogs.software_dialog import (
    DeviceAssignDialog,
    LicenseDialog,
    SoftwareDialog,
    _mask_key,
)

#: Колонки первого блока: программы.
PROGRAM_COLUMNS: tuple[tuple[str, str], ...] = (
    ("name", "Программа"),
    ("vendor", "Изготовитель"),
    ("kind", "Вид"),
    ("licenses", "Лицензий"),
)
#: Колонки второго блока: лицензии.
LICENSE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("software", "Программа"),
    ("vendor", "Изготовитель"),
    ("license_key", "Ключ"),
    ("seats", "Мест"),
    ("used", "Занято"),
    ("free", "Свободно"),
    ("valid_until", "Действует до"),
)
#: Колонки третьего блока: установки на устройствах.
DEVICE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("device_type", "Вид техники"),
    ("inventory_no", "Инвентарный номер"),
    ("software", "Программа"),
    ("license_key", "Лицензия"),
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
    """Учёт программ и лицензий: три блока на одном экране."""

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.programs: list[dict] = []
        self.licenses: list[dict] = []
        self.device_items: list[dict] = []
        self._license_rows: list[dict] = []
        self.selected_software_id: int | None = None
        self.selected_license_id: int | None = None
        self.selected_device_key: tuple[str, str] | None = None
        self._syncing = False
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _make_table(self, columns: tuple[tuple[str, str], ...]) -> QTableWidget:
        table = QTableWidget(0, len(columns), self)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.verticalHeader().setVisible(False)
        table.setWordWrap(True)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table.setHorizontalHeaderLabels([label for _key, label in columns])
        table.setMinimumHeight(70)
        return table

    def _build_block(self, title: str) -> tuple[Card, QLabel, QVBoxLayout, QHBoxLayout]:
        """Карточка блока: заголовок, подпись выбора, место под таблицу и кнопки."""
        block = Card(self)
        layout = QVBoxLayout(block)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(SectionHeader(title, block))
        hint = QLabel("", block)
        hint.setObjectName("hint")
        header.addWidget(hint)
        header.addStretch(1)
        layout.addLayout(header)
        buttons_container = QWidget(block)
        buttons = FlowLayout(buttons_container, margin=0, spacing=6)
        return block, hint, layout, buttons, buttons_container

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.page_header = PageHeader(
            "Программы и лицензии",
            "Программы → лицензии → на каких устройствах установлено",
            self,
        )
        root.addWidget(self.page_header)

        self.summary = QLabel("")
        self.summary.setObjectName("hint")
        root.addWidget(self.summary)

        self.splitter = QSplitter(Qt.Vertical, self)
        self.splitter.setChildrenCollapsible(False)

        # --- Блок 1: программы ---------------------------------------- #
        block1, self.program_hint, layout1, buttons1, buttons_container1 = self._build_block("Программы")
        self.programs_table = self._make_table(PROGRAM_COLUMNS)
        self.programs_table.itemSelectionChanged.connect(self._on_program_selected)
        self.programs_table.doubleClicked.connect(
            lambda _index: self.edit_software()
        )
        layout1.addWidget(self.programs_table, 1)
        self.add_software_button = make_button("Добавить…", "primary", parent=self)
        self.add_software_button.clicked.connect(self.add_software)
        self.edit_software_button = make_button("Изменить…", "secondary", parent=self)
        self.edit_software_button.clicked.connect(self.edit_software)
        self.remove_software_button = make_button("Удалить", "danger", parent=self)
        self.remove_software_button.clicked.connect(self.remove_software)
        for button in (
            self.add_software_button, self.edit_software_button,
            self.remove_software_button,
        ):
            buttons1.addWidget(button)
        layout1.addWidget(buttons_container1)
        self.splitter.addWidget(block1)

        # --- Блок 2: лицензии ----------------------------------------- #
        block2, self.license_hint, layout2, buttons2, buttons_container2 = self._build_block("Лицензии")
        self.licenses_table = self._make_table(LICENSE_COLUMNS)
        self.licenses_table.itemSelectionChanged.connect(self._on_license_selected)
        self.licenses_table.doubleClicked.connect(
            lambda _index: self.edit_license()
        )
        layout2.addWidget(self.licenses_table, 1)
        self.add_license_button = make_button("Добавить…", "primary", parent=self)
        self.add_license_button.clicked.connect(self.add_license)
        self.edit_license_button = make_button("Изменить…", "secondary", parent=self)
        self.edit_license_button.clicked.connect(self.edit_license)
        self.remove_button = make_button("Удалить", "danger", parent=self)
        self.remove_button.clicked.connect(self.remove_license)
        for button in (
            self.add_license_button, self.edit_license_button,
            self.remove_button,
        ):
            buttons2.addWidget(button)
        layout2.addWidget(buttons_container2)
        self.splitter.addWidget(block2)

        # --- Блок 3: на каких устройствах установлено ----------------- #
        block3, self.device_hint, layout3, buttons3, buttons_container3 = self._build_block(
            "На каких устройствах установлено"
        )
        self.devices_table = self._make_table(DEVICE_COLUMNS)
        self.devices_table.itemSelectionChanged.connect(self._on_device_selected)
        self.devices_table.doubleClicked.connect(
            lambda _index: self.edit_device()
        )
        layout3.addWidget(self.devices_table, 1)
        self.device_info = QLabel("")
        self.device_info.setObjectName("hint")
        self.device_info.setWordWrap(True)
        layout3.addWidget(self.device_info)
        self.assign_button = make_button("Установить…", "primary", parent=self)
        self.assign_button.clicked.connect(self.assign_device)
        self.edit_assign_button = make_button("Изменить…", "secondary", parent=self)
        self.edit_assign_button.clicked.connect(self.edit_device)
        self.unassign_button = make_button("Снять", "danger", parent=self)
        self.unassign_button.clicked.connect(self.unassign_device)
        for button in (
            self.assign_button, self.edit_assign_button,
            self.unassign_button,
        ):
            buttons3.addWidget(button)
        layout3.addWidget(buttons_container3)
        self.splitter.addWidget(block3)

        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 1)
        self.splitter.setSizes([220, 240, 280])
        root.addWidget(self.splitter, 1)

        self.apply_role()

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает программы, лицензии, установки и сводку."""
        service = self.services.licenses
        try:
            programs = service.software()
            licenses = service.licenses()
            stats = service.summary()
        except CmdbError as exc:
            QMessageBox.warning(self, "Лицензии", str(exc))
            programs, licenses, stats = [], [], {}
        self.programs = sorted(
            programs, key=lambda item: str(item.get("name") or "").casefold()
        )
        self.licenses = licenses
        program_ids = {int(item["software_id"]) for item in self.programs}
        by_license = {int(item["license_id"]): item for item in self.licenses}
        if self.selected_software_id not in program_ids:
            self.selected_software_id = None
        if self.selected_license_id not in by_license:
            self.selected_license_id = None
        if self.selected_license_id is not None and self.selected_software_id is None:
            self.selected_software_id = int(
                by_license[self.selected_license_id]["software_id"]
            )
        if stats:
            self.summary.setText(
                f"Программ: {stats['software']} · лицензий: {stats['licenses']} · "
                f"мест: {stats['seats']} · занято: {stats['used']} · "
                f"свободно: {stats['free']} · истекло: {stats['expired']}"
            )
        self._render()

    def _fill_table(self, table: QTableWidget,
                    columns: tuple[tuple[str, str], ...],
                    rows: list[dict], values_fn, select_fn) -> None:
        """Заполняет таблицу и выделяет строку по условию select_fn."""
        table.blockSignals(True)
        table.clearSelection()
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            values = values_fn(row)
            for column, (name, _label) in enumerate(columns):
                value = values.get(name)
                cell = QTableWidgetItem("" if value is None else str(value))
                if column == 0:
                    cell.setData(Qt.UserRole, row)
                table.setItem(index, column, cell)
            if select_fn(row):
                table.selectRow(index)
        table.blockSignals(False)

    def _render(self) -> None:
        """Перерисовывает три блока по выбранным программе, лицензии и ПК."""
        service = self.services.licenses
        editable = bool(getattr(self.services, "can_admin", False))
        program = self._selected_program()
        license_item = self._selected_license()

        # Блок 1: программы.
        program_values = {
            "name": lambda item: str(item.get("name") or ""),
            "vendor": lambda item: str(item.get("vendor") or ""),
            "kind": lambda item: str(item.get("kind_label") or item.get("kind") or ""),
            "licenses": lambda item: int(item.get("licenses") or 0),
        }

        def program_cell(item):
            return {key: fn(item) for key, fn in program_values.items()}

        self._fill_table(
            self.programs_table, PROGRAM_COLUMNS, self.programs, program_cell,
            lambda item: int(item["software_id"]) == self.selected_software_id,
        )
        self.program_hint.setText(
            f"Выбрана: {program.get('name')}" if program
            else f"Все программы: {len(self.programs)}"
        )

        # Блок 2: лицензии выбранной программы (или все).
        self._license_rows = sorted(
            [
                item for item in self.licenses
                if self.selected_software_id is None
                or int(item["software_id"]) == self.selected_software_id
            ],
            key=lambda item: (
                str(item.get("software") or "").casefold(),
                str(item.get("valid_until") or ""),
            ),
        )

        def license_cell(item):
            until = display_date(item.get("valid_until") or "")
            if item.get("expired"):
                until = f"{until} (истекла)".strip()
            return {
                "software": str(item.get("software") or ""),
                "vendor": str(item.get("vendor") or ""),
                "license_key": str(item.get("license_key") or ""),
                "seats": item.get("seats"),
                "used": item.get("used"),
                "free": item.get("free"),
                "valid_until": until,
            }

        self._fill_table(
            self.licenses_table, LICENSE_COLUMNS, self._license_rows, license_cell,
            lambda item: int(item["license_id"]) == self.selected_license_id,
        )
        if license_item is not None:
            self.license_hint.setText(
                f"Лицензии программы «{license_item.get('software')}»: "
                f"{len(self._license_rows)}"
            )
        elif program is not None:
            self.license_hint.setText(
                f"Лицензии программы «{program.get('name')}»: "
                f"{len(self._license_rows)}"
            )
        else:
            self.license_hint.setText(f"Все лицензии: {len(self._license_rows)}")

        # Блок 3: установки на устройствах.
        try:
            if self.selected_license_id is not None:
                rows = service.installation_list(license_id=self.selected_license_id)
            elif self.selected_software_id is not None:
                rows = service.installation_list(software_id=self.selected_software_id)
            else:
                rows = service.installation_list()
        except CmdbError:
            rows = []
        self.device_items = rows
        available = {
            (str(item.get("device_type") or ""),
             str(item.get("inventory_no") or ""))
            for item in rows
        }
        if self.selected_device_key not in available:
            self.selected_device_key = None

        def device_cell(item):
            key = str(item.get("license_key") or "")
            return {
                "device_type": EQUIPMENT_LABELS.get(
                    str(item.get("device_type") or ""),
                    str(item.get("device_type") or ""),
                ),
                "inventory_no": str(item.get("inventory_no") or ""),
                "software": str(item.get("software") or ""),
                "license_key": key if editable else _mask_key(key),
                "assigned_at": _assigned_text(item.get("assigned_at")),
            }

        self._fill_table(
            self.devices_table, DEVICE_COLUMNS, self.device_items, device_cell,
            lambda item: (
                str(item.get("device_type") or ""),
                str(item.get("inventory_no") or ""),
            ) == self.selected_device_key,
        )
        if license_item is not None:
            key = _mask_key(license_item.get("license_key"))
            self.device_hint.setText(
                f"Устройства лицензии: {license_item.get('software')}"
                + (f" — {key}" if key else "")
            )
        elif program is not None:
            self.device_hint.setText(
                f"Устройства программы «{program.get('name')}»"
            )
        else:
            self.device_hint.setText(f"Все установки: {len(self.device_items)}")
        self._update_device_info()
        fit_columns(self.programs_table)
        fit_columns(self.licenses_table)
        fit_columns(self.devices_table)
        self.apply_role()

    def _update_device_info(self) -> None:
        """Под таблицей устройств — все программы и лицензии выбранного ПК."""
        if not self.selected_device_key:
            self.device_info.setText("")
            self.device_info.setToolTip("")
            return
        device_type, number = self.selected_device_key
        editable = bool(getattr(self.services, "can_admin", False))
        try:
            installs = self.services.licenses.installations(device_type, number)
        except CmdbError:
            installs = []
        parts = []
        for item in installs:
            key = str(item.get("license_key") or "")
            key_text = key if editable else _mask_key(key)
            parts.append(
                f"{item.get('software') or ''}"
                + (f" ({key_text})" if key_text else " (без ключа)")
            )
        kind = EQUIPMENT_LABELS.get(device_type, device_type)
        text = f"{kind} {number}: " + (
            "; ".join(parts) if parts else "установленных программ нет"
        )
        self.device_info.setText(text)
        self.device_info.setToolTip(text)

    def _selected_program(self) -> dict | None:
        if self.selected_software_id is None:
            return None
        for item in self.programs:
            if int(item["software_id"]) == self.selected_software_id:
                return item
        return None

    def _selected_license(self) -> dict | None:
        if self.selected_license_id is None:
            return None
        for item in self.licenses:
            if int(item["license_id"]) == self.selected_license_id:
                return item
        return None

    def _selected_device_item(self) -> dict | None:
        row = self.devices_table.selectionModel().selectedRows()
        if not row:
            return None
        index = row[0].row()
        if index < 0 or index >= len(self.device_items):
            return None
        return self.device_items[index]

    # ------------------------------------------------------------------ #
    #  Выбор в блоках
    # ------------------------------------------------------------------ #
    def _on_program_selected(self) -> None:
        if self._syncing:
            return
        rows = self.programs_table.selectionModel().selectedRows()
        software_id = None
        if rows:
            index = rows[0].row()
            if 0 <= index < len(self.programs):
                software_id = int(self.programs[index]["software_id"])
        if software_id == self.selected_software_id and self.selected_license_id is None:
            return
        self.selected_software_id = software_id
        self.selected_license_id = None
        self.selected_device_key = None
        self._render()

    def _on_license_selected(self) -> None:
        if self._syncing:
            return
        rows = self.licenses_table.selectionModel().selectedRows()
        item = None
        if rows:
            index = rows[0].row()
            if 0 <= index < len(self._license_rows):
                item = self._license_rows[index]
        if item is None:
            if self.selected_license_id is not None:
                self.selected_license_id = None
                self._render()
            return
        license_id = int(item["license_id"])
        if (license_id == self.selected_license_id
                and self.selected_software_id == int(item["software_id"])):
            return
        self.selected_license_id = license_id
        self.selected_software_id = int(item["software_id"])
        self.selected_device_key = None
        self._render()

    def _on_device_selected(self) -> None:
        if self._syncing:
            return
        item = self._selected_device_item()
        key = None
        if item is not None:
            key = (
                str(item.get("device_type") or ""),
                str(item.get("inventory_no") or ""),
            )
        if key != self.selected_device_key:
            self.selected_device_key = key
            self._update_device_info()

    def apply_role(self) -> None:
        """Менять данные может администратор; читать может любой."""
        editable = bool(getattr(self.services, "can_admin", False))
        for button in (
            self.add_software_button, self.edit_software_button,
            self.remove_software_button, self.add_license_button,
            self.edit_license_button, self.remove_button,
            self.assign_button, self.edit_assign_button, self.unassign_button,
        ):
            button.setEnabled(editable)
        self.licenses_table.setColumnHidden(
            LICENSE_COLUMNS.index(("license_key", "Ключ")), not editable
        )
        self.devices_table.setColumnHidden(
            DEVICE_COLUMNS.index(("license_key", "Лицензия")), not editable
        )

    # ------------------------------------------------------------------ #
    #  Кнопки блока «Программы»
    # ------------------------------------------------------------------ #
    def add_software(self) -> None:
        """Добавляет программу: она сразу появляется в списке."""
        if SoftwareDialog(self.services, None, self).exec_() == SoftwareDialog.Accepted:
            self.refresh()

    def edit_software(self) -> None:
        """Изменяет выбранную программу в новом окне."""
        program = self._selected_program()
        if program is None:
            QMessageBox.information(self, "Программы", "Выберите программу.")
            return
        if SoftwareDialog(self.services, program, self).exec_() == SoftwareDialog.Accepted:
            self.refresh()

    def remove_software(self) -> None:
        """Удаляет выбранную программу и её лицензии."""
        program = self._selected_program()
        if program is None:
            QMessageBox.information(self, "Программы", "Выберите программу.")
            return
        software_id = int(program["software_id"])
        name = str(program.get("name") or "")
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
        self.selected_software_id = None
        self.selected_license_id = None
        self.selected_device_key = None
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Кнопки блока «Лицензии»
    # ------------------------------------------------------------------ #
    def add_license(self) -> None:
        """Добавляет лицензию в отдельном окне."""
        try:
            programs = self.services.licenses.software()
        except CmdbError:
            programs = []
        if not programs:
            QMessageBox.information(
                self,
                "Лицензии",
                "Сначала добавьте программу кнопкой «Добавить…» в блоке «Программы».",
            )
            return
        if LicenseDialog(
            self.services, None, software_id=self.selected_software_id, parent=self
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

    def remove_license(self) -> None:
        """Удаляет выбранную лицензию."""
        item = self._selected_license()
        if item is None:
            QMessageBox.information(self, "Лицензии", "Выберите лицензию.")
            return
        if QMessageBox.question(
            self,
            "Удаление лицензии",
            f"Удалить лицензию программы «{item['software']}»?",
        ) != QMessageBox.Yes:
            return
        try:
            self.services.licenses.remove_license(int(item["license_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось удалить", str(exc))
            return
        self.selected_license_id = None
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Кнопки блока «На каких устройствах установлено»
    # ------------------------------------------------------------------ #
    def assign_device(self) -> None:
        """Ставит лицензию на устройство: лицензия и номер из списков."""
        try:
            licenses = self.services.licenses.licenses()
        except CmdbError:
            licenses = []
        if not licenses:
            QMessageBox.information(
                self,
                "Устройства",
                "Сначала добавьте лицензию в блоке «Лицензии».",
            )
            return
        software_id = None
        if self.selected_license_id is None:
            software_id = self.selected_software_id
        if DeviceAssignDialog(
            self.services, self.selected_license_id, self,
            software_id=software_id,
        ).exec_() == DeviceAssignDialog.Accepted:
            self.refresh()

    def edit_device(self) -> None:
        """Изменяет выбранную установку: лицензию или устройство."""
        item = self._selected_device_item()
        if item is None:
            QMessageBox.information(self, "Устройства", "Выберите установку.")
            return
        if DeviceAssignDialog(
            self.services, parent=self, assignment=item,
        ).exec_() == DeviceAssignDialog.Accepted:
            self.refresh()

    def unassign_device(self) -> None:
        """Снимает лицензию с выбранного устройства."""
        item = self._selected_device_item()
        if item is None:
            QMessageBox.information(self, "Устройства", "Выберите установку.")
            return
        if QMessageBox.question(
            self,
            "Снятие лицензии",
            f"Снять лицензию программы «{item.get('software')}» "
            f"с устройства {item.get('inventory_no')}?",
        ) != QMessageBox.Yes:
            return
        try:
            self.services.licenses.unassign(int(item["license_device_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось снять", str(exc))
            return
        self.refresh()


__all__ = [
    "SoftwareTab", "PROGRAM_COLUMNS", "LICENSE_COLUMNS", "DEVICE_COLUMNS",
]
