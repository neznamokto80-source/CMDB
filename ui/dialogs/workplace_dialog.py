"""
Диалог рабочего места.

Форма содержит только реквизиты: код, расположение, ответственного из
справочника пользователей и статус. Техника размещается через вкладку
«Связи» или карточку РМ — там видно все устройства, включая несколько
устройств одного типа.
"""
from __future__ import annotations

from PyQt5.QtWidgets import QLabel

from ui.dialogs.entity_dialog import EntityDialog


class WorkplaceDialog(EntityDialog):
    """Форма РМ (без слотов оборудования)."""

    ENTITY = "workplaces"

    def __init__(self, services, key: str | None = None, parent=None):
        super().__init__(services, key, parent)

        hint = QLabel(
            "Техника размещается в карточке рабочего места (двойной клик по "
            "строке) или на вкладке «Связи». На одном РМ может быть несколько "
            "устройств одного типа."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        self.main_layout.insertWidget(self.main_layout.count() - 1, hint)
        self.fit_to_content()
