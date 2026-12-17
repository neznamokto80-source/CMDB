"""
Хелперы оформления: применение темы, цвета токенов, подсветка ошибок.

Тема живёт в одном месте (ui/themes.py), а этот модуль запоминает текущую,
чтобы модели и делегаты могли взять цвет без передачи настроек через
десяток конструкторов.
"""
from __future__ import annotations

from PyQt5.QtGui import QColor, QIcon
from PyQt5.QtWidgets import QApplication, QWidget

from ui.themes import (
    ACCENTS,
    ARCHIVE_COLORS,
    DARK_NAME,
    DEFAULT_THEME,
    ERROR_COLORS,
    LIGHT_NAME,
    OK_COLORS,
    THEMES,
    TOKENS,
    WARN_COLORS,
    normalize_theme,
)
from utils.paths import resource_path

# Текущая тема сессии.
_current_theme = DEFAULT_THEME

# Стиль подсветки поля с ошибкой валидации.
_ERROR_QSS = "border: 1px solid {color};"


def apply_theme(target=None, name: str | None = None) -> str:
    """Применяет тему ко всему приложению и запоминает её.

    Возвращает имя реально применённой темы. Смена темы сразу обновляет
    все открытые окна и диалоги: стиль ставится на QApplication.
    """
    global _current_theme
    theme = normalize_theme(name) if name else _current_theme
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
    return _current_theme == DARK_NAME


def toggle_theme() -> str:
    """Переключает тему и возвращает новое имя."""
    return apply_theme(None, LIGHT_NAME if is_dark() else DARK_NAME)


def tokens() -> dict[str, str]:
    """Цветовые токены текущей темы."""
    return TOKENS.get(_current_theme, TOKENS[DEFAULT_THEME])


def color(name: str, fallback: str = "#06B6D4") -> QColor:
    """Цвет токена текущей темы."""
    return QColor(tokens().get(name, fallback))


def accent_color() -> QColor:
    """Акцентный цвет темы."""
    return QColor(ACCENTS.get(_current_theme, "#06B6D4"))


def archive_color() -> QColor:
    """Цвет текста для архивных (закрытых) версий."""
    return QColor(ARCHIVE_COLORS.get(_current_theme, "#94A3B8"))


def error_color() -> QColor:
    """Цвет ошибки."""
    return QColor(ERROR_COLORS.get(_current_theme, "#EF4444"))


def ok_color() -> QColor:
    """Цвет успешного действия."""
    return QColor(OK_COLORS.get(_current_theme, "#10B981"))


def warn_color() -> QColor:
    """Цвет предупреждения."""
    return QColor(WARN_COLORS.get(_current_theme, "#F59E0B"))


#: Статус → токен цвета метки.
STATUS_TONES = {
    "active": "ok",
    "works": "ok",
    "storage": "accent",
    "repair": "warn",
    "written_off": "muted",
    "fired": "muted",
}


def status_color(value: str) -> QColor:
    """Цвет метки статуса: зелёный, синий, оранжевый, серый."""
    tone = STATUS_TONES.get(str(value or ""), "muted")
    return color(tone, "#94A3B8")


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
