"""
Диалог «Префиксы номеров».

Отдельное окно для заполнения префиксов: раздел «Настройки» показывает
только сводку и кнопку, а все поля собраны здесь. Префикс подставляется в
номер новой записи, номер после него программа выдаёт сама.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from ui.dialogs.changes_dialog import (
    ReviewField,
    diff_fields,
    review_changes,
    snapshot,
)
from utils.fields import ENTITY_LABELS
from utils.numbering import (
    NUMBERING_ENTITIES,
    normalize_prefix,
    number_prefix,
    prefix_is_valid,
)


class PrefixDialog(QDialog):
    """Заполнение префиксов номеров по разделам."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self._edits: dict[str, QLineEdit] = {}
        self.setWindowTitle("Префиксы номеров")
        self.setMinimumWidth(520)
        self._build_ui()
        self._initial_values = snapshot(self._review_fields())

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Префикс стоит перед номером новой записи. Пример: префикс «PC-» "
            "даёт номер PC-0001, затем PC-0002. Номер программа выдаёт сама — "
            "следующий свободный. Допустимы буквы, цифры, точка, косая черта "
            "и дефис, до 16 символов."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        root.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(8)
        for entity in NUMBERING_ENTITIES:
            edit = QLineEdit()
            edit.setPlaceholderText("например: PC-")
            edit.setMaxLength(16)
            edit.setText(number_prefix(self.config, entity))
            self._edits[entity] = edit
            form.addRow(ENTITY_LABELS[entity], edit)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Проверить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.review)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _review_fields(self) -> list[ReviewField]:
        """Префиксы разделов для окна изменений."""
        return [
            ReviewField(entity, ENTITY_LABELS[entity], widget=edit)
            for entity, edit in self._edits.items()
        ]

    def review(self) -> None:
        """Показывает изменения и сохраняет после подтверждения."""
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self.accept()

    def values(self) -> dict[str, str]:
        """Введённые префиксы по разделам."""
        return {
            entity: normalize_prefix(edit.text())
            for entity, edit in self._edits.items()
        }

    def accept(self) -> None:
        """Проверяет и сохраняет префиксы; окно закрывается при успехе."""
        values = self.values()
        for entity, text in values.items():
            if prefix_is_valid(text):
                continue
            QMessageBox.warning(
                self,
                "Проверьте префиксы",
                f"{ENTITY_LABELS[entity]}: в префиксе допустимы буквы, "
                "цифры, точка, косая черта и дефис (до 16 символов).",
            )
            self._edits[entity].setFocus()
            return
        for entity, text in values.items():
            self.config.set("numbering", entity, text)
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(
                self, "Префиксы номеров",
                f"Не удалось сохранить настройку:\n{exc}",
            )
            return
        super().accept()


__all__ = ["PrefixDialog"]
