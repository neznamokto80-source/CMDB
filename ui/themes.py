"""
Дизайн-система CMDB: цвета, типографика и QSS для двух тем.

Палитры заданы в одном месте (DARK / LIGHT). Все стили строятся из этих
токенов, поэтому смена цвета меняет весь интерфейс сразу. Имена тем:
«Тёмная» и «Светлая»; старые имена (Catppuccin) понимаются как синонимы.
"""
from __future__ import annotations

from utils.paths import resource_path

# Шрифт названий вкладок задаётся темой — правило QTabBar::tab.
TAB_FONT_SIZE = 11

# Единая высота полей ввода: QSS-высота — это высота содержимого,
# поэтому из итоговой вычитаются вертикальные паддинги и рамки.
FIELD_HEIGHT = 32
FIELD_PADDING_V = 7
FIELD_BORDER = 1
FIELD_CONTENT_HEIGHT = FIELD_HEIGHT - 2 * FIELD_PADDING_V - 2 * FIELD_BORDER

FIELD_RULES = f"""
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QDateTimeEdit {{
    min-height: {FIELD_CONTENT_HEIGHT}px;
    max-height: {FIELD_CONTENT_HEIGHT}px;
    padding-top: {FIELD_PADDING_V}px;
    padding-bottom: {FIELD_PADDING_V}px;
}}
"""

#: Тёмная тема (Modern Enterprise Desktop UI).
DARK_TOKENS: dict[str, str] = {
    "bg": "#111827",
    "sidebar": "#0B1220",
    "surface": "#1B2636",
    "surface2": "#243247",
    "text": "#F1F5F9",
    "muted": "#94A3B8",
    "accent": "#06B6D4",
    "ok": "#10B981",
    "warn": "#F59E0B",
    "error": "#EF4444",
    "border": "#243247",
    "hover": "#243247",
    "input": "#111827",
    "header": "#0B1220",
    "alt": "#16202E",
    "selection": "#1E3A4A",
    "accent_text": "#0B1220",
    "shadow": "#0B1220",
    "violet": "#8B5CF6",
}

#: Светлая тема.
LIGHT_TOKENS: dict[str, str] = {
    "bg": "#F5F7FA",
    "sidebar": "#FFFFFF",
    "surface": "#FFFFFF",
    "surface2": "#EDF2F7",
    "text": "#172033",
    "muted": "#64748B",
    "accent": "#0891B2",
    "ok": "#059669",
    "warn": "#D97706",
    "error": "#DC2626",
    "border": "#DCE3EC",
    "hover": "#EDF2F7",
    "input": "#FFFFFF",
    "header": "#FFFFFF",
    "alt": "#F8FAFC",
    "selection": "#E0F2F7",
    "accent_text": "#FFFFFF",
    "shadow": "#CBD5E1",
    "violet": "#7C3AED",
}

DARK_NAME = "Тёмная"
LIGHT_NAME = "Светлая"

#: Старые имена тем → новые (совместимость с config.json и QSettings).
THEME_ALIASES: dict[str, str] = {
    "Тёмная (Catppuccin Mocha)": DARK_NAME,
    "Светлая (Catppuccin Latte)": LIGHT_NAME,
    "dark": DARK_NAME,
    "light": LIGHT_NAME,
}


def normalize_theme(name: str | None) -> str:
    """Приводит имя темы к «Тёмная» или «Светлая»."""
    text = str(name or "").strip()
    text = THEME_ALIASES.get(text, text)
    return text if text in (DARK_NAME, LIGHT_NAME) else DARK_NAME


def _arrow_url(name: str) -> str:
    """Путь к картинке стрелки для QSS (пустая строка, если файла нет)."""
    path = resource_path("assets", name)
    return path.as_posix() if path.exists() else ""


def _rgba(hex_color: str, alpha: float) -> str:
    """Цвет hex → rgba с прозрачностью (для мягких подложек значков)."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"


def build_qss(t: dict[str, str], arrow: str) -> str:
    """Собирает таблицу стилей из токенов темы."""
    return f"""
* {{ font-family: "Segoe UI", "Segoe UI Variable", Arial, sans-serif; }}
QMainWindow, QDialog, QWidget#content_area {{ background-color: {t['bg']}; }}
QWidget#topbar {{ background-color: {t['sidebar']}; border-bottom: 1px solid {t['border']}; }}
QLabel#brand {{ color: {t['text']}; font-size: 16px; font-weight: 700; }}
QLabel#page_title {{ color: {t['text']}; font-size: 22px; font-weight: 700; }}
QLabel#page_subtitle {{ color: {t['muted']}; font-size: 12px; }}
QLabel#section_title {{ color: {t['text']}; font-size: 15px; font-weight: 600; }}
QLabel#subtitle {{ color: {t['muted']}; font-size: 12px; }}
QLabel#hint, QLabel#tooltip {{ color: {t['muted']}; font-size: 11px; }}
QLabel#tooltip {{ font-style: italic; }}
QLabel#accent_chip {{ background-color: {t['surface2']}; color: {t['accent']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 3px 9px;
    font-size: 11px; font-weight: 600; }}
QLabel#warning {{ background-color: {t['surface2']}; color: {t['warn']};
    border: 1px solid {t['warn']}; border-radius: 6px; padding: 8px 12px;
    font-size: 12px; font-weight: 600; }}
QLabel#stat_title {{ color: {t['muted']}; font-size: 12px; }}
QLabel#stat_value {{ color: {t['text']}; font-size: 24px; font-weight: 700; }}
QLabel#stat_note {{ color: {t['muted']}; font-size: 11px; }}
QLabel#user_chip {{ color: {t['text']}; font-size: 12px; font-weight: 600; }}
QLabel#user_role {{ color: {t['muted']}; font-size: 11px; }}
QLabel {{ color: {t['text']}; }}

QFrame#stat_card, QFrame#panel {{ background-color: {t['surface']};
    border: 1px solid {t['border']}; border-radius: 8px; }}
QFrame#stat_card:hover {{ border-color: {t['accent']}; }}
QFrame#stat_accent {{ background-color: {t['surface2']}; border-radius: 6px; }}
QFrame#divider {{ background-color: {t['border']}; max-height: 1px; }}
QProgressBar#stat_bar {{ background-color: {t['surface2']}; border: none;
    border-radius: 3px; }}
QProgressBar#stat_bar::chunk {{ background-color: {t['accent']};
    border-radius: 3px; }}
QFrame#theme_pill {{ background-color: {t['surface2']};
    border: 1px solid {t['border']}; border-radius: 15px; }}
QPushButton#theme_segment {{ background-color: transparent; border: none;
    border-radius: 12px; padding: 3px; }}
QPushButton#theme_segment:hover {{ background-color: {t['hover']}; }}
QPushButton#theme_segment:checked {{ background-color: {t['accent']}; }}
QFrame#stat_icon_blue {{ background-color: {_rgba(t['accent'], 0.16)};
    border-radius: 8px; }}
QFrame#stat_icon_green {{ background-color: {_rgba(t['ok'], 0.16)};
    border-radius: 8px; }}
QFrame#stat_icon_orange {{ background-color: {_rgba(t['warn'], 0.16)};
    border-radius: 8px; }}
QFrame#stat_icon_violet {{ background-color: {_rgba(t['violet'], 0.16)};
    border-radius: 8px; }}
QFrame#change_icon_blue {{ background-color: {_rgba(t['accent'], 0.16)};
    border-radius: 6px; }}
QFrame#change_icon_green {{ background-color: {_rgba(t['ok'], 0.16)};
    border-radius: 6px; }}
QFrame#change_icon_orange {{ background-color: {_rgba(t['warn'], 0.16)};
    border-radius: 6px; }}
QFrame#change_icon_violet {{ background-color: {_rgba(t['violet'], 0.16)};
    border-radius: 6px; }}
QLabel#card_note_ok {{ color: {t['ok']}; font-size: 11px; }}
QLabel#card_note_warn {{ color: {t['warn']}; font-size: 11px; }}
QLabel#card_note_muted {{ color: {t['muted']}; font-size: 11px; }}
QPushButton#pager {{ background-color: transparent; border: 1px solid transparent;
    border-radius: 6px; padding: 4px 9px; min-width: 26px; color: {t['text']}; }}
QPushButton#pager:hover {{ background-color: {t['surface2']};
    border-color: {t['border']}; }}
QPushButton#pager_current {{ background-color: {t['accent']};
    color: {t['accent_text']}; border: none; border-radius: 6px;
    padding: 4px 9px; min-width: 26px; font-weight: 600; }}
QPushButton#link_button {{ background-color: transparent; border: none;
    color: {t['accent']}; padding: 2px 4px; font-size: 12px; }}
QPushButton#link_button:hover {{ color: {t['text']}; }}
QTableWidget#overview_table {{ background-color: transparent; border: none;
    alternate-background-color: transparent; gridline-color: transparent;
    font-size: 12px; }}
QTableWidget#overview_table::item {{ border-bottom: 1px solid {t['border']};
    padding: 4px 6px; }}
QTableWidget#overview_table::item:selected {{ background-color: {t['selection']}; }}

QWidget#sidebar_box {{ background-color: {t['sidebar']};
    border-right: 1px solid {t['border']}; }}
QListWidget#sidebar, QTreeWidget#sidebar {{ background-color: {t['sidebar']};
    border: none; padding: 6px 4px;
    outline: none; }}
QFrame#conn_panel {{ background-color: {t['surface']};
    border: 1px solid {t['border']}; border-radius: 8px; }}
QLabel#conn_caption {{ color: {t['muted']}; font-size: 11px; }}
QLabel#conn_value {{ color: {t['text']}; font-size: 12px; font-weight: 600; }}
QLabel#conn_dot {{ background-color: {t['ok']}; border-radius: 5px; }}
QWidget#conn_box {{ background-color: {t['sidebar']}; }}
QListWidget#sidebar::item, QTreeWidget#sidebar::item {{ color: {t['text']};
    padding: 8px 10px; border-radius: 6px; margin: 1px 2px; font-size: 13px; }}
QListWidget#sidebar::item:hover, QTreeWidget#sidebar::item:hover {{
    background-color: {t['hover']}; }}
QListWidget#sidebar::item:selected, QTreeWidget#sidebar::item:selected {{
    background-color: {t['selection']}; color: {t['accent']}; font-weight: 600; }}
QTreeWidget#sidebar::branch {{ background: transparent; }}
QTreeWidget#sidebar::item:disabled {{ color: {t['muted']}; }}

QScrollArea {{ background-color: {t['bg']}; border: none; }}
QScrollArea > QWidget {{ background-color: {t['bg']}; }}
QScrollArea > QWidget > QWidget {{ background-color: {t['bg']}; }}

QGroupBox {{ background-color: {t['surface']}; border: 1px solid {t['border']};
    border-radius: 8px; margin-top: 12px; padding-top: 20px; font-size: 13px;
    font-weight: 600; color: {t['text']}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 6px;
    color: {t['accent']}; }}
QLabel#filter_title {{ color: {t['accent']}; font-weight: 600; font-size: 11px;
    letter-spacing: 1px; }}

QLineEdit, QComboBox, QDateEdit, QDateTimeEdit {{ background-color: {t['input']};
    color: {t['text']}; border: 1px solid {t['border']}; border-radius: 6px;
    padding: 7px 10px; font-size: 13px; selection-background-color: {t['accent']};
    selection-color: {t['accent_text']}; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QDateTimeEdit:focus {{
    border-color: {t['accent']}; }}
QLineEdit:disabled, QComboBox:disabled {{ background-color: {t['surface2']};
    color: {t['muted']}; }}
QLineEdit[readOnly="true"] {{ background-color: {t['surface2']}; color: {t['muted']}; }}
QLineEdit#global_search {{ background-color: {t['surface']}; border-radius: 6px;
    padding-left: 12px; }}
QComboBox::drop-down {{ border: none; width: 26px; background: transparent; }}
QComboBox::down-arrow {{ image: url({arrow}); width: 12px; height: 8px; }}
QComboBox QAbstractItemView {{ background-color: {t['surface']}; color: {t['text']};
    border: 1px solid {t['border']}; selection-background-color: {t['selection']};
    selection-color: {t['accent']}; padding: 2px; }}

QSpinBox, QDoubleSpinBox {{ background-color: {t['input']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 4px 8px; }}

QPushButton {{ background-color: {t['surface2']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 7px 14px;
    font-size: 13px; }}
QPushButton:hover {{ background-color: {t['hover']}; border-color: {t['accent']}; }}
QPushButton:pressed {{ background-color: {t['selection']}; }}
QPushButton:disabled {{ color: {t['muted']}; border-color: {t['border']}; }}
QPushButton:focus {{ border-color: {t['accent']}; }}
QPushButton#primary {{ background-color: {t['accent']}; color: {t['accent_text']};
    border: none; border-radius: 6px; padding: 8px 16px; font-size: 13px;
    font-weight: 600; }}
QPushButton#primary:hover {{ background-color: {t['accent']}; border: 1px solid {t['text']}; }}
QPushButton#primary::menu-indicator {{ image: none; width: 0px; }}
QPushButton#primary:pressed {{ background-color: {t['accent']}; }}
QPushButton#primary:disabled {{ background-color: {t['surface2']}; color: {t['muted']}; }}
QPushButton#secondary {{ background-color: {t['surface2']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 7px 14px;
    font-size: 13px; }}
QPushButton#secondary:hover {{ border-color: {t['accent']}; }}
QPushButton#danger {{ background-color: transparent; color: {t['error']};
    border: 1px solid {t['error']}; border-radius: 6px; padding: 8px 16px;
    font-size: 13px; font-weight: 600; }}
QPushButton#danger:hover {{ background-color: {t['error']}; color: #FFFFFF; }}
QPushButton#icon_button {{ background-color: transparent; border: 1px solid transparent;
    border-radius: 6px; padding: 6px; }}
QPushButton#icon_button:hover {{ background-color: {t['surface2']};
    border-color: {t['border']}; }}
QPushButton#icon_button:checked {{ background-color: {t['selection']};
    border-color: {t['accent']}; }}

QTableView, QTableWidget {{ background-color: {t['surface']};
    alternate-background-color: {t['alt']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px;
    gridline-color: {t['border']}; font-size: 12px;
    selection-background-color: {t['selection']}; selection-color: {t['text']}; }}
QTableView::item, QTableWidget::item {{ padding: 5px 6px; }}
QTableView::item:selected, QTableWidget::item:selected {{
    background-color: {t['selection']}; }}
QHeaderView::section {{ background-color: {t['header']}; color: {t['muted']};
    border: none; border-bottom: 1px solid {t['border']};
    border-right: 1px solid {t['border']}; padding: 7px 8px;
    font-weight: 600; font-size: 11px; }}
QTableCornerButton::section {{ background-color: {t['header']}; border: none; }}

QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 6px;
    background-color: {t['surface']}; top: -1px; }}
QTabWidget::tab-bar {{ alignment: left; }}
QTabBar {{ background-color: transparent; }}
QTabBar::tab {{ background-color: transparent; color: {t['muted']}; border: none;
    border-bottom: 2px solid transparent; padding: 8px 14px;
    font-size: {TAB_FONT_SIZE}px; font-weight: 500; }}
QTabBar::tab:selected {{ color: {t['accent']}; border-bottom-color: {t['accent']}; }}
QTabBar::tab:hover {{ color: {t['text']}; }}

QMenuBar {{ background-color: {t['sidebar']}; color: {t['text']};
    border-bottom: 1px solid {t['border']}; }}
QMenuBar::item {{ padding: 5px 10px; background: transparent; }}
QMenuBar::item:selected {{ background-color: {t['surface2']}; border-radius: 4px; }}
QMenu {{ background-color: {t['surface']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background-color: {t['selection']}; color: {t['accent']}; }}
QMenu::separator {{ height: 1px; background-color: {t['border']}; margin: 4px 6px; }}

QToolBar {{ background-color: {t['bg']}; border: none; spacing: 6px; padding: 4px; }}
QSplitter::handle {{ background-color: {t['border']}; }}
QSplitter::handle:hover {{ background-color: {t['accent']}; }}

QStatusBar {{ background-color: {t['sidebar']}; color: {t['muted']};
    border-top: 1px solid {t['border']}; font-size: 11px; padding: 3px 10px; }}
QStatusBar QLabel {{ color: {t['muted']}; font-size: 11px; }}

QCheckBox, QRadioButton {{ color: {t['text']}; spacing: 6px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 3px;
    border: 1px solid {t['border']}; background-color: {t['input']}; }}
QCheckBox::indicator:hover {{ border-color: {t['accent']}; }}
QCheckBox::indicator:checked {{ background-color: {t['accent']};
    border-color: {t['accent']}; }}
QRadioButton::indicator {{ width: 15px; height: 15px; border-radius: 8px;
    border: 2px solid {t['border']}; background-color: transparent; }}
QRadioButton::indicator:checked {{ border-color: {t['accent']};
    background-color: {t['accent']}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; border: none; }}
QScrollBar::handle:vertical {{ background: {t['border']}; min-height: 28px;
    border-radius: 5px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0; border: none; background: none; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; border: none; }}
QScrollBar::handle:horizontal {{ background: {t['border']}; min-width: 28px;
    border-radius: 5px; margin: 2px; }}
QScrollBar::handle:horizontal:hover {{ background: {t['muted']}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0; border: none; background: none; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

QPlainTextEdit, QTextEdit, QTextBrowser {{ background-color: {t['input']};
    color: {t['text']}; border: 1px solid {t['border']}; border-radius: 6px;
    padding: 8px; font-family: 'Cascadia Code', 'Consolas', monospace;
    font-size: 12px; }}
QMessageBox {{ background-color: {t['surface']}; }}
QMessageBox QLabel {{ color: {t['text']}; }}
QToolTip {{ background-color: {t['surface']}; color: {t['text']};
    border: 1px solid {t['border']}; padding: 4px; }}
"""


DARK_THEME = build_qss(DARK_TOKENS, _arrow_url("arrow_down_light.png"))
LIGHT_THEME = build_qss(LIGHT_TOKENS, _arrow_url("arrow_down_dark.png"))

#: Готовые таблицы стилей: имя темы → QSS.
THEMES = {
    DARK_NAME: DARK_THEME + FIELD_RULES,
    LIGHT_NAME: LIGHT_THEME + FIELD_RULES,
}

#: Тема по умолчанию.
DEFAULT_THEME = DARK_NAME

#: Токены по имени темы.
TOKENS = {DARK_NAME: DARK_TOKENS, LIGHT_NAME: LIGHT_TOKENS}

# Акцентный цвет и цвет «архивных» строк для каждой темы.
ACCENTS = {name: tokens["accent"] for name, tokens in TOKENS.items()}
ARCHIVE_COLORS = {DARK_NAME: DARK_TOKENS["muted"], LIGHT_NAME: LIGHT_TOKENS["muted"]}
OK_COLORS = {name: tokens["ok"] for name, tokens in TOKENS.items()}
ERROR_COLORS = {name: tokens["error"] for name, tokens in TOKENS.items()}
WARN_COLORS = {name: tokens["warn"] for name, tokens in TOKENS.items()}
