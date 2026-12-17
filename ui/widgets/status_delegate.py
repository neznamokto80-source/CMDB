"""
Делегат статусов: рисует статус компактной цветной меткой.

Цвет метки берётся из темы по коду статуса: «Активен» — зелёный,
«На складе» — синий, «В ремонте» — оранжевый, «Списан» — серый.
"""
from __future__ import annotations

from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QColor, QFontMetrics, QPainter, QPen
from PyQt5.QtWidgets import (
    QApplication,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from ui import style


class StatusChipDelegate(QStyledItemDelegate):
    """Метка статуса вместо обычного текста ячейки."""

    def paint(self, painter: QPainter, option, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        widget = opt.widget
        app_style = widget.style() if widget is not None else QApplication.style()
        app_style.drawControl(QStyle.CE_ItemViewItem, opt, painter, widget)
        if not text:
            return
        raw = str(index.data(Qt.UserRole) or "")
        color = style.status_color(raw)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        font = painter.font()
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1.0))
        painter.setFont(font)
        metrics = QFontMetrics(font)
        width = metrics.horizontalAdvance(text) + 18
        height = min(22, option.rect.height() - 4)
        rect = QRectF(
            option.rect.left() + 6,
            option.rect.top() + (option.rect.height() - height) / 2,
            width,
            height,
        )
        fill = QColor(color)
        fill.setAlpha(38)
        border = QColor(color)
        border.setAlpha(130)
        painter.setBrush(fill)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(rect, height / 2, height / 2)
        painter.setPen(QPen(color))
        painter.drawText(rect, Qt.AlignCenter, text)
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setWidth(size.width() + 18)
        return size
