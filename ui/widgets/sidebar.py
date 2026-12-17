"""
Современная боковая панель навигации CMDB.

Дерево разделов с иконками Lucide, выделенным активным пунктом, подсказками
и поддержкой сворачивания: широкая панель 240 px и панель иконок 56 px.
Пункты и их данные (Qt.UserRole — номер страницы в QStackedWidget) сохранены
как в прежнем меню, поэтому навигация главного окна работает без изменений.
"""
from __future__ import annotations

from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtWidgets import QTreeWidget, QTreeWidgetItem, QWidget

from ui.design import icons, theme
from ui.design import tokens

#: Роли данных пункта меню.
TITLE_ROLE = Qt.UserRole + 1
ICON_ROLE = Qt.UserRole + 2

#: Ширина панели в развёрнутом и свёрнутом виде (по ТЗ / аудиту).
EXPANDED_WIDTH = 240
COLLAPSED_WIDTH = 56


class Sidebar(QTreeWidget):
    """Вертикальная навигация с иконками и сворачиванием."""

    #: Состояние сворачивания изменилось (True — свёрнута).
    collapsedChanged = pyqtSignal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setHeaderHidden(True)
        self.setRootIsDecorated(True)
        self.setIndentation(14)
        self.setExpandsOnDoubleClick(False)
        self.setIconSize(QSize(18, 18))
        self.setSelectionMode(QTreeWidget.SingleSelection)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumWidth(COLLAPSED_WIDTH)
        self.setMaximumWidth(EXPANDED_WIDTH)
        self.setFixedWidth(EXPANDED_WIDTH)
        self._collapsed = False
        self.currentItemChanged.connect(self._on_current_item_changed)

    # ------------------------------------------------------------------ #
    #  Пункты
    # ------------------------------------------------------------------ #
    def decorate_item(self, item: QTreeWidgetItem, title: str,
                      icon_name: str = "") -> None:
        """Ставит пункту подпись, иконку и подсказку; запоминает их."""
        item.setData(0, TITLE_ROLE, title)
        item.setData(0, ICON_ROLE, icon_name)
        item.setToolTip(0, title)
        item.setText(0, "" if self._collapsed else title)
        self._apply_item_icon(item)
        if self._collapsed:
            item.setTextAlignment(0, Qt.AlignCenter)
        else:
            item.setTextAlignment(0, Qt.AlignLeft | Qt.AlignVCenter)

    def add_section(self, title: str, icon_name: str = "",
                    parent: QTreeWidgetItem | None = None) -> QTreeWidgetItem:
        """Создаёт пункт раздела (без привязки к странице)."""
        item = QTreeWidgetItem([title])
        if parent is not None:
            parent.addChild(item)
        else:
            self.addTopLevelItem(item)
        self.decorate_item(item, title, icon_name)
        return item

    def item_title(self, item: QTreeWidgetItem) -> str:
        """Подпись пункта независимо от свёрнутого состояния."""
        stored = item.data(0, TITLE_ROLE)
        return str(stored) if stored is not None else item.text(0).strip()

    def item_icon_name(self, item: QTreeWidgetItem) -> str:
        """Имя иконки пункта."""
        return str(item.data(0, ICON_ROLE) or "")

    # ------------------------------------------------------------------ #
    #  Иконки и активный пункт
    # ------------------------------------------------------------------ #
    def _apply_item_icon(self, item: QTreeWidgetItem) -> None:
        name = str(item.data(0, ICON_ROLE) or "")
        if not name:
            return
        active = item is self.currentItem()
        item.setIcon(0, icons.get_icon(name, active=active))

    def update_icons(self) -> None:
        """Перечитывает иконки всех пунктов (смена темы или активного пункта)."""
        stack = [self.topLevelItem(index) for index in range(self.topLevelItemCount())]
        while stack:
            item = stack.pop()
            self._apply_item_icon(item)
            for index in range(item.childCount()):
                stack.append(item.child(index))

    def _on_current_item_changed(self, current, previous=None) -> None:  # noqa: ARG002
        """Активный пункт получает акцентную иконку, остальные — обычную."""
        self.update_icons()

    # ------------------------------------------------------------------ #
    #  Сворачивание
    # ------------------------------------------------------------------ #
    def is_collapsed(self) -> bool:
        """Свёрнута ли панель до иконок."""
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        """Сворачивает или разворачивает панель, сохраняя подписи и иконки."""
        collapsed = bool(collapsed)
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        self.setRootIsDecorated(not collapsed)
        self.setIndentation(0 if collapsed else 14)
        self.setFixedWidth(COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH)
        stack = [self.topLevelItem(index) for index in range(self.topLevelItemCount())]
        while stack:
            item = stack.pop()
            title = self.item_title(item)
            item.setText(0, "" if collapsed else title)
            item.setToolTip(0, title)
            item.setTextAlignment(
                0,
                Qt.AlignCenter if collapsed else (Qt.AlignLeft | Qt.AlignVCenter),
            )
            for index in range(item.childCount()):
                stack.append(item.child(index))
        self.setProperty("collapsed", "true" if collapsed else "false")
        theme.repolish(self)
        self.update_icons()
        self.collapsedChanged.emit(collapsed)

    def refresh_theme(self) -> None:
        """Обновляет иконки и переполировку после смены темы."""
        self.update_icons()
        theme.repolish(self)


__all__ = [
    "COLLAPSED_WIDTH",
    "EXPANDED_WIDTH",
    "ICON_ROLE",
    "TITLE_ROLE",
    "Sidebar",
]
