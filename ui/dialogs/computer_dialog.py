"""Диалог компьютера."""
from __future__ import annotations

from ui.dialogs.entity_dialog import EntityDialog


class ComputerDialog(EntityDialog):
    """Форма ПК: название, модель, процессор, ОЗУ, диск, ОС, IP, серийный номер."""

    ENTITY = "computers"
