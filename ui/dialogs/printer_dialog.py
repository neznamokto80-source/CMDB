"""Диалог принтера."""
from __future__ import annotations

from ui.dialogs.entity_dialog import EntityDialog


class PrinterDialog(EntityDialog):
    """Форма принтера: модель, IP, картридж, статус."""

    ENTITY = "printers"
