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
        show = False
        archive = None
        try:
            candidate = getattr(self.services, "ticket_archive", None)
            if (candidate is not None and candidate.available()
                    and getattr(self.services, "can_admin", False)):
                archive = candidate
                show = True
        except Exception:
            show = False
            archive = None
        return UsersModel(self.service, self.services.table_limit,
                          show_tickets=show, archive_service=archive)
