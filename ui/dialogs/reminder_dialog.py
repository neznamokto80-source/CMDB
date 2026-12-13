"""
Окно напоминаний о сроках.

Показывает три списка в одной таблице: гарантия, ТО, инвентаризация.
Двойной клик или кнопка «Открыть запись» открывает карточку устройства:
напоминание сразу превращается в действие.
"""
from __future__ import annotations

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from ui.tablefit import fit_columns

#: Колонки: подпись и ключ строки напоминания.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("kind_label", "Что"),
    ("object", "Объект"),
    ("detail", "Подробности"),
    ("deadline", "Срок"),
)


class ReminderDialog(QDialog):
    """Напоминания при запуске и из меню."""

    openRequested = pyqtSignal(str, str)

    def __init__(self, items: list[dict], parent=None):
        super().__init__(parent)
        self.items = list(items or [])
        self.setWindowTitle("Напоминания")
        self.setMinimumSize(760, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        hint = QLabel(
            "Сроки, которые требуют внимания: гарантия кончается, ТО и "
            "инвентаризация просрочены."
        )
        hint.setObjectName("hint")
        layout.addWidget(hint)

        self.table = QTableWidget(len(self.items), len(COLUMNS), self)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setHorizontalHeaderLabels([label for _key, label in COLUMNS])
        for row, item in enumerate(self.items):
            for column, (key, _label) in enumerate(COLUMNS):
                self.table.setItem(row, column, QTableWidgetItem(str(item.get(key) or "")))
        fit_columns(self.table)
        self.table.doubleClicked.connect(lambda _index: self.open_selected())
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        open_button = QPushButton("Открыть запись")
        open_button.setObjectName("primary")
        open_button.clicked.connect(self.open_selected)
        close_button = QPushButton("Закрыть")
        close_button.setObjectName("secondary")
        close_button.clicked.connect(self.reject)
        buttons.addWidget(open_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        if not self.items:
            open_button.setEnabled(False)

    def open_selected(self) -> None:
        """Просит главное окно открыть карточку выбранного объекта."""
        row = self.table.currentRow()
        if row < 0 or row >= len(self.items):
            return
        item = self.items[row]
        entity = str(item.get("entity") or "")
        key = str(item.get("key") or "")
        if entity and key:
            self.openRequested.emit(entity, key)


__all__ = ["ReminderDialog", "COLUMNS"]
