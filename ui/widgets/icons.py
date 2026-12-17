"""
Иконки интерфейса: единый набор линейных значков (стиль Fluent/Lucide).

Рисуются кодом через QPainter, без внешних файлов и шрифтов. Толщина
линий и размер одинаковые у всех значков. Цвет берётся из темы.
"""
from __future__ import annotations

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from ui import style

#: Размер значка в логических пикселях.
SIZE = 18

_cache: dict[tuple[str, str, str], QIcon] = {}


def _draw(name: str, color: str) -> QPixmap:
    """Рисует значок на прозрачном фоне с двойной плотностью пикселей."""
    ratio = 2
    pix = QPixmap(SIZE * ratio, SIZE * ratio)
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color), 1.6)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    s = SIZE
    if name == "overview":
        for x, y in ((2, 2), (10, 2), (2, 10), (10, 10)):
            painter.drawRoundedRect(QRectF(x, y, 6, 6), 1.2, 1.2)
    elif name == "computer":
        painter.drawRoundedRect(QRectF(2, 3, 14, 9), 1.5, 1.5)
        painter.drawLine(QPointF(6, 15), QPointF(12, 15))
        painter.drawLine(QPointF(9, 12), QPointF(9, 15))
    elif name == "device":
        painter.drawRoundedRect(QRectF(2, 4, 14, 10), 1.5, 1.5)
        painter.drawLine(QPointF(5, 8), QPointF(13, 8))
        painter.drawLine(QPointF(5, 11), QPointF(10, 11))
    elif name == "workplace":
        painter.drawLine(QPointF(2, 5), QPointF(16, 5))
        painter.drawLine(QPointF(4, 5), QPointF(4, 15))
        painter.drawLine(QPointF(14, 5), QPointF(14, 15))
        painter.drawLine(QPointF(4, 10), QPointF(14, 10))
    elif name == "user":
        painter.drawEllipse(QPointF(9, 6), 3, 3)
        path = QPainterPath()
        path.moveTo(3, 16)
        path.cubicTo(3, 11, 15, 11, 15, 16)
        painter.drawPath(path)
    elif name == "software":
        painter.drawRoundedRect(QRectF(2, 3, 14, 12), 1.5, 1.5)
        painter.drawLine(QPointF(2, 7), QPointF(16, 7))
        painter.drawLine(QPointF(6, 10), QPointF(6, 12))
        painter.drawLine(QPointF(9, 10), QPointF(9, 12))
    elif name == "maintenance":
        painter.drawLine(QPointF(4, 14), QPointF(11, 7))
        painter.drawEllipse(QPointF(12.5, 5.5), 2.5, 2.5)
        painter.drawLine(QPointF(3, 15), QPointF(5, 13))
    elif name == "inventory":
        painter.drawRoundedRect(QRectF(3, 2, 12, 14), 1.5, 1.5)
        painter.drawLine(QPointF(6, 6), QPointF(12, 6))
        painter.drawLine(QPointF(6, 9), QPointF(12, 9))
        painter.drawLine(QPointF(6, 12), QPointF(10, 12))
    elif name == "history":
        painter.drawEllipse(QPointF(9, 9), 6.5, 6.5)
        painter.drawLine(QPointF(9, 5), QPointF(9, 9))
        painter.drawLine(QPointF(9, 9), QPointF(12, 11))
    elif name == "dictionary":
        painter.drawRoundedRect(QRectF(3, 2, 12, 14), 1.5, 1.5)
        painter.drawLine(QPointF(6, 2), QPointF(6, 16))
    elif name == "settings":
        painter.drawEllipse(QPointF(9, 9), 2.5, 2.5)
        painter.drawEllipse(QPointF(9, 9), 6, 6)
    elif name == "search":
        painter.drawEllipse(QPointF(8, 8), 4.5, 4.5)
        painter.drawLine(QPointF(11.5, 11.5), QPointF(15.5, 15.5))
    elif name == "bell":
        path = QPainterPath()
        path.moveTo(4, 13)
        path.cubicTo(5, 11, 5, 9, 5, 7)
        path.cubicTo(5, 4, 7, 2, 9, 2)
        path.cubicTo(11, 2, 13, 4, 13, 7)
        path.cubicTo(13, 9, 13, 11, 14, 13)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(7.5, 15), QPointF(10.5, 15))
    elif name == "sun":
        painter.drawEllipse(QPointF(9, 9), 3, 3)
        for dx, dy in ((0, -6.5), (0, 6.5), (-6.5, 0), (6.5, 0),
                       (-4.6, -4.6), (4.6, 4.6), (-4.6, 4.6), (4.6, -4.6)):
            painter.drawLine(QPointF(9 + dx * 0.75, 9 + dy * 0.75),
                             QPointF(9 + dx, 9 + dy))
    elif name == "moon":
        path = QPainterPath()
        path.moveTo(13, 11)
        path.cubicTo(9, 12, 6, 9, 7, 5)
        path.cubicTo(4, 6, 3, 10, 5, 13)
        path.cubicTo(7, 16, 11, 16, 13, 13)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "menu":
        for y in (4, 9, 14):
            painter.drawLine(QPointF(3, y), QPointF(15, y))
    elif name == "plus":
        painter.drawLine(QPointF(9, 3), QPointF(9, 15))
        painter.drawLine(QPointF(3, 9), QPointF(15, 9))
    elif name == "link":
        painter.drawRoundedRect(QRectF(2, 7, 7, 4), 2, 2)
        painter.drawRoundedRect(QRectF(9, 7, 7, 4), 2, 2)
    elif name == "report":
        painter.drawLine(QPointF(3, 15), QPointF(15, 15))
        painter.drawLine(QPointF(5, 15), QPointF(5, 9))
        painter.drawLine(QPointF(9, 15), QPointF(9, 4))
        painter.drawLine(QPointF(13, 15), QPointF(13, 7))
    elif name == "check":
        painter.drawEllipse(QPointF(9, 9), 6.5, 6.5)
        painter.drawLine(QPointF(6, 9), QPointF(8.5, 11.5))
        painter.drawLine(QPointF(8.5, 11.5), QPointF(12.5, 6.5))
    elif name == "filter":
        path = QPainterPath()
        path.moveTo(2, 3)
        path.lineTo(16, 3)
        path.lineTo(10.5, 9.5)
        path.lineTo(10.5, 15)
        path.lineTo(7.5, 13.5)
        path.lineTo(7.5, 9.5)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "download":
        painter.drawLine(QPointF(9, 2), QPointF(9, 11))
        painter.drawLine(QPointF(5.5, 8), QPointF(9, 11.5))
        painter.drawLine(QPointF(12.5, 8), QPointF(9, 11.5))
        painter.drawLine(QPointF(3, 15), QPointF(15, 15))
    elif name == "dots":
        for x in (4, 9, 14):
            painter.drawEllipse(QPointF(x, 9), 1, 1)
    elif name == "chevron_left":
        painter.drawLine(QPointF(11, 4), QPointF(6, 9))
        painter.drawLine(QPointF(6, 9), QPointF(11, 14))
    elif name == "chevron_right":
        painter.drawLine(QPointF(7, 4), QPointF(12, 9))
        painter.drawLine(QPointF(12, 9), QPointF(7, 14))
    elif name == "edit":
        painter.drawLine(QPointF(3, 15), QPointF(13, 5))
        painter.drawLine(QPointF(11, 3), QPointF(15, 7))
        painter.drawLine(QPointF(3, 15), QPointF(5, 15))
    elif name == "note":
        painter.drawRoundedRect(QRectF(3, 2, 12, 14), 1.5, 1.5)
        painter.drawLine(QPointF(6, 6), QPointF(12, 6))
        painter.drawLine(QPointF(6, 9), QPointF(12, 9))
        painter.drawLine(QPointF(6, 12), QPointF(9, 12))
    elif name == "sync":
        painter.drawArc(QRectF(3, 3, 12, 12), 40 * 16, 280 * 16)
        painter.drawLine(QPointF(13, 2), QPointF(14, 6))
        painter.drawLine(QPointF(13, 2), QPointF(9, 3))
    else:
        painter.drawEllipse(QPointF(9, 9), 5, 5)
    painter.end()
    return pix


def icon(name: str, color: str | None = None, selected: str | None = None) -> QIcon:
    """Значок по имени. selected — цвет для выбранного пункта меню."""
    base = color or style.tokens().get("muted", "#94A3B8")
    active = selected or style.tokens().get("accent", "#06B6D4")
    key = (name, base, active)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    result = QIcon()
    result.addPixmap(_draw(name, base), QIcon.Normal, QIcon.Off)
    result.addPixmap(_draw(name, active), QIcon.Selected, QIcon.Off)
    result.addPixmap(_draw(name, active), QIcon.Active, QIcon.Off)
    _cache[key] = result
    return result


def clear_cache() -> None:
    """Сбрасывает кэш значков (после смены темы)."""
    _cache.clear()
