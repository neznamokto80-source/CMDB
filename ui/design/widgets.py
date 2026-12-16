"""
Минимальные общие виджеты дизайн-системы (каркас для этапа 1).

Полный набор (PageHeader, StatusBadgeDelegate, AppTable, TopBar, Sidebar и
др.) появится на следующих этапах. Здесь — то, что уже нужно теме:
карточка, бейдж статуса и helper для динамических состояний текста.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QLabel, QWidget

from ui.design import theme


def set_state(widget: QWidget, state: str | None) -> None:
    """Ставит виджету динамическое свойство state (error/ok/muted/warning)."""
    widget.setProperty("state", state or "")
    theme.repolish(widget)


class Card(QFrame):
    """Поверхность-карточка: цвет и рамка берутся из QSS по class=card."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("class", "card")


class Badge(QLabel):
    """Компактная метка статуса; цвета берутся из QSS по свойству status."""

    def __init__(self, text: str = "", status: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.setProperty("badge", True)
        self.set_status(status)

    def set_status(self, status: str) -> None:
        """Меняет код статуса (active, stock, repair, written_off)."""
        self.setProperty("status", str(status or ""))
        theme.repolish(self)


__all__ = ["Badge", "Card", "set_state"]
