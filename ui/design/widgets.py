"""
Общие компоненты дизайн-системы CMDB.

Здесь собраны переиспользуемые элементы: карточка, бейдж статуса, заголовки
страницы и блока, KPI-карточка, пустое состояние и кнопки. Цвета и размеры
берутся из токенов через QSS (ui/design/qss.py), иконки — из assets/icons.
Компоненты не хранят цвета в Python и перекрашиваются при смене темы.
"""
from __future__ import annotations

from PyQt5.QtCore import QPoint, QRect, QSize, Qt
from PyQt5.QtWidgets import (
    QLayout,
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
    """Заголовок страницы: название, подзаголовок и слот действий справа.

    actions_in_title_row=True ставит действия в одну строку с названием,
    а подзаголовок переносит под неё.
    """

    def __init__(self, title: str, subtitle: str = "",
                 parent: QWidget | None = None,
                 actions_in_title_row: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("page_header")
        self.title_label = QLabel(title)
        self.title_label.setObjectName("page_title")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("page_subtitle")
        self.subtitle_label.setVisible(bool(subtitle))
        self.actions_layout = QHBoxLayout()
        self.actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions_layout.setSpacing(8)

        if actions_in_title_row:
            root = QVBoxLayout(self)
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(2)
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(12)
            top.addWidget(self.title_label)
            top.addStretch(1)
            top.addLayout(self.actions_layout)
            root.addLayout(top)
            root.addWidget(self.subtitle_label)
            return

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)
        text_layout.addWidget(self.title_label)
        text_layout.addWidget(self.subtitle_label)
        layout.addLayout(text_layout, 1)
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


class ElidedLabel(QLabel):
    """Однострочная подпись с многоточием; полный текст — в подсказке."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = str(text or "")
        self.setWordWrap(False)
        self.setToolTip(self._full_text)
        self._update_elided()

    def set_full_text(self, text: str) -> None:
        """Ставит полный текст и обрезает его по ширине виджета."""
        self._full_text = str(text or "")
        self.setToolTip(self._full_text)
        self._update_elided()

    def resizeEvent(self, event):  # noqa: N802 - имя из Qt
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        metrics = self.fontMetrics()
        width = max(0, self.width())
        self.setText(
            metrics.elidedText(self._full_text, Qt.ElideRight, width)
            if width else self._full_text
        )


class KpiCard(Card):
    """Информационная карточка статистики: значение, подпись, иконка."""

    def __init__(self, title: str, value: str = "0", icon_name: str = "",
                 hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("kpi_card")
        self.icon_name = icon_name
        self._icon_labels: list[tuple[QLabel, str, int]] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(10)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("kpi_title")
        self.title_label.setWordWrap(False)
        text_layout.addWidget(self.title_label)

        self.value_label = QLabel(str(value))
        self.value_label.setObjectName("kpi_value")
        text_layout.addWidget(self.value_label)

        self.hint_label = ElidedLabel(hint, self)
        self.hint_label.setObjectName("kpi_hint")
        self.hint_label.setVisible(bool(hint))
        text_layout.addWidget(self.hint_label)
        # Прижимаем текст к верху, чтобы значения всех карточек были на одной линии.
        text_layout.addStretch(1)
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
        self.hint_label.set_full_text(hint)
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



class FlowLayout(QLayout):
    """Раскладка слева направо с переносом строк по ширине виджетов.

    Ширина каждой кнопки берётся из её размера по содержимому, поэтому
    длинные надписи не обрезаются при уменьшении окна: кнопки переносятся
    на следующую строку вместо сжатия.
    """

    def __init__(self, parent=None, margin: int = 0, spacing: int = 8):
        super().__init__(parent)
        self._items = []
        self._stretches = []
        self._spacing = spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):  # noqa: N802 - имя из Qt
        self._items.append(item)
        self._stretches.append(0)

    def addWidget(self, widget, stretch: int = 0, alignment=None):  # noqa: N802 - имя из Qt
        super().addWidget(widget)
        if self._stretches:
            self._stretches[-1] = int(stretch or 0)

    def count(self) -> int:  # noqa: A003 - имя из Qt
        return len(self._items)

    def itemAt(self, index):  # noqa: N802 - имя из Qt
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):  # noqa: N802 - имя из Qt
        if 0 <= index < len(self._items):
            del self._stretches[index]
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802 - имя из Qt
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - имя из Qt
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - имя из Qt
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):  # noqa: N802 - имя из Qt
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):  # noqa: N802 - имя из Qt
        return QSize(0, self.minimumSize().height())

    def minimumSize(self):  # noqa: N802 - имя из Qt
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(),
                      margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        x = rect.x() + margins.left()
        y = rect.y() + margins.top()
        line_height = 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and not widget.isVisible():
                continue
            space_x = self._spacing
            space_y = self._spacing
            item_size = item.sizeHint()
            next_x = x + item_size.width() + space_x
            if (next_x - space_x > rect.right() - margins.right() + 1
                    and line_height > 0):
                x = rect.x() + margins.left()
                y = y + line_height + space_y
                next_x = x + item_size.width() + space_x
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item_size))
            x = next_x
            line_height = max(line_height, item_size.height())
        total_height = y + line_height - rect.y() + margins.bottom()
        return total_height



__all__ = [
    "ActionButton",
    "Badge",
    "Card",
    "ElidedLabel",
    "EmptyState",
    "FlowLayout",
    "IconButton",
    "KpiCard",
    "PageHeader",
    "SectionHeader",
    "make_button",
    "set_state",
]
