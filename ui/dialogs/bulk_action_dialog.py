"""
Групповые операции по связям.

Одна команда для нескольких устройств: поставить на другое рабочее место,
снять с РМ, выдать пользователю, снять выдачу, сменить статус. Поле и
значение выбираются здесь, действие выполняет сервис: каждая правка идёт в
историю.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)

from services.bulk_service import ACTIONS
from utils.fields import entity_status_scope, status_options


class BulkActionDialog(QDialog):
    """Действие для выбранных записей."""

    def __init__(self, entity: str, services, count: int, parent=None):
        super().__init__(parent)
        self.services = services
        self.entity = entity
        self.count = int(count)
        self.setWindowTitle("Групповые операции")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel(f"Выбрано записей: {self.count}."))

        form = QFormLayout()
        self.action_combo = QComboBox(self)
        for value, label in ACTIONS:
            self.action_combo.addItem(label, value)
        form.addRow("Что сделать", self.action_combo)

        self.value_combo = QComboBox(self)
        self.value_combo.setEditable(True)
        self.value_combo.setInsertPolicy(QComboBox.NoInsert)
        form.addRow("Значение", self.value_combo)
        layout.addLayout(form)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Выполнить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.action_combo.currentIndexChanged.connect(self._reload)
        self._reload()

    def _action(self) -> str:
        return str(self.action_combo.currentData() or "")

    def _reload(self) -> None:
        """Подсказки значений для выбранного действия."""
        action = self._action()
        self.value_combo.clear()
        self.value_combo.setEditable(action not in ("place", "assign", "status"))
        options: list[tuple[str, str]] = []
        if action == "place":
            try:
                rows = self.services.workplaces.list_current(limit=2000)
            except Exception:  # noqa: BLE001 - список подсказок
                rows = []
            options = [
                (str(row.get("code") or ""), str(row.get("code") or ""))
                for row in rows
                if row.get("code")
            ]
            self.hint.setText(
                "Устройство будет поставлено на выбранное рабочее место. "
                "Прежнее размещение закроется."
            )
        elif action == "assign":
            options = list(self.services.users.choices())
            self.hint.setText(
                "Техника будет выдана выбранному пользователю. "
                "Прежняя выдача закроется."
            )
        elif action == "status":
            options = status_options(entity_status_scope(self.entity))
            self.hint.setText("Статус заменит текущий у всех выбранных записей.")
        elif action == "unplace":
            self.hint.setText("Размещение выбранных устройств будет снято.")
        else:
            self.hint.setText("Все выдачи выбранных устройств будут сняты.")

        for value, label in options:
            self.value_combo.addItem(label, value)
        if options and not self.value_combo.isEditable():
            self.value_combo.setCurrentIndex(0)

    def result_value(self) -> tuple[str, str]:
        """(действие, значение)."""
        if self.value_combo.isEditable():
            value = self.value_combo.currentText().strip()
        else:
            value = str(self.value_combo.currentData() or "")
        return self._action(), value


__all__ = ["BulkActionDialog"]
