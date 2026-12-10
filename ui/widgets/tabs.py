"""
Единый виджет вкладок (по образцу BO_API, gui/tabs.py).

Ширина вкладки считается по самому длинному названию, поэтому подписи
не обрезаются: «Пользователь», «Рабочее место», «Разработчик» видны целиком
при любом количестве вкладок и в обеих темах.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QFontMetrics
from PyQt5.QtWidgets import QTabWidget, QWidget

from ui.themes import TAB_FONT_SIZE

#: Отступы подписи внутри вкладки.
TAB_PADDING_H = 14
TAB_PADDING_V = 6

#: Запас на рамки и округление метрик шрифта.
TAB_TEXT_EXTRA = 10


def tab_metrics() -> QFontMetrics:
    """Метрики шрифта вкладок — те же, что задаёт тема."""
    font = QFont()
    font.setPixelSize(TAB_FONT_SIZE)
    font.setWeight(QFont.Medium)
    return QFontMetrics(font)


def tab_width(titles: Iterable[str]) -> int:
    """Ширина вкладки: самое длинное название плюс отступы и запас."""
    metrics = tab_metrics()
    widest = max((metrics.horizontalAdvance(title) for title in titles), default=0)
    return widest + 2 * TAB_PADDING_H + TAB_TEXT_EXTRA


def tab_stylesheet(width: int) -> str:
    """Отступы и минимальная ширина вкладки; цвета задаёт тема."""
    return (
        f"QTabBar::tab {{ padding: {TAB_PADDING_V}px {TAB_PADDING_H}px; "
        f"min-width: {width}px; }}"
    )


class ProjectTabWidget(QTabWidget):
    """Вкладки с одинаковой шириной и полными подписями."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDocumentMode(True)
        bar = self.tabBar()
        if bar is not None:
            bar.setElideMode(Qt.ElideNone)
            bar.setUsesScrollButtons(True)
            bar.setExpanding(True)
        self._update_width()

    # Qt-имена в camelCase: переопределяем, чтобы ширина пересчитывалась.
    def addTab(self, widget: QWidget | None, *args: Any) -> int:  # noqa: N802
        index = super().addTab(widget, *args)
        self._update_width()
        return index

    def insertTab(self, index: int, widget: QWidget | None,  # noqa: N802
                  *args: Any) -> int:
        index = super().insertTab(index, widget, *args)
        self._update_width()
        return index

    def setTabText(self, index: int, text: str | None) -> None:  # noqa: N802
        super().setTabText(index, text)
        self._update_width()

    def _update_width(self) -> None:
        """Ширина вкладки по самому длинному названию."""
        titles = [self.tabText(index) for index in range(self.count())]
        if not titles:
            return
        bar = self.tabBar()
        if bar is not None:
            bar.setStyleSheet(tab_stylesheet(tab_width(titles)))
