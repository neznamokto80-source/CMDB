"""Окно настройки столбцов таблицы: галочки, порядок и сброс."""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from ui.design.widgets import make_button
from utils.column_settings import (
    default_column_settings,
    normalize_column_settings,
    normalize_columns,
)


class ColumnSettingsDialog(QDialog):
    """Показывает столбцы вкладки: можно скрыть и переставить местами."""

    def __init__(self, columns, settings: dict | None = None, parent=None):
        super().__init__(parent)
        self.columns = normalize_columns(columns)
        self._defaults = default_column_settings(self.columns)
        self._result = normalize_column_settings(self.columns, settings)
        self.setWindowTitle("Настройка столбцов")
        self.setMinimumSize(380, 360)
        self.resize(440, 440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        hint = QLabel(
            "Отметьте столбцы, которые нужно показывать, и стрелками "
            "измените их порядок."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.list = QListWidget(self)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setAlternatingRowColors(True)
        layout.addWidget(self.list, 1)

        order_row = QHBoxLayout()
        order_row.setSpacing(6)
        self.up_button = make_button("Вверх", "secondary", parent=self)
        self.up_button.clicked.connect(lambda: self._move(-1))
        self.down_button = make_button("Вниз", "secondary", parent=self)
        self.down_button.clicked.connect(lambda: self._move(1))
        order_row.addWidget(self.up_button)
        order_row.addWidget(self.down_button)
        order_row.addStretch(1)
        self.reset_button = make_button("Сбросить", "ghost", parent=self)
        self.reset_button.clicked.connect(self.reset_to_defaults)
        order_row.addWidget(self.reset_button)
        layout.addLayout(order_row)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_button = make_button("Отмена", "ghost", parent=self)
        cancel_button.clicked.connect(self.reject)
        save_button = make_button("Применить", "primary", parent=self)
        save_button.clicked.connect(self.accept)
        buttons.addWidget(cancel_button)
        buttons.addWidget(save_button)
        layout.addLayout(buttons)

        self._fill(self._result)

    def _fill(self, settings: dict) -> None:
        """Заполняет список колонками в заданном порядке."""
        normalized = normalize_column_settings(self.columns, settings)
        hidden = set(normalized["hidden"])
        labels = dict(self.columns)
        self.list.blockSignals(True)
        self.list.clear()
        for key in normalized["order"]:
            entry = QListWidgetItem(labels.get(key, key))
            entry.setData(Qt.UserRole, key)
            entry.setFlags(entry.flags() | Qt.ItemIsUserCheckable)
            entry.setCheckState(
                Qt.Unchecked if key in hidden else Qt.Checked
            )
            self.list.addItem(entry)
        self.list.blockSignals(False)
        if self.list.count():
            self.list.setCurrentRow(0)

    def current_settings(self) -> dict:
        """Текущие значения в окне: порядок и скрытые столбцы."""
        order: list[str] = []
        hidden: list[str] = []
        for row in range(self.list.count()):
            entry = self.list.item(row)
            if entry is None:
                continue
            key = str(entry.data(Qt.UserRole) or "")
            if not key:
                continue
            order.append(key)
            if entry.checkState() != Qt.Checked:
                hidden.append(key)
        return normalize_column_settings(
            self.columns, {"order": order, "hidden": hidden}
        )

    def result_settings(self) -> dict:
        """Настройка после нажатия «Применить»."""
        return self._result

    def reset_to_defaults(self) -> None:
        """Возвращает в окне порядок и видимость по умолчанию."""
        self._fill(self._defaults)

    def _move(self, direction: int) -> None:
        """Переставляет выбранный столбец на шаг вверх или вниз."""
        row = self.list.currentRow()
        target = row + direction
        if row < 0 or target < 0 or target >= self.list.count():
            return
        entry = self.list.takeItem(row)
        if entry is None:
            return
        self.list.insertItem(target, entry)
        self.list.setCurrentRow(target)

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        self._result = self.current_settings()
        QDialog.accept(self)


__all__ = ["ColumnSettingsDialog"]
