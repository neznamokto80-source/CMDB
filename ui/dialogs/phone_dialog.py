"""Диалог телефона."""
from __future__ import annotations

from ui.dialogs.entity_dialog import EntityDialog


class PhoneDialog(EntityDialog):
    """Форма телефона: модель, номер, IMEI/серийный номер."""

    ENTITY = "phones"
