"""
Темы интерфейса: обёртка совместимости над ui.design.

Палитры, QSS и константы живут в ui.design (tokens.py, qss.py). Этот модуль
сохраняет прежние имена (THEMES, DARK_THEME, LIGHT_THEME, DEFAULT_THEME,
ACCENTS, ARCHIVE_COLORS, OK_COLORS, ERROR_COLORS, FIELD_RULES и др.),
чтобы старые импорты и сохранённые имена тем в config.json работали.
"""
from __future__ import annotations

from ui.design import qss, tokens

#: Шрифт названий вкладок задаётся темой — правило QTabBar::tab.
TAB_FONT_SIZE = tokens.TAB_FONT_SIZE

#: Единая высота полей ввода (QSS-высота — высота содержимого).
FIELD_HEIGHT = tokens.FIELD_HEIGHT
FIELD_PADDING_V = tokens.FIELD_PADDING_V
FIELD_BORDER = tokens.FIELD_BORDER
FIELD_CONTENT_HEIGHT = tokens.FIELD_CONTENT_HEIGHT

FIELD_RULES = qss.FIELD_RULES

#: QSS темы без правил высоты полей (совместимость со старым API).
DARK_THEME = qss.render_qss("dark", include_fields=False)
LIGHT_THEME = qss.render_qss("light", include_fields=False)

#: Готовые таблицы стилей: имя темы → QSS.
THEMES = {
    tokens.THEME_NAMES["dark"]: qss.render_qss("dark"),
    tokens.THEME_NAMES["light"]: qss.render_qss("light"),
}

#: Тема по умолчанию.
DEFAULT_THEME = tokens.DEFAULT_THEME


def _palette_colors(role: str) -> dict[str, str]:
    """Роль палитры → hex-цвет для каждого совместимого имени темы."""
    return {
        name: tokens.get_palette(theme_id).get(role) or ""
        for theme_id, name in tokens.THEME_NAMES.items()
    }


# Акцентный цвет и цвет «архивных» строк для каждой темы.
ACCENTS = _palette_colors("accent")
ARCHIVE_COLORS = _palette_colors("text_muted")
OK_COLORS = _palette_colors("success")
ERROR_COLORS = _palette_colors("danger")
WARNING_COLORS = _palette_colors("warning")

__all__ = [
    "ACCENTS",
    "ARCHIVE_COLORS",
    "DARK_THEME",
    "DEFAULT_THEME",
    "ERROR_COLORS",
    "FIELD_BORDER",
    "FIELD_CONTENT_HEIGHT",
    "FIELD_HEIGHT",
    "FIELD_PADDING_V",
    "FIELD_RULES",
    "LIGHT_THEME",
    "OK_COLORS",
    "TAB_FONT_SIZE",
    "THEMES",
    "WARNING_COLORS",
]
