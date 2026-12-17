"""
Сравнение двух версий записи.

Таблица «Поле | Было | Стало»: изменённые строки подсвечены акцентом темы,
остальные показывают контекст (что ещё было в версии).
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ui import style
from ui.design.theme import theme_manager
from utils.diff import diff_dicts
from utils.fields import Field
from utils.timeutil import to_local_text
from ui.tablefit import fit_columns


class DiffDialog(QDialog):
    """Показывает разницу между двумя версиями."""

    def __init__(
        self,
        before: dict,
        after: dict,
        fields: tuple[Field, ...],
        title: str = "Сравнение версий",
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        caption = QLabel(
            f"Версия от {to_local_text(str(before.get('valid_from', '')))} → "
            f"{to_local_text(str(after.get('valid_from', '')))}"
        )
        caption.setObjectName("subtitle")
        layout.addWidget(caption)

        names = [field.name for field in fields]
        labels = {field.name: field.label for field in fields}
        diff = diff_dicts(before, after, names)

        self.table = table = QTableWidget(len(names), 3, self)
        table.setHorizontalHeaderLabels(["Поле", "Было", "Стало"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setAlternatingRowColors(True)

        for row, name in enumerate(names):
            old, new = diff.get(name, [before.get(name), after.get(name)])
            table.setItem(row, 0, QTableWidgetItem(labels.get(name, name)))
            table.setItem(row, 1, QTableWidgetItem("" if old is None else str(old)))
            table.setItem(row, 2, QTableWidgetItem("" if new is None else str(new)))
            if name in diff:
                for column in range(3):
                    item = table.item(row, column)
                    item.setData(Qt.UserRole, True)
        self.refresh_theme()
        theme_manager().themeChanged.connect(self.refresh_theme)

        fit_columns(table)
        layout.addWidget(table, 1)

        summary = QLabel(
            f"Изменено полей: {len(diff)}" if diff else "Различий по полям нет"
        )
        summary.setObjectName("hint")
        layout.addWidget(summary)

        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.button(QDialogButtonBox.Close).setText("Закрыть")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    def refresh_theme(self, *_args) -> None:
        """Перекрашивает изменённые строки после смены темы."""
        highlight = QBrush(style.accent_color().lighter(185))
        for row in range(self.table.rowCount()):
            for column in range(3):
                item = self.table.item(row, column)
                if item is not None and item.data(Qt.UserRole):
                    item.setBackground(highlight)
