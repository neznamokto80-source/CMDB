"""
Загрузка иконок дизайн-системы.

Иконки лежат в assets/icons (PNG, Lucide). Для тёмной и светлой темы есть
варианты в подпапках dark/ и light/: обычный цвет и акцентный вариант
`<имя>_active.png` для выбранного пункта навигации. Если варианта нет,
берётся общий файл из assets/icons.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PyQt5.QtGui import QIcon
from PyQt5.QtCore import QSize

from ui.design import theme
from utils.paths import resource_path

ICON_DIR = "icons"


def icon_path(name: str, theme_name: str | None = None,
              active: bool = False) -> Path | None:
    """Путь к PNG-иконке с учётом темы и активного состояния (или None)."""
    if not name:
        return None
    stem = name[:-4] if name.lower().endswith(".png") else name
    if active:
        stem = f"{stem}_active"
    filename = f"{stem}.png"
    variant = theme_name or theme.current_theme_id()
    base = resource_path("assets", ICON_DIR)
    for candidate in (
        base / variant / filename,
        base / filename,
    ):
        if candidate.exists():
            return candidate
    return None


@lru_cache(maxsize=256)
def _load(path_text: str, variant: str) -> QIcon:
    # variant в ключе кэша: одна и та же иконка может отличаться по теме.
    return QIcon(path_text)


def get_icon(name: str, theme_name: str | None = None,
             active: bool = False) -> QIcon:
    """Иконка по имени для текущей (или указанной) темы."""
    variant = theme_name or theme.current_theme_id()
    path = icon_path(name, variant, active=active)
    if path is None and active:
        path = icon_path(name, variant, active=False)
    if path is None:
        return QIcon()
    return _load(str(path), variant)


def icon_pixmap(name: str, size: int = 20, theme_name: str | None = None,
                active: bool = False):
    """Готовая QPixmap нужного размера (пустая, если иконки нет)."""
    return get_icon(name, theme_name, active=active).pixmap(QSize(size, size))


def has_icon(name: str, theme_name: str | None = None) -> bool:
    """Есть ли файл иконки."""
    return icon_path(name, theme_name) is not None


def clear_cache() -> None:
    """Сбрасывает кэш загруженных иконок."""
    _load.cache_clear()


__all__ = [
    "ICON_DIR",
    "clear_cache",
    "get_icon",
    "has_icon",
    "icon_path",
    "icon_pixmap",
]
