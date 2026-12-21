"""Окно изменений перед сохранением записи.

Форма редактирования запоминает исходные значения полей. Кнопка «Проверить»
сравнивает их с текущими и показывает только изменённые поля в виде
«Было → Стало». «Подтвердить» сохраняет запись обычным путём, «Изменить»
возвращает в форму редактирования без потери введённых значений.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui.tablefit import fit_columns


@dataclass(frozen=True)
class FieldChange:
    """Одно изменённое поле: подпись, было и стало."""

    label: str
    before: str
    after: str


@dataclass
class ReviewField:
    """Поле формы для сравнения: виджет или своя функция значения."""

    key: str
    label: str
    widget: QWidget | None = None
    getter: Callable[[], str] | None = None
    secret: bool = False

    def value(self) -> str:
        if self.getter is not None:
            return str(self.getter() or "").strip()
        return widget_value(self.widget)


def widget_value(widget: QWidget | None) -> str:
    """Текущее значение поля в виде текста для окна изменений."""
    if widget is None:
        return ""
    if isinstance(widget, QLineEdit):
        return widget.text().strip()
    if isinstance(widget, QComboBox):
        return widget.currentText().strip()
    if isinstance(widget, QCheckBox):
        return "да" if widget.isChecked() else "нет"
    if isinstance(widget, QDateEdit):
        return widget.text().strip()
    if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
        return str(widget.value())
    if isinstance(widget, (QPlainTextEdit, QTextEdit)):
        return widget.toPlainText().strip()
    if hasattr(widget, "text"):
        return str(widget.text()).strip()
    return ""


def snapshot(fields: list[ReviewField]) -> dict[str, str]:
    """Исходные значения полей формы."""
    return {field.key: field.value() for field in fields}


def diff_fields(
    fields: list[ReviewField],
    initial: dict[str, str],
) -> list[FieldChange]:
    """Только изменённые поля в порядке формы."""
    changes: list[FieldChange] = []
    for field in fields:
        before = initial.get(field.key, "")
        after = field.value()
        if before == after:
            continue
        if field.secret:
            before = "••••••" if before else ""
            after = "••••••" if after else ""
        changes.append(FieldChange(field.label, before, after))
    return changes


class ChangesDialog(QDialog):
    """Окно «Изменения»: список изменённых полей и подтверждение."""

    def __init__(self, changes: list[FieldChange], parent=None,
                 title: str = "Изменения"):
        super().__init__(parent)
        self.changes = list(changes)
        self.setWindowTitle(title)
        self.resize(620, 360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        if not self.changes:
            empty = QLabel("Изменений нет. Сохранять нечего.")
            empty.setObjectName("hint")
            empty.setWordWrap(True)
            layout.addWidget(empty)
        else:
            summary = QLabel(f"Изменённых полей: {len(self.changes)}.")
            summary.setObjectName("hint")
            layout.addWidget(summary)
            self.table = QTableWidget(len(self.changes), 3, self)
            self.table.setHorizontalHeaderLabels(["Поле", "Было", "Стало"])
            self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.table.verticalHeader().setVisible(False)
            self.table.horizontalHeader().setStretchLastSection(True)
            for row, change in enumerate(self.changes):
                self.table.setItem(row, 0, QTableWidgetItem(change.label))
                self.table.setItem(
                    row, 1, QTableWidgetItem(change.before or "—")
                )
                self.table.setItem(
                    row, 2, QTableWidgetItem(change.after or "—")
                )
            fit_columns(self.table)
            layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        self.confirm_button = buttons.button(QDialogButtonBox.Ok)
        self.confirm_button.setText("Подтвердить")
        self.confirm_button.setObjectName("primary")
        self.confirm_button.setEnabled(bool(self.changes))
        self.edit_button = buttons.button(QDialogButtonBox.Cancel)
        self.edit_button.setText("Изменить")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def review_changes(parent, changes: list[FieldChange],
                   title: str = "Изменения") -> bool:
    """Показывает окно изменений. True — пользователь подтвердил сохранение."""
    items = list(changes)
    if not items:
        QMessageBox.information(
            parent, title, "Изменений нет. Сохранять нечего."
        )
        return False
    dialog = ChangesDialog(items, parent, title=title)
    return dialog.exec_() == QDialog.Accepted


__all__ = [
    "ChangesDialog",
    "FieldChange",
    "ReviewField",
    "diff_fields",
    "review_changes",
    "snapshot",
    "widget_value",
]
