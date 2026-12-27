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
        itsm = None
        try:
            portal_enabled = True
            if getattr(self.services, "config", None) is not None:
                portal_enabled = bool(
                    self.services.config.section("portal").get("enabled", True)
                )
            if portal_enabled and getattr(self.services, "can_admin", False) \
                    and getattr(self.services, "itsm", None) is not None:
                itsm = self.services.itsm
                show = True
        except Exception:
            show = False
            itsm = None
        return UsersModel(self.service, self.services.table_limit,
                          show_tickets=show, itsm_service=itsm)
