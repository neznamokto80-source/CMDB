"""
Хелперы оформления: применение темы, акцентные цвета, подсветка ошибок.

Тема живёт в одном месте (ui/themes.py), а этот модуль запоминает текущую,
чтобы модели и делегаты могли взять цвет «архивной» строки без передачи
настроек через десяток конструкторов.
"""
from __future__ import annotations

from PyQt5.QtGui import QColor, QIcon
from PyQt5.QtWidgets import QApplication, QWidget

from ui.themes import (
    ACCENTS,
    ARCHIVE_COLORS,
    DEFAULT_THEME,
    ERROR_COLORS,
    OK_COLORS,
    THEMES,
)
from utils.paths import resource_path

# Текущая тема сессии.
_current_theme = DEFAULT_THEME

# Стиль подсветки поля с ошибкой валидации.
_ERROR_QSS = "border: 1px solid {color};"


def apply_theme(target=None, name: str | None = None) -> str:
    """Применяет тему к приложению (или виджету) и запоминает её.

    Возвращает имя реально применённой темы.
    """
    global _current_theme
    theme = name if name in THEMES else _current_theme
    _current_theme = theme
    widget = target if target is not None else QApplication.instance()
    if widget is not None:
        widget.setStyleSheet(THEMES[theme])
    return theme


def current_theme() -> str:
    """Имя текущей темы."""
    return _current_theme


def is_dark() -> bool:
    """Тёмная ли тема сейчас."""
    return _current_theme.startswith("Тёмная")


def accent_color() -> QColor:
    """Акцентный цвет темы."""
    return QColor(ACCENTS.get(_current_theme, "#89b4fa"))


def archive_color() -> QColor:
    """Цвет текста для архивных (закрытых) версий."""
    return QColor(ARCHIVE_COLORS.get(_current_theme, "#6c7086"))


def error_color() -> QColor:
    """Цвет ошибки."""
    return QColor(ERROR_COLORS.get(_current_theme, "#f38ba8"))


def ok_color() -> QColor:
    """Цвет успешного действия."""
    return QColor(OK_COLORS.get(_current_theme, "#a6e3a1"))


def mark_error(widget: QWidget) -> None:
    """Красная рамка у проблемного поля."""
    widget.setStyleSheet(_ERROR_QSS.format(color=error_color().name()))


def clear_error(widget: QWidget) -> None:
    """Снимает подсветку ошибки."""
    widget.setStyleSheet("")


def app_icon() -> QIcon:
    """Иконка приложения из assets/ (если файл есть)."""
    path = resource_path("assets", "cmdb.ico")
    return QIcon(str(path)) if path.exists() else QIcon()


def set_app_icon(app: QApplication) -> None:
    """Ставит иконку приложения и окна по умолчанию."""
    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
