"""Диалог компьютера."""
from __future__ import annotations

from ui.dialogs.entity_dialog import EntityDialog


class ComputerDialog(EntityDialog):
    """Форма ПК: модель, процессор, ОЗУ, диск, ОС, IP, MAC, статус."""

    ENTITY = "computers"
