"""
Массовое изменение выбранных записей.

Выбирается поле и новое значение, затем значение ставится всем выбранным
записям. Удобно при инвентаризации: кабинет, статус, ФИО у десятков строк.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from utils.fields import ENTITY_KEYS, Field, entity_status_scope, status_options


class BulkEditDialog(QDialog):
    """Поле и значение для массовой правки."""

    def __init__(self, entity: str, fields: tuple[Field, ...], services,
                 count: int, parent=None):
        super().__init__(parent)
        self.services = services
        self.entity = entity
        self.count = int(count)
        self.fields = tuple(fields)
        self.setWindowTitle("Изменить выбранные записи")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel(f"Выбрано записей: {self.count}."))

        form = QFormLayout()
        self.field_combo = QComboBox(self)
        key_field = ENTITY_KEYS.get(entity, "")
        for field in self.fields:
            if field.name == key_field:
                continue  # ключ не меняется
            self.field_combo.addItem(field.label, field.name)
        form.addRow("Поле", self.field_combo)

        self.value_combo = QComboBox(self)
        self.value_combo.setEditable(True)
        self.value_combo.setInsertPolicy(QComboBox.NoInsert)
        self.value_combo.lineEdit().setPlaceholderText("Новое значение")
        form.addRow("Значение", self.value_combo)
        layout.addLayout(form)

        hint = QLabel(
            "Значение заменит текущее у всех выбранных записей. "
            "Каждая правка попадёт в историю."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Изменить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.field_combo.currentIndexChanged.connect(self._reload_values)
        self._reload_values()

    def _field(self) -> Field:
        name = str(self.field_combo.currentData() or "")
        return next(field for field in self.fields if field.name == name)

    def _reload_values(self) -> None:
        """Подсказки значений для выбранного поля."""
        field = self._field()
        self.value_combo.clear()
        options: list[tuple[str, str]] = []
        if field.kind == "combo":
            options = status_options(entity_status_scope(self.entity))
        elif field.kind == "reference" and field.reference == "users":
            options = list(self.services.users.choices())
        else:
            try:
                items = self.services.entity_service(self.entity).repo.known_values(
                    field.name, 200
                )
            except Exception:  # noqa: BLE001 - подсказки не должны ломать форму
                items = []
            options = [(item["value"], item["value"]) for item in items]

        for value, label in options:
            self.value_combo.addItem(label, value)
        if field.kind in ("combo", "reference"):
            self.value_combo.setEditable(False)
            self.value_combo.setCurrentIndex(0)
        else:
            self.value_combo.setEditable(True)
            self.value_combo.setCurrentIndex(-1)
            self.value_combo.lineEdit().clear()

    def result_value(self) -> tuple[str, str] | None:
        """(имя поля, значение) или None."""
        field = self._field()
        if self.value_combo.isEditable():
            value = self.value_combo.currentText().strip()
        else:
            value = str(self.value_combo.currentData() or "")
        if not value:
            return None
        return field.name, value


__all__ = ["BulkEditDialog"]
