"""Диалог монитора."""
from __future__ import annotations

from ui.dialogs.entity_dialog import EntityDialog


class MonitorDialog(EntityDialog):
    """Форма монитора: модель, диагональ, серийный номер, статус."""

    ENTITY = "monitors"
