"""Движение картриджей: остатки, поступления и замены."""
from __future__ import annotations

from PyQt5.QtCore import QDate, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QFormLayout,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ui.design.widgets import Card, PageHeader, make_button
from utils.errors import CmdbError


class CartridgeMovementTab(QWidget):
    """Показывает остатки и добавляет приходы и установки картриджей."""

    recordsChanged = pyqtSignal()

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self._build_ui()
        self.printer_combo.currentIndexChanged.connect(self._load_compatible)
        self.apply_role()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)
        root.addWidget(PageHeader(
            "Движение картриджей",
            "Приходы, остатки и замены картриджей в принтерах",
            self,
        ))

        forms = QHBoxLayout()
        forms.setSpacing(12)

        self.receipt_group = QGroupBox("Новый приход", self)
        receipt_form = QFormLayout(self.receipt_group)
        self.receipt_model_combo = QComboBox(self.receipt_group)
        self.receipt_quantity = QSpinBox(self.receipt_group)
        self.receipt_quantity.setRange(1, 1_000_000)
        self.receipt_date = self._date_edit(self.receipt_group)
        self.received_by = QLineEdit(self.services.user, self.receipt_group)
        self.receipt_basis = QLineEdit(self.receipt_group)
        self.receipt_basis.setMaxLength(250)
        self.receipt_comment = QLineEdit(self.receipt_group)
        self.receipt_comment.setMaxLength(2000)
        receipt_form.addRow("Модель картриджа", self.receipt_model_combo)
        receipt_form.addRow("Количество", self.receipt_quantity)
        receipt_form.addRow("Дата поступления", self.receipt_date)
        receipt_form.addRow("Кто принял", self.received_by)
        receipt_form.addRow("Основание", self.receipt_basis)
        receipt_form.addRow("Комментарий", self.receipt_comment)
        self.receive_button = make_button(
            "Записать приход", "primary", parent=self.receipt_group
        )
        self.receive_button.clicked.connect(self._receive)
        receipt_form.addRow(self.receive_button)
        forms.addWidget(self.receipt_group, 1)

        self.replacement_group = QGroupBox("Замена в принтере", self)
        replacement_form = QFormLayout(self.replacement_group)
        self.printer_combo = QComboBox(self.replacement_group)
        self.replacement_model_combo = QComboBox(self.replacement_group)
        self.replacement_date = self._date_edit(self.replacement_group)
        self.replaced_by = QLineEdit(self.services.user, self.replacement_group)
        self.replacement_comment = QLineEdit(self.replacement_group)
        self.replacement_comment.setMaxLength(2000)
        replacement_form.addRow("Принтер", self.printer_combo)
        replacement_form.addRow("Совместимый картридж", self.replacement_model_combo)
        replacement_form.addRow("Дата замены", self.replacement_date)
        replacement_form.addRow("Кто заменил", self.replaced_by)
        replacement_form.addRow("Комментарий", self.replacement_comment)
        self.replace_button = make_button(
            "Записать замену", "primary", parent=self.replacement_group
        )
        self.replace_button.clicked.connect(self._replace)
        replacement_form.addRow(self.replace_button)
        forms.addWidget(self.replacement_group, 1)
        root.addLayout(forms)

        self.tables = QTabWidget(self)
        self.stock_table = self._table(
            ["Модель картриджа", "Поступило", "Установлено", "Остаток"]
        )
        self.receipts_table = self._table(
            ["Дата", "Модель", "Количество", "Кто принял", "Основание", "Комментарий"]
        )
        self.replacements_table = self._table(
            ["Дата", "Принтер", "Модель принтера", "Картридж", "Кто заменил", "Комментарий"]
        )
        self.tables.addTab(self.stock_table, "Остатки")
        self.tables.addTab(self.receipts_table, "Приходы")
        self.tables.addTab(self.replacements_table, "Замены")
        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.addWidget(self.tables)
        root.addWidget(table_card, 1)

        self.hint = QLabel("", self)
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

    @staticmethod
    def _date_edit(parent) -> QDateEdit:
        editor = QDateEdit(QDate.currentDate(), parent)
        editor.setCalendarPopup(True)
        editor.setDisplayFormat("yyyy-MM-dd")
        return editor

    def _table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers), self)
        table.setHorizontalHeaderLabels(headers)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setStretchLastSection(True)
        return table

    @staticmethod
    def _fill_combo(combo: QComboBox, items: list[dict], label_key: str,
                    id_key: str, placeholder: str) -> None:
        previous = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(placeholder, None)
        for item in items:
            combo.addItem(str(item.get(label_key) or ""), int(item[id_key]))
        index = combo.findData(previous) if previous is not None else -1
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)

    @staticmethod
    def _fill_table(table: QTableWidget, rows: list[tuple]) -> None:
        table.setRowCount(len(rows))
        for row_index, values in enumerate(rows):
            for column, value in enumerate(values):
                item = QTableWidgetItem("" if value is None else str(value))
                if isinstance(value, (int, float)):
                    item.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                table.setItem(row_index, column, item)
        if rows:
            table.resizeRowsToContents()

    def apply_role(self) -> None:
        """Оставляет формы только admin/editor; история доступна всем ролям."""
        editable = bool(self.services.can_edit)
        self.receipt_group.setVisible(editable)
        self.replacement_group.setVisible(editable)

    def _load_compatible(self, _index: int = 0) -> None:
        device_id = self.printer_combo.currentData()
        rows = self.services.cartridge_movement.compatible_cartridges(device_id) \
            if device_id is not None else []
        self._fill_combo(
            self.replacement_model_combo,
            rows,
            "model",
            "cartridge_id",
            "Выберите совместимую модель",
        )
        self.replace_button.setEnabled(bool(rows))

    def refresh(self) -> None:
        """Перечитывает три списка и варианты моделей и принтеров."""
        try:
            service = self.services.cartridge_movement
            stocks = service.stock()
            receipts = service.receipts()
            replacements = service.replacements()
            printers = service.printers()
            self._fill_combo(
                self.receipt_model_combo, stocks, "model", "cartridge_id",
                "Выберите модель картриджа",
            )
            printer_rows = [
                {
                    **item,
                    "label": (
                        f"{item.get('inventory_no') or ''} — "
                        f"{item.get('model') or item.get('name') or ''}"
                    ).strip(" —"),
                }
                for item in printers
            ]
            self._fill_combo(
                self.printer_combo, printer_rows, "label", "device_id",
                "Выберите принтер",
            )
            self._fill_table(self.stock_table, [
                (row["model"], row["total_received"], row["total_replaced"],
                 row["stock_on_hand"])
                for row in stocks
            ])
            self._fill_table(self.receipts_table, [
                (row["received_at"], row["cartridge_model"], row["quantity"],
                 row["received_by"], row["basis"], row["comment"])
                for row in receipts
            ])
            self._fill_table(self.replacements_table, [
                (row["replaced_at"], row["printer_inventory_no"],
                 row["printer_model"], row["cartridge_model"],
                 row["replaced_by"], row["comment"])
                for row in replacements
            ])
            self._load_compatible()
            self.hint.setText(
                "Нулевая выдача разрешена с предупреждением; остаток станет "
                "отрицательным до следующего поступления."
            )
        except Exception as exc:  # noqa: BLE001 - раздел не должен закрывать приложение
            self.hint.setText(f"Не удалось прочитать движение картриджей: {exc}")

    def _receive(self) -> None:
        cartridge_id = self.receipt_model_combo.currentData()
        if cartridge_id is None:
            QMessageBox.information(self, "Движение картриджей", "Выберите модель картриджа.")
            return
        try:
            self.services.cartridge_movement.receive(
                int(cartridge_id), self.receipt_quantity.value(),
                self.receipt_date.date().toString(Qt.ISODate),
                self.received_by.text(), self.receipt_basis.text(),
                self.receipt_comment.text(),
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Движение картриджей", str(exc))
            return
        self.receipt_comment.clear()
        self.refresh()
        self.recordsChanged.emit()

    def _replace(self) -> None:
        device_id = self.printer_combo.currentData()
        cartridge_id = self.replacement_model_combo.currentData()
        if device_id is None or cartridge_id is None:
            QMessageBox.information(
                self, "Движение картриджей",
                "Выберите принтер и совместимую модель картриджа.",
            )
            return
        try:
            result = self.services.cartridge_movement.replace(
                int(device_id), int(cartridge_id),
                self.replacement_date.date().toString(Qt.ISODate),
                self.replaced_by.text(), self.replacement_comment.text(),
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Движение картриджей", str(exc))
            return
        self.replacement_comment.clear()
        self.refresh()
        self.recordsChanged.emit()
        if result["low_stock"]:
            QMessageBox.warning(
                self, "Нулевой остаток",
                "Замена записана. Перед заменой остаток был "
                f"{result['stock_before']}; теперь он {result['stock_after']}. "
                "Списание не запрещено, чтобы не терять факт выполненной работы.",
            )
