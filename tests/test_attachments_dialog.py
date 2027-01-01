"""Окно вложений: повторная проверка доступна только администратору."""
from __future__ import annotations

from PyQt5.QtWidgets import QPushButton

from services import AppServices
from ui.dialogs.attachments_dialog import AttachmentsDialog


def _rescan_buttons(dialog: AttachmentsDialog) -> list[QPushButton]:
    return [
        button for button in dialog.findChildren(QPushButton)
        if button.text() == "Проверить снова"
    ]


def test_attachments_dialog_opens_with_bool_can_admin(qapp, database):
    """services.can_admin — bool-атрибут, а не метод: окно не падает."""
    admin = AppServices(database, user="admin", role="admin")
    viewer = AppServices(database, user="viewer", role="viewer")
    assert admin.can_admin is True
    assert viewer.can_admin is False

    admin_dialog = AttachmentsDialog(admin, "computers", "INV-1")
    viewer_dialog = AttachmentsDialog(viewer, "computers", "INV-1")

    admin_buttons = _rescan_buttons(admin_dialog)
    assert len(admin_buttons) == 1
    assert admin_buttons[0].isVisibleTo(admin_dialog)
    assert _rescan_buttons(viewer_dialog) == []
