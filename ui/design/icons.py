"""
Каркас загрузки иконок дизайн-системы.

Иконки лежат в assets/icons (PNG). Для тёмной и светлой темы можно держать
варианты в подпапках dark/ и light/; если варианта нет, берётся общий файл.
Пока набор иконок не добавлен (этапы 3–4), функции возвращают пустую QIcon,
поэтому существующее оформление не меняется.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PyQt5.QtGui import QIcon

from ui.design import theme
from utils.paths import resource_path

ICON_DIR = "icons"


def icon_path(name: str, theme_name: str | None = None) -> Path | None:
    """Путь к PNG-иконке с учётом темы (None, если файла нет)."""
    if not name:
        return None
    filename = name if name.lower().endswith(".png") else f"{name}.png"
    variant = theme_name or theme.current_theme_id()
    base = resource_path("assets", ICON_DIR)
    for candidate in (
        base / variant / filename,
        base / filename,
    ):
        if candidate.exists():
            return candidate
    return None


@lru_cache(maxsize=128)
def _load(path_text: str, variant: str) -> QIcon:
    # variant в ключе кэша: одна и та же иконка может отличаться по теме.
    return QIcon(path_text)


def get_icon(name: str, theme_name: str | None = None) -> QIcon:
    """Иконка по имени для текущей (или указанной) темы."""
    variant = theme_name or theme.current_theme_id()
    path = icon_path(name, variant)
    if path is None:
        return QIcon()
    return _load(str(path), variant)


def has_icon(name: str, theme_name: str | None = None) -> bool:
    """Есть ли файл иконки."""
    return icon_path(name, theme_name) is not None


def clear_cache() -> None:
    """Сбрасывает кэш загруженных иконок."""
    _load.cache_clear()


__all__ = ["ICON_DIR", "clear_cache", "get_icon", "has_icon", "icon_path"]
