"""Диалог ноутбука."""
from __future__ import annotations

from ui.dialogs.entity_dialog import EntityDialog


class LaptopDialog(EntityDialog):
    """Форма ноутбука: модель, характеристики, сеть, серийный номер."""

    ENTITY = "laptops"
