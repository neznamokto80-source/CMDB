"""Вкладка «Пользователи»: справочник пользователей."""
from __future__ import annotations

from ui.dialogs.user_dialog import UserDialog
from ui.models.users_model import UsersModel
from ui.tabs.entity_tab import EntityTab


class UsersTab(EntityTab):
    """Список пользователей; карточка показывает технику и рабочие места."""

    ENTITY = "users"
    dialog_class = UserDialog

    def create_model(self) -> UsersModel:
        return UsersModel(self.service, self.services.table_limit)
