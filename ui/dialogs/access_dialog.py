"""
Диалог «Пользователь и роль».

Автор правок и роль хранятся в config.json. Пользователь вводит своё имя
(или логин в домене), роль выбирает из списка. Роль сразу ограничивает
интерфейс: просмотр не даёт менять данные.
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

from utils.access import ROLES, normalize_role


class AccessDialog(QDialog):
    """Имя пользователя и его роль."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Пользователь и роль")
        self.setMinimumWidth(460)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Имя записывается автором каждой правки: оно видно в истории и в "
            "журнале. Роль ограничивает кнопки в программе. Общая база не "
            "проверяет пароль, поэтому роль — это защита от случайной правки, "
            "а не от злого умысла."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        root.addWidget(hint)

        form = QFormLayout()
        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("например: ivanov")
        self.user_edit.setText(str(self.config.value("user", "current_user", "") or ""))
        form.addRow("Пользователь", self.user_edit)

        self.role_combo = QComboBox()
        for value, label in ROLES:
            self.role_combo.addItem(label, value)
        index = self.role_combo.findData(normalize_role(getattr(self.config, "role", "")))
        if index >= 0:
            self.role_combo.setCurrentIndex(index)
        form.addRow("Роль", self.role_combo)
        root.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Ok).setText("Сохранить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def values(self) -> tuple[str, str]:
        """Введённые имя пользователя и роль."""
        return (
            self.user_edit.text().strip(),
            str(self.role_combo.currentData() or "viewer"),
        )


__all__ = ["AccessDialog"]
