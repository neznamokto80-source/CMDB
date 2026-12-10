"""Диалог справочника пользователей."""
from __future__ import annotations

from ui.dialogs.entity_dialog import EntityDialog


class UserDialog(EntityDialog):
    """Форма пользователя: логин, ФИО, должность, подразделение, контакты."""

    ENTITY = "users"
