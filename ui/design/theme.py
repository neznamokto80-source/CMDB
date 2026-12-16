"""
Менеджер темы: текущая тема, сигнал смены и применение QSS ко всему приложению.

Единый механизм для всех окон, диалогов, справочников и таблиц:
  * QSS ставится на QApplication (или на переданный виджет-совместимости);
  * QPalette обновляется для нативных частей Qt;
  * менеджер испускает themeChanged(имя темы);
  * у всех виджетов, у которых есть refresh_theme(), вызывается обновление
    (справка, таблицы с сохранёнными цветами и т.п.).
"""
from __future__ import annotations

from typing import Any

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtGui import QColor, QPalette
from PyQt5.QtWidgets import QApplication, QWidget

from ui.design import qss, tokens

_current_theme_id: str = tokens.DEFAULT_THEME_ID


class ThemeManager(QObject):
    """Единственный источник сигнала о смене темы."""

    #: Аргумент — каноническое имя темы (как в ui.themes.THEMES).
    themeChanged = pyqtSignal(str)


_manager: ThemeManager | None = None


def theme_manager() -> ThemeManager:
    """Экземпляр менеджера темы (создаётся по первому обращению)."""
    global _manager
    if _manager is None:
        _manager = ThemeManager()
    return _manager


#: Удобный алиас для подключения: signal_theme_changed.
theme_changed = theme_manager().themeChanged


def current_theme_id() -> str:
    """Идентификатор текущей темы: dark или light."""
    return _current_theme_id


def current_theme() -> str:
    """Каноническое имя текущей темы (совместимо со старыми именами)."""
    return tokens.THEME_NAMES[_current_theme_id]


def is_dark() -> bool:
    """Тёмная ли тема сейчас."""
    return _current_theme_id == "dark"


def palette(theme: Any = None) -> tokens.Palette:
    """Палитра указанной темы (None — текущая тема)."""
    if theme is None:
        return tokens.get_palette(_current_theme_id)
    return tokens.get_palette(theme)


def color(role: str, theme: Any = None) -> QColor:
    """Цвет роли текущей (или указанной) темы."""
    value = palette(theme).get(role)
    return QColor(value) if value else QColor()


def color_hex(role: str, theme: Any = None) -> str:
    """Hex-строка роли текущей (или указанной) темы."""
    return palette(theme).get(role) or ""


def _apply_palette(app: QApplication, current: tokens.Palette) -> None:
    """Обновляет QPalette приложения для нативных элементов Qt."""
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(current.bg))
    pal.setColor(QPalette.WindowText, QColor(current.text))
    pal.setColor(QPalette.Base, QColor(current.input_bg))
    pal.setColor(QPalette.AlternateBase, QColor(current.table_alt))
    pal.setColor(QPalette.Text, QColor(current.text))
    pal.setColor(QPalette.Button, QColor(current.button_bg))
    pal.setColor(QPalette.ButtonText, QColor(current.button_text))
    pal.setColor(QPalette.BrightText, QColor(current.danger))
    pal.setColor(QPalette.Highlight, QColor(current.accent))
    pal.setColor(QPalette.HighlightedText, QColor(current.accent_text))
    pal.setColor(QPalette.ToolTipBase, QColor(current.tooltip_bg))
    pal.setColor(QPalette.ToolTipText, QColor(current.tooltip_text))
    pal.setColor(QPalette.Link, QColor(current.link))
    pal.setColor(QPalette.LinkVisited, QColor(current.link))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(current.disabled_text))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(current.disabled_text))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(current.disabled_text))
    pal.setColor(QPalette.Disabled, QPalette.Base, QColor(current.disabled_bg))
    pal.setColor(QPalette.Disabled, QPalette.Button, QColor(current.disabled_bg))
    placeholder = getattr(QPalette, "PlaceholderText", None)
    if placeholder is not None:
        pal.setColor(placeholder, QColor(current.input_placeholder))
    app.setPalette(pal)


def repolish(widget: QWidget) -> None:
    """Переприменяет QSS к виджету после смены динамических свойств."""
    style = widget.style()
    if style is None:
        return
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def refresh_theme_widgets() -> None:
    """Вызывает refresh_theme() у всех виджетов приложения, где он есть."""
    app = QApplication.instance()
    if app is None:
        return
    seen: set[int] = set()
    for widget in app.allWidgets():
        if id(widget) in seen:
            continue
        seen.add(id(widget))
        try:
            callback = getattr(widget, "refresh_theme", None)
        except RuntimeError:
            # Обёртка Qt уже удалена (deleteLater): пропускаем.
            continue
        if callable(callback):
            try:
                callback()
            except RuntimeError:
                continue
            except Exception:  # noqa: BLE001 - тема не должна ронять приложение
                pass


def apply_theme(target=None, name: str | None = None) -> str:
    """Применяет тему без перезапуска и возвращает её каноническое имя.

    target=None или QApplication — тема для всего приложения (все открытые
    окна, диалоги, справочники). Иное значение — совместимость со старым
    API: QSS ставится только на указанный виджет.
    """
    global _current_theme_id
    theme_id = tokens.resolve_theme_id(name)
    if theme_id is None:
        theme_id = _current_theme_id
    _current_theme_id = theme_id
    theme = tokens.THEME_NAMES[theme_id]

    app = QApplication.instance()
    if target is None:
        target = app
    if target is not None:
        target.setStyleSheet(qss.render_qss(theme_id))
    if app is not None and target is app:
        _apply_palette(app, tokens.get_palette(theme_id))
        refresh_theme_widgets()
    theme_manager().themeChanged.emit(theme)
    return theme


def reset_theme() -> None:
    """Служебный сброс к теме по умолчанию (для тестов)."""
    global _current_theme_id
    _current_theme_id = tokens.DEFAULT_THEME_ID


__all__ = [
    "ThemeManager",
    "apply_theme",
    "color",
    "color_hex",
    "current_theme",
    "current_theme_id",
    "is_dark",
    "palette",
    "refresh_theme_widgets",
    "repolish",
    "reset_theme",
    "theme_changed",
    "theme_manager",
]
