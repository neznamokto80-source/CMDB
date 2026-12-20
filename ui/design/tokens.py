"""
Дизайн-токены CMDB: палитры светлой и тёмной тем, отступы, радиусы, шрифты.

Базовые цвета взяты строго из раздела 4 ТЗ. Остальные роли (границы,
наведение, нажатие, выделение, фокус, отключённые состояния) вычисляются
из базовых цветов функцией mix(), поэтому новых «случайных» hex-цветов
в интерфейсе нет.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

# --------------------------------------------------------------------------- #
#  Базовые палитры из ТЗ (раздел 4)
# --------------------------------------------------------------------------- #

DARK_COLORS: dict[str, str] = {
    "bg": "#111827",
    "sidebar": "#0B1220",
    "surface": "#1B2636",
    "surface_2": "#243247",
    "text": "#F1F5F9",
    "text_muted": "#94A3B8",
    "accent": "#06B6D4",
    "success": "#10B981",
    "warning": "#F59E0B",
    "danger": "#EF4444",
}

LIGHT_COLORS: dict[str, str] = {
    "bg": "#F5F7FA",
    "sidebar": "#FFFFFF",
    "surface": "#FFFFFF",
    "surface_2": "#EDF2F7",
    "text": "#172033",
    "text_muted": "#64748B",
    "accent": "#0891B2",
    "success": "#059669",
    "warning": "#D97706",
    "danger": "#DC2626",
}

BASE_COLORS: dict[str, dict[str, str]] = {
    "dark": DARK_COLORS,
    "light": LIGHT_COLORS,
}

#: Идентификаторы тем.
THEME_IDS: tuple[str, ...] = ("dark", "light")

#: Совместимые имена тем (как в старых настройках config.json и QSettings).
THEME_NAMES: dict[str, str] = {
    "dark": "Тёмная (Catppuccin Mocha)",
    "light": "Светлая (Catppuccin Latte)",
}

DEFAULT_THEME_ID = "dark"
DEFAULT_THEME = THEME_NAMES[DEFAULT_THEME_ID]

#: Псевдонимы имён тем: старые длинные имена, короткие и русские.
_THEME_ALIASES: dict[str, str] = {
    "dark": "dark",
    "light": "light",
    "тёмная": "dark",
    "темная": "dark",
    "светлая": "light",
    THEME_NAMES["dark"].casefold(): "dark",
    THEME_NAMES["light"].casefold(): "light",
}


def resolve_theme_id(name: Any) -> str | None:
    """Идентификатор темы по имени (None — имя не распознано)."""
    if name is None:
        return None
    text = str(name).strip()
    if not text:
        return None
    return _THEME_ALIASES.get(text.casefold())


def normalize_theme_id(name: Any, default: str = DEFAULT_THEME_ID) -> str:
    """Идентификатор темы; неизвестное имя заменяется на тему по умолчанию."""
    return resolve_theme_id(name) or default


def theme_name(theme_id_or_name: Any) -> str:
    """Каноническое имя темы для меню и сохранения в настройках."""
    return THEME_NAMES.get(normalize_theme_id(theme_id_or_name))


# --------------------------------------------------------------------------- #
#  Работа с цветом
# --------------------------------------------------------------------------- #

def _rgb(color: str) -> tuple[int, int, int]:
    value = color.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        raise ValueError(f"Неверный цвет: {color!r}")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def mix(first: str, second: str, amount: float) -> str:
    """Смешивает два hex-цвета: amount=0 — first, amount=1 — second."""
    ratio = max(0.0, min(1.0, float(amount)))
    r1, g1, b1 = _rgb(first)
    r2, g2, b2 = _rgb(second)
    r = round(r1 + (r2 - r1) * ratio)
    g = round(g1 + (g2 - g1) * ratio)
    b = round(b1 + (b2 - b1) * ratio)
    return f"#{r:02X}{g:02X}{b:02X}"


# --------------------------------------------------------------------------- #
#  Палитра темы
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Palette:
    """Палитра одной темы: 10 базовых цветов ТЗ и вычисленные роли."""

    theme_id: str
    bg: str
    sidebar: str
    surface: str
    surface_2: str
    text: str
    text_muted: str
    accent: str
    success: str
    warning: str
    danger: str

    @property
    def is_dark(self) -> bool:
        return self.theme_id == "dark"

    @property
    def name(self) -> str:
        return THEME_NAMES[self.theme_id]

    def derived(self) -> dict[str, str]:
        """Вычисленные роли состояний, границ и поверхностей."""
        bg = self.bg
        sidebar = self.sidebar
        surface = self.surface
        surface_2 = self.surface_2
        text = self.text
        muted = self.text_muted
        accent = self.accent
        success = self.success
        warning = self.warning
        danger = self.danger

        border = mix(surface_2, muted, 0.25)
        border_strong = mix(surface_2, muted, 0.55)
        hover = mix(surface_2, text, 0.10)
        pressed = mix(surface_2, text, 0.20)
        selected = mix(accent, surface, 0.20)
        selected_hover = mix(accent, surface, 0.30)
        focus = accent
        disabled_bg = mix(surface_2, bg, 0.50)
        disabled_text = mix(muted, bg, 0.35)
        disabled_border = mix(border, bg, 0.40)

        input_bg = surface_2
        input_text = text
        input_border = border
        input_hover_border = mix(border, accent, 0.50)
        input_readonly_bg = mix(surface_2, bg, 0.35)
        input_readonly_text = mix(text, muted, 0.45)
        input_placeholder = mix(muted, surface_2, 0.25)

        on_accent = sidebar
        accent_hover = mix(accent, text, 0.12)
        accent_pressed = mix(accent, text, 0.24)
        danger_hover = mix(danger, text, 0.12)
        danger_pressed = mix(danger, text, 0.24)

        return {
            # Границы и состояния
            "border": border,
            "border_strong": border_strong,
            "border_focus": focus,
            "hover": hover,
            "pressed": pressed,
            "selected": selected,
            "selected_text": text,
            "selected_hover": selected_hover,
            "focus": focus,
            "disabled_bg": disabled_bg,
            "disabled_text": disabled_text,
            "disabled_border": disabled_border,
            "muted_text": muted,
            "link": accent,
            # Поля ввода
            "input_bg": input_bg,
            "input_text": input_text,
            "input_border": input_border,
            "input_hover_border": input_hover_border,
            "input_disabled_bg": disabled_bg,
            "input_disabled_text": disabled_text,
            "input_readonly_bg": input_readonly_bg,
            "input_readonly_text": input_readonly_text,
            "input_placeholder": input_placeholder,
            # Кнопки
            "button_bg": surface_2,
            "button_text": text,
            "button_border": border,
            "button_hover": hover,
            "button_pressed": pressed,
            "button_disabled_text": disabled_text,
            "button_disabled_border": disabled_border,
            "accent_hover": accent_hover,
            "accent_pressed": accent_pressed,
            "accent_text": on_accent,
            "danger_hover": danger_hover,
            "danger_pressed": danger_pressed,
            "danger_text": on_accent,
            "danger_button_bg": danger,
            # Боковая панель
            "sidebar_text": text,
            "sidebar_muted": muted,
            "sidebar_hover": mix(sidebar, text, 0.06),
            "sidebar_selected": mix(surface_2, accent, 0.14),
            "sidebar_selected_text": accent,
            "sidebar_border": border,
            # Таблицы
            "table_bg": surface,
            "table_alt": mix(surface, surface_2, 0.45),
            "table_text": text,
            "table_header_bg": sidebar,
            "table_header_text": accent,
            "table_border": border,
            "table_grid": mix(surface_2, bg, 0.35),
            "table_selected": selected,
            "table_selected_text": text,
            # Меню и панели
            "menubar_bg": sidebar,
            "menubar_text": text,
            "menu_bg": surface,
            "menu_text": text,
            "menu_selected_bg": surface_2,
            "menu_selected_text": accent,
            "menu_border": border,
            "statusbar_bg": sidebar,
            "statusbar_text": text,
            "statusbar_muted": muted,
            "statusbar_border": border,
            "toolbar_bg": bg,
            # Группы и карточки
            "group_bg": surface,
            "group_border": border,
            "group_title": accent,
            "card_bg": surface,
            "card_border": border,
            "card_title": text,
            # Вкладки
            "tabs_bg": sidebar,
            "tab_bg": sidebar,
            "tab_text": muted,
            "tab_selected_text": accent,
            "tab_hover_text": text,
            "tab_hover_bg": surface,
            "tab_pane_bg": bg,
            "tab_border": border,
            # Текст и подсказки
            "text_muted": muted,
            "tooltip_bg": surface,
            "tooltip_text": text,
            "tooltip_border": border,
            "chip_bg": surface_2,
            "chip_text": accent,
            "chip_border": border,
            "warning_bg": mix(surface, warning, 0.16),
            "warning_text": mix(warning, text, 0.25),
            "warning_border": warning,
            "success_bg": mix(surface, success, 0.16),
            "success_text": mix(success, text, 0.25),
            "danger_bg": mix(surface, danger, 0.16),
            "danger_border": danger,
            "accent_bg": mix(surface, accent, 0.16),
            # Метки статусов: тёмная подложка и контрастный текст в обеих темах.
            "badge_success_bg": mix(surface, success, 0.18),
            "badge_success_text": mix(success, text, 0.45),
            "badge_accent_bg": mix(surface, accent, 0.18),
            "badge_accent_text": mix(accent, text, 0.45),
            "badge_warning_bg": mix(surface, warning, 0.18),
            "badge_warning_text": mix(warning, text, 0.45),
            "badge_danger_bg": mix(surface, danger, 0.18),
            "badge_danger_text": mix(danger, text, 0.45),
            "badge_muted_bg": mix(surface, muted, 0.18),
            "badge_muted_text": mix(muted, text, 0.40),
            "code_bg": surface_2,
            "code_text": text,
            # Формы и элементы управления
            "checkbox_bg": input_bg,
            "checkbox_border": input_border,
            "checkbox_checked_bg": accent,
            "checkbox_checked_border": accent,
            "splitter": border,
            "splitter_hover": border_strong,
            "scrollbar_bg": sidebar,
            "scrollbar_handle": mix(surface_2, muted, 0.35),
            "scrollbar_handle_hover": mix(surface_2, muted, 0.65),
            # Печатный документ (всегда светлый лист)
            "print_border": border,
            "print_header_bg": surface_2,
            "print_text": text,
        }

    def get(self, role: str, default: str | None = None) -> str | None:
        """Цвет роли по имени."""
        if hasattr(self, role) and role not in ("derived", "get", "as_dict"):
            value = getattr(self, role)
            if isinstance(value, str):
                return value
        return self.derived().get(role, default)

    def __getattr__(self, name: str) -> str:
        # Вызывается только для отсутствующих атрибутов.
        if name.startswith("_"):
            raise AttributeError(name)
        roles = self.__dict__.get("_derived_cache")
        if roles is None:
            roles = self.derived()
            object.__setattr__(self, "_derived_cache", roles)
        if name in roles:
            return roles[name]
        raise AttributeError(f"Нет роли палитры: {name}")

    def as_dict(self) -> dict[str, str]:
        """Все роли палитры одной плоскостью (для шаблона QSS)."""
        result: dict[str, str] = {
            "theme_id": self.theme_id,
            "theme_name": self.name,
            "bg": self.bg,
            "sidebar": self.sidebar,
            "surface": self.surface,
            "surface_2": self.surface_2,
            "text": self.text,
            "text_muted": self.text_muted,
            "accent": self.accent,
            "success": self.success,
            "warning": self.warning,
            "danger": self.danger,
        }
        result.update(self.derived())
        return result

    def __getitem__(self, role: str) -> str:
        return self.as_dict()[role]


def get_palette(theme: Any) -> Palette:
    """Палитра темы по идентификатору или совместимому имени."""
    theme_id = normalize_theme_id(theme)
    return Palette(theme_id=theme_id, **BASE_COLORS[theme_id])


def palette(theme: Any = None) -> Palette:
    """Палитра темы (None — тема по умолчанию)."""
    if isinstance(theme, Palette):
        return theme
    return get_palette(DEFAULT_THEME_ID if theme is None else theme)


# --------------------------------------------------------------------------- #
#  Статусы (коды БД не меняются)
# --------------------------------------------------------------------------- #

STATUS_ROLES: dict[str, str] = {
    "active": "success",
    "stock": "accent",
    "storage": "accent",
    "repair": "warning",
    "written_off": "danger",
    "archived": "text_muted",
}


def status_role(value: str) -> str:
    """Роль палитры для кода статуса."""
    return STATUS_ROLES.get(str(value or ""), "text_muted")


def status_color_value(theme: Any, value: str) -> str:
    """Hex-цвет статуса в теме."""
    current = palette(theme)
    return current.get(status_role(value)) or current.text_muted


# --------------------------------------------------------------------------- #
#  Шкалы: отступы, радиусы, типографика
# --------------------------------------------------------------------------- #

SPACING: dict[str, int] = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 24,
}

RADIUS: dict[str, int] = {
    "sm": 4,
    "md": 6,
    "lg": 8,
    "xl": 12,
}

import sys

FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
FONT_MONO = "Consolas" if sys.platform == "win32" else "monospace"
FONT_SIZE: dict[str, int] = {
    "caption": 11,
    "small": 12,
    "body": 13,
    "subtitle": 13,
    "section_title": 16,
    "page_title": 22,
}

#: Единая высота полей ввода (как в прежней теме, чтобы формы не съехали).
FIELD_HEIGHT = 38
FIELD_PADDING_V = 8
FIELD_BORDER = 1
FIELD_CONTENT_HEIGHT = FIELD_HEIGHT - 2 * FIELD_PADDING_V - 2 * FIELD_BORDER
FIELD_HORIZONTAL_PADDING = 12

TAB_FONT_SIZE = FONT_SIZE["caption"]

__all__ = [
    "BASE_COLORS",
    "DARK_COLORS",
    "DEFAULT_THEME",
    "DEFAULT_THEME_ID",
    "FIELD_BORDER",
    "FIELD_CONTENT_HEIGHT",
    "FIELD_HEIGHT",
    "FIELD_HORIZONTAL_PADDING",
    "FIELD_PADDING_V",
    "FONT_FAMILY",
    "FONT_MONO",
    "FONT_SIZE",
    "LIGHT_COLORS",
    "Palette",
    "RADIUS",
    "SPACING",
    "STATUS_ROLES",
    "TAB_FONT_SIZE",
    "THEME_IDS",
    "THEME_NAMES",
    "get_palette",
    "mix",
    "normalize_theme_id",
    "palette",
    "resolve_theme_id",
    "status_color_value",
    "status_role",
    "theme_name",
]
