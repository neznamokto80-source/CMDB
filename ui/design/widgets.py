"""
Общие компоненты дизайн-системы CMDB.

Здесь собраны переиспользуемые элементы: карточка, бейдж статуса, заголовки
страницы и блока, KPI-карточка, пустое состояние и кнопки. Цвета и размеры
берутся из токенов через QSS (ui/design/qss.py), иконки — из assets/icons.
Компоненты не хранят цвета в Python и перекрашиваются при смене темы.
"""
from __future__ import annotations

from PyQt5.QtCore import QSize, Qt
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.design import icons, theme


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


class PageHeader(QWidget):
    """Заголовок страницы: название, подзаголовок и слот действий справа."""

    def __init__(self, title: str, subtitle: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page_header")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("page_title")
        text_layout.addWidget(self.title_label)
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("page_subtitle")
        self.subtitle_label.setVisible(bool(subtitle))
        text_layout.addWidget(self.subtitle_label)
        layout.addLayout(text_layout, 1)

        self.actions_layout = QHBoxLayout()
        self.actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions_layout.setSpacing(8)
        layout.addLayout(self.actions_layout)

    def add_action(self, widget: QWidget) -> None:
        """Добавляет виджет в правую часть заголовка."""
        self.actions_layout.addWidget(widget)

    def refresh_theme(self) -> None:
        """Заголовок перекрашивается через QSS; иконки обновляют дети."""
        return None


class SectionHeader(QLabel):
    """Заголовок блока внутри страницы (15–16 px)."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("section_header")


class KpiCard(Card):
    """Информационная карточка статистики: значение, подпись, иконка."""

    def __init__(self, title: str, value: str = "0", icon_name: str = "",
                 hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("kpi_card")
        self.icon_name = icon_name
        self._icon_labels: list[tuple[QLabel, str, int]] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(4)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("kpi_title")
        self.title_label.setWordWrap(True)
        text_layout.addWidget(self.title_label)

        self.value_label = QLabel(str(value))
        self.value_label.setObjectName("kpi_value")
        text_layout.addWidget(self.value_label)

        self.hint_label = QLabel(hint)
        self.hint_label.setObjectName("kpi_hint")
        self.hint_label.setWordWrap(True)
        self.hint_label.setVisible(bool(hint))
        text_layout.addWidget(self.hint_label)
        layout.addLayout(text_layout, 1)

        self.icon_label = QLabel()
        self.icon_label.setObjectName("kpi_icon")
        self.icon_label.setAlignment(Qt.AlignTop | Qt.AlignRight)
        layout.addWidget(self.icon_label)
        if icon_name:
            self._icon_labels.append((self.icon_label, icon_name, 22))
        self.refresh_theme()

    def set_value(self, value) -> None:
        """Ставит новое значение показателя."""
        self.value_label.setText(str(value))

    def set_hint(self, hint: str) -> None:
        self.hint_label.setText(hint)
        self.hint_label.setVisible(bool(hint))

    def refresh_theme(self) -> None:
        """Перечитывает иконку из текущей темы."""
        for label, name, size in self._icon_labels:
            label.setPixmap(icons.icon_pixmap(name, size))


class EmptyState(QWidget):
    """Единое состояние «нет данных»: подпись по центру."""

    def __init__(self, text: str = "Нет данных", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 16, 12, 16)
        self.label = QLabel(text)
        self.label.setObjectName("empty_state")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setWordWrap(True)
        layout.addWidget(self.label)

    def set_text(self, text: str) -> None:
        self.label.setText(text)


class ActionButton(QPushButton):
    """Кнопка с вариантом оформления и необязательной иконкой."""

    def __init__(self, text: str, variant: str = "secondary",
                 icon_name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        if variant in ("primary", "secondary", "danger", "ghost"):
            self.setObjectName(variant)
        self.icon_name = icon_name
        if icon_name:
            self.setIconSize(QSize(16, 16))
            self._apply_icon()
        self._icons: list[tuple[QWidget, str, int]] = []
        if icon_name:
            self._icons.append((self, icon_name, 16))

    def _apply_icon(self) -> None:
        self.setIcon(icons.get_icon(self.icon_name))

    def refresh_theme(self) -> None:
        """Обновляет иконку кнопки при смене темы."""
        for widget, name, size in self._icons:
            if isinstance(widget, QPushButton):
                widget.setIcon(icons.get_icon(name))
                widget.setIconSize(QSize(size, size))


def make_button(text: str, variant: str = "secondary",
                icon_name: str = "", parent: QWidget | None = None) -> ActionButton:
    """Быстрое создание кнопки единого стиля."""
    return ActionButton(text, variant=variant, icon_name=icon_name, parent=parent)


class IconButton(QToolButton):
    """Квадратная кнопка-иконка с подсказкой (шапка, сайдбар)."""

    def __init__(self, icon_name: str, tooltip: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("icon_button")
        self.icon_name = icon_name
        self._icon_size = 18
        self.setIconSize(QSize(self._icon_size, self._icon_size))
        self.setAutoRaise(True)
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.setToolTip(tooltip)
        self.setCursor(Qt.PointingHandCursor)
        self.refresh_theme()

    def set_icon(self, icon_name: str, tooltip: str | None = None) -> None:
        """Меняет иконку (и, при необходимости, подсказку)."""
        self.icon_name = icon_name
        if tooltip is not None:
            self.setToolTip(tooltip)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        """Перечитывает иконку из текущей темы."""
        self.setIcon(icons.get_icon(self.icon_name))


__all__ = [
    "ActionButton",
    "Badge",
    "Card",
    "EmptyState",
    "IconButton",
    "KpiCard",
    "PageHeader",
    "SectionHeader",
    "make_button",
    "set_state",
]
