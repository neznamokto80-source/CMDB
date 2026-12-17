"""
Хелперы оформления: тонкая обёртка совместимости над ui.design.theme.

Тема живёт в ui.design (tokens.py, qss.py, theme.py), а этот модуль
сохраняет прежние функции (apply_theme, current_theme, is_dark,
accent_color, archive_color, error_color, ok_color, mark_error, clear_error,
app_icon, set_app_icon), чтобы модели, диалоги и тесты работали без правок.
"""
from __future__ import annotations

from PyQt5.QtGui import QColor, QIcon
from PyQt5.QtWidgets import QApplication, QWidget

from ui.design import theme as _theme
from ui.design import tokens as _tokens
from utils.paths import resource_path


def apply_theme(target=None, name: str | None = None) -> str:
    """Применяет тему к приложению (или виджету) и запоминает её.

    Возвращает имя реально применённой темы.
    """
    return _theme.apply_theme(target, name)


def current_theme() -> str:
    """Имя текущей темы."""
    return _theme.current_theme()


def is_dark() -> bool:
    """Тёмная ли тема сейчас."""
    return _theme.is_dark()


def accent_color() -> QColor:
    """Акцентный цвет темы."""
    return _theme.color("accent")


def archive_color() -> QColor:
    """Цвет текста для архивных (закрытых) версий."""
    return _theme.color("text_muted")


def error_color() -> QColor:
    """Цвет ошибки."""
    return _theme.color("danger")


def ok_color() -> QColor:
    """Цвет успешного действия."""
    return _theme.color("success")


def warning_color() -> QColor:
    """Цвет предупреждения."""
    return _theme.color("warning")


def text_color() -> QColor:
    """Основной цвет текста."""
    return _theme.color("text")


def status_color(value: str) -> QColor:
    """Цвет статуса записи (совместимость с делегатом и 3.12)."""
    return QColor(_tokens.status_color_value(_theme.current_theme_id(), str(value or "")))


def muted_color() -> QColor:
    """Вторичный цвет текста."""
    return _theme.color("text_muted")


def mark_error(widget: QWidget) -> None:
    """Красная рамка у проблемного поля (цвет из темы)."""
    widget.setProperty("error", True)
    _theme.repolish(widget)


def clear_error(widget: QWidget) -> None:
    """Снимает подсветку ошибки."""
    widget.setProperty("error", False)
    _theme.repolish(widget)


def app_icon() -> QIcon:
    """Иконка приложения из assets/ (если файл есть)."""
    path = resource_path("assets", "cmdb.ico")
    return QIcon(str(path)) if path.exists() else QIcon()


def set_app_icon(app: QApplication) -> None:
    """Ставит иконку приложения и окна по умолчанию."""
    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)


__all__ = [
    "accent_color",
    "app_icon",
    "apply_theme",
    "archive_color",
    "clear_error",
    "current_theme",
    "error_color",
    "is_dark",
    "mark_error",
    "muted_color",
    "ok_color",
    "set_app_icon",
    "text_color",
    "warning_color",
]
