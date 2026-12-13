"""
Таблица значений атрибута.

Открывается кнопкой «…» рядом с полем формы. Показывает значения, которые уже
есть в данных: значение и сколько актуальных записей его используют. Двойной
клик или «Выбрать» подставляет значение в поле. Строки фильтруются строкой
поиска.
"""
from __future__ import annotations

from typing import Callable

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from ui.tablefit import fit_columns

COLUMNS = ("Значение", "Записей")


class ValuesDialog(QDialog):
    """Таблица значений одного атрибута с выбором строки.

    add_factory — функция, которая добавляет значение в список и в БД и
    возвращает его. Если она не задана, кнопки «Добавить» нет.
    """

    def __init__(self, title: str, items: list[dict], parent=None,
                 add_factory: Callable[[QDialog], str] | None = None):
        super().__init__(parent)
        self.items = list(items)
        self.add_factory = add_factory
        self.setWindowTitle(title)
        self.resize(520, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.filter = QLineEdit(self)
        self.filter.setPlaceholderText("Фильтр по значению…")
        self.filter.textChanged.connect(self._apply_filter)
        layout.addWidget(self.filter)

        self.table = QTableWidget(0, len(COLUMNS), self)
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.doubleClicked.connect(lambda _index: self.accept())
        layout.addWidget(self.table, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        layout.addWidget(self.hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        self.add_button = QPushButton("Добавить")
        self.add_button.setObjectName("secondary")
        self.add_button.setToolTip("Добавить новое значение в список и в базу данных")
        self.add_button.clicked.connect(self._add)
        self.add_button.setVisible(add_factory is not None)
        buttons.addButton(self.add_button, QDialogButtonBox.ActionRole)

        choose_button = buttons.button(QDialogButtonBox.Ok)
        choose_button.setText("Выбрать")
        choose_button.setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._fill()

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def _fill(self) -> None:
        """Заполняет таблицу значениями."""
        show_total = any(item.get("total") is not None for item in self.items)
        self.table.setColumnHidden(1, not show_total)
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            title = str(item.get("title") or item.get("value") or "")
            value_item = QTableWidgetItem(title)
            value_item.setData(Qt.UserRole, str(item.get("value") or ""))
            self.table.setItem(row, 0, value_item)

            total = item.get("total")
            total_item = QTableWidgetItem("" if total is None else str(total))
            total_item.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
            self.table.setItem(row, 1, total_item)

        fit_columns(self.table)
        if self.items:
            self.table.selectRow(0)
        self.hint.setText(
            f"Значений: {len(self.items)}. Двойной клик подставляет значение в поле."
        )

    def _add(self) -> None:
        """Добавляет значение: в список окна и в таблицу БД."""
        if self.add_factory is None:
            return
        value = str(self.add_factory(self) or "").strip()
        if not value:
            return
        self._append(value)

    def _append(self, value: str) -> None:
        """Показывает новое значение в таблице и выбирает его строку."""
        self.items = [item for item in self.items if item.get("value") != value]
        self.items.append({"value": value, "title": value, "total": 0})
        row = self.table.rowCount()
        self.table.insertRow(row)
        value_item = QTableWidgetItem(value)
        value_item.setData(Qt.UserRole, value)
        self.table.setItem(row, 0, value_item)
        total_item = QTableWidgetItem("0")
        total_item.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
        self.table.setItem(row, 1, total_item)
        self.filter.clear()
        self.table.selectRow(row)
        self.table.scrollToItem(value_item)
        self.hint.setText(
            f"Значений: {self.table.rowCount()}. Добавлено «{value}»."
        )

    def _apply_filter(self, text: str) -> None:
        """Скрывает строки, которые не содержат текст фильтра."""
        needle = (text or "").strip().casefold()
        shown = 0
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            text_value = item.text() if item is not None else ""
            visible = not needle or needle in text_value.casefold()
            self.table.setRowHidden(row, not visible)
            shown += int(visible)
        self.hint.setText(f"Показано значений: {shown} из {self.table.rowCount()}.")

    # ------------------------------------------------------------------ #
    #  Выбор
    # ------------------------------------------------------------------ #
    def selected_value(self) -> str:
        """Значение выбранной строки (пустая строка — ничего не выбрано)."""
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return ""
        item = self.table.item(rows[0].row(), 0)
        return str(item.data(Qt.UserRole) or "") if item is not None else ""

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        """Закрывает окно только при выбранной строке."""
        if not self.selected_value():
            return
        QDialog.accept(self)
