"""
Генератор QSS из токенов дизайн-системы.

Один шаблон на обе темы: цвета подставляются из палитры (Palette).
Новые виджеты получают оформление через objectName и динамические
свойства Qt, поэтому старые objectName (primary, secondary, danger,
sidebar, hint и т.д.) продолжают работать без изменений.
"""
from __future__ import annotations

from functools import lru_cache
from string import Template
from typing import Any

from ui.design import tokens
from utils.paths import resource_path


def _arrow_url(name: str) -> str:
    """Путь к картинке стрелки для QSS (пустая строка, если файла нет)."""
    path = resource_path("assets", name)
    return path.as_posix() if path.exists() else ""


def _asset_url(*parts: str) -> str:
    """Путь к картинке из assets (пустая строка, если файла нет)."""
    path = resource_path("assets", *parts)
    return path.as_posix() if path.exists() else ""


#: Единые высота и отступы полей ввода.
FIELD_RULES = f"""
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QDateTimeEdit {{
    min-height: {tokens.FIELD_CONTENT_HEIGHT}px;
    max-height: {tokens.FIELD_CONTENT_HEIGHT}px;
    padding-top: {tokens.FIELD_PADDING_V}px;
    padding-bottom: {tokens.FIELD_PADDING_V}px;
}}
"""

QSS_TEMPLATE = """
QMainWindow, QDialog { background-color: $bg; color: $text; }
QWidget { color: $text; font-family: "$font_family"; font-size: ${font_body}px; }
QWidget#content_area { background-color: $bg; }

QListWidget#sidebar, QTreeWidget#sidebar {
    background-color: $sidebar; color: $sidebar_text;
    border: none; border-right: 1px solid $sidebar_border;
    padding: ${space_sm}px ${space_sm}px; outline: none;
    font-size: ${font_body}px;
}
QListWidget#sidebar {
    background-color: $sidebar; color: $sidebar_text;
    border: 1px solid $sidebar_border; border-radius: ${radius_lg}px;
    padding: ${space_sm}px; outline: none;
}
QListWidget#sidebar::item {
    color: $sidebar_text; padding: 10px 12px;
    border-radius: ${radius_lg}px; margin: 1px 0; font-size: ${font_body}px;
}
QListWidget#sidebar::item:hover { background-color: $sidebar_hover; }
QListWidget#sidebar::item:selected {
    background-color: $sidebar_selected; color: $sidebar_selected_text;
    font-weight: 600;
}
QTreeWidget#sidebar::item {
    color: $sidebar_text; padding: 8px 8px;
    border-radius: ${radius_lg}px; font-size: ${font_body}px;
    margin: 1px 0;
}
QTreeWidget#sidebar::item:hover { background-color: $sidebar_hover; }
QTreeWidget#sidebar::item:selected {
    background-color: $sidebar_selected; color: $sidebar_selected_text;
    font-weight: 600;
}
QTreeWidget#sidebar::item:disabled { color: $disabled_text; }
QTreeWidget#sidebar::branch { background: transparent; }
QTreeWidget#sidebar::branch:has-children:!has-siblings:closed,
QTreeWidget#sidebar::branch:closed:has-children:has-siblings {
    border-image: none; image: url($chevron_closed);
}
QTreeWidget#sidebar::branch:open:has-children:!has-siblings,
QTreeWidget#sidebar::branch:open:has-children:has-siblings {
    border-image: none; image: url($chevron_open);
}
QTreeWidget#sidebar[collapsed="true"]::item {
    padding: 8px 6px;
}
QTreeWidget#sidebar[collapsed="true"]::branch { image: none; }

QScrollArea { background-color: $bg; border: none; }
QScrollArea > QWidget { background-color: $bg; }
QScrollArea > QWidget > QWidget { background-color: $bg; }
QScrollArea#categories_scroll, QScrollArea#categories_scroll > QWidget,
QScrollArea#categories_scroll > QWidget > QWidget {
    background-color: transparent; border: none;
}

QGroupBox {
    background-color: $group_bg; border: 1px solid $group_border;
    border-radius: ${radius_lg}px; margin-top: 12px; padding-top: 20px;
    font-size: ${font_body}px; font-weight: 600; color: $text;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 16px; padding: 0 8px;
    color: $group_title;
}
QFrame[class="card"], QWidget#developer_card {
    background-color: $card_bg; border: 1px solid $card_border;
    border-radius: ${radius_xl}px;
}

QLabel { color: $text; background: transparent; }
QLabel#filter_title {
    color: $accent; font-weight: 600; font-size: ${font_small}px;
    letter-spacing: 1px;
}
QLabel#subtitle { color: $text_muted; font-size: ${font_small}px; }
QLabel#section_title { color: $text; font-size: ${font_section}px; font-weight: 700; }
QLabel#tooltip { color: $text_muted; font-size: ${font_caption}px; font-style: italic; }
QLabel#hint { color: $text_muted; font-size: ${font_caption}px; }
QLabel#hint[state="error"], QLabel[state="error"] { color: $danger; }
QLabel#hint[state="ok"], QLabel[state="ok"] { color: $success; }
QLabel#hint[state="muted"], QLabel[state="muted"] { color: $text_muted; }
QLabel#hint[state="warning"], QLabel[state="warning"] { color: $warning; }
QLabel#accent_chip {
    background-color: $chip_bg; color: $chip_text; border: 1px solid $chip_border;
    border-radius: ${radius_lg}px; padding: 4px 10px;
    font-size: ${font_caption}px; font-weight: 600;
}
QLabel#warning {
    background-color: $warning_bg; color: $warning_text;
    border: 1px solid $warning_border; border-radius: ${radius_md}px;
    padding: 8px 12px; font-size: ${font_small}px; font-weight: 600;
}
QLabel[badge="true"] {
    border-radius: ${radius_md}px; padding: 2px 8px;
    font-size: ${font_caption}px; font-weight: 600;
    background-color: $chip_bg; color: $chip_text;
}
QLabel[badge="true"][status="active"] {
    background-color: $badge_success_bg; color: $badge_success_text;
}
QLabel[badge="true"][status="stock"],
QLabel[badge="true"][status="storage"] {
    background-color: $badge_accent_bg; color: $badge_accent_text;
}
QLabel[badge="true"][status="repair"] {
    background-color: $badge_warning_bg; color: $badge_warning_text;
}
QLabel[badge="true"][status="written_off"] {
    background-color: $badge_danger_bg; color: $badge_danger_text;
}
QLabel[badge="true"][status="archived"] {
    background-color: $badge_muted_bg; color: $badge_muted_text;
}

QLineEdit, QComboBox, QDateEdit, QDateTimeEdit {
    background-color: $input_bg; color: $input_text; border: 1px solid $input_border;
    border-radius: ${radius_md}px; padding: 8px 12px; font-size: ${font_body}px;
    selection-background-color: $accent; selection-color: $accent_text;
}
QLineEdit:hover, QComboBox:hover, QDateEdit:hover, QDateTimeEdit:hover {
    border-color: $input_hover_border;
}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QDateTimeEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: $focus;
}
QLineEdit:disabled, QComboBox:disabled, QDateEdit:disabled,
QDateTimeEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    background-color: $input_disabled_bg; color: $input_disabled_text;
    border-color: $disabled_border;
}
QLineEdit[readOnly="true"] {
    background-color: $input_readonly_bg; color: $input_readonly_text;
}
QLineEdit[error="true"], QComboBox[error="true"], QDateEdit[error="true"],
QDateTimeEdit[error="true"], QSpinBox[error="true"], QDoubleSpinBox[error="true"] {
    border: 1px solid $danger;
}
QComboBox::drop-down { border: none; width: 26px; background: transparent; }
QComboBox::down-arrow { image: url($arrow); width: 12px; height: 8px; }
QComboBox QAbstractItemView {
    background-color: $menu_bg; color: $menu_text; border: 1px solid $menu_border;
    selection-background-color: $menu_selected_bg; selection-color: $menu_selected_text;
    padding: 2px; outline: none;
}

QSpinBox, QDoubleSpinBox {
    background-color: $input_bg; color: $input_text; border: 1px solid $input_border;
    border-radius: ${radius_md}px; padding: 4px 8px;
}

QPushButton {
    background-color: $button_bg; color: $button_text; border: 1px solid $button_border;
    border-radius: ${radius_lg}px; padding: 8px 16px; font-size: ${font_small}px;
}
QPushButton:hover { background-color: $button_hover; border-color: $border_strong; }
QPushButton:pressed { background-color: $button_pressed; }
QPushButton:focus { border-color: $focus; }
QPushButton:disabled {
    background-color: $disabled_bg; color: $button_disabled_text;
    border-color: $button_disabled_border;
}
QPushButton#primary {
    background-color: $accent; color: $accent_text; border: none;
    border-radius: ${radius_lg}px; padding: 10px 20px;
    font-size: ${font_body}px; font-weight: 600;
}
QPushButton#primary:hover { background-color: $accent_hover; }
QPushButton#primary:pressed { background-color: $accent_pressed; }
QPushButton#primary:focus { border: 1px solid $focus; }
QPushButton#primary:disabled {
    background-color: $disabled_bg; color: $disabled_text; border: none;
}
QPushButton#primary[size="large"] { font-size: 14px; padding: 10px 22px; }
QPushButton#secondary {
    background-color: $button_bg; color: $button_text; border: 1px solid $button_border;
    border-radius: ${radius_lg}px; padding: 8px 16px; font-size: ${font_small}px;
}
QPushButton#overview_action {
    background-color: $button_bg; color: $button_text; border: 1px solid $button_border;
    border-radius: ${radius_md}px; padding: 1px 8px; font-size: ${font_caption}px;
}
QPushButton#overview_action:hover {
    background-color: $button_hover; border-color: $border_strong;
}
QPushButton#overview_action:pressed { background-color: $button_pressed; }
QPushButton#overview_action:disabled {
    background-color: $disabled_bg; color: $disabled_text;
    border-color: $button_disabled_border;
}
QPushButton#secondary:hover { background-color: $button_hover; border-color: $border_strong; }
QPushButton#secondary:pressed { background-color: $button_pressed; }
QPushButton#secondary:disabled {
    background-color: $disabled_bg; color: $button_disabled_text;
    border-color: $button_disabled_border;
}
QPushButton#danger {
    background-color: $danger_button_bg; color: $danger_text;
    border: 1px solid $danger;
    border-radius: ${radius_lg}px; padding: 10px 20px;
    font-size: ${font_body}px; font-weight: 600;
}
QPushButton#danger:hover { background-color: $danger_hover; color: $danger_text; }
QPushButton#danger:pressed { background-color: $danger_pressed; color: $danger_text; }
QPushButton#danger:disabled {
    background-color: $disabled_bg; color: $disabled_text;
    border-color: $disabled_border;
}

QTableView, QTableWidget {
    background-color: $table_bg; alternate-background-color: $table_alt;
    color: $table_text; border: 1px solid $table_border;
    border-radius: ${radius_lg}px; gridline-color: $table_grid;
    font-size: ${font_small}px; selection-background-color: $table_selected;
    selection-color: $table_selected_text;
}
QTableView::item, QTableWidget::item { padding: 6px; }
QTableView::item:hover, QTableWidget::item:hover { background-color: $hover; }
QTableView::item:selected, QTableWidget::item:selected {
    background-color: $table_selected; color: $table_selected_text;
}
QTableView::item:disabled, QTableWidget::item:disabled { color: $disabled_text; }
QHeaderView { background-color: $table_header_bg; border: none; }
QHeaderView::section {
    background-color: $table_header_bg; color: $table_header_text; border: none;
    border-bottom: 1px solid $table_border; border-right: 1px solid $table_border;
    padding: 8px; font-weight: 600; font-size: ${font_small}px;
}
QTableCornerButton::section { background-color: $table_header_bg; border: none; }
QTableView QWidget, QTableWidget QWidget { background-color: $table_bg; }
QTableWidget#overview_table::item { padding: 2px 3px; }
QTableWidget#overview_table QHeaderView::section { padding: 5px 4px; }

QTableView#history_view {
    background-color: $table_bg; color: $table_text; border: none;
    gridline-color: transparent; font-size: ${font_small}px;
    selection-background-color: $table_selected;
    selection-color: $table_selected_text;
}
QTableView#history_view::item {
    padding: 8px 10px; border: none;
    border-bottom: 1px solid $table_grid;
}
QTableView#history_view::item:selected {
    background-color: $table_selected; color: $table_selected_text;
}
QTableView#history_view QHeaderView::section {
    background-color: $table_header_bg; color: $table_header_text;
    border: none; border-bottom: 1px solid $table_border;
    padding: 8px; font-weight: 600; font-size: ${font_small}px;
}

QTabWidget::pane {
    border: 1px solid $tab_border; border-radius: ${radius_lg}px;
    background-color: $tab_pane_bg; top: -1px;
}
QTabWidget::tab-bar { alignment: left; }
QTabBar { background-color: $tabs_bg; }
QTabBar::tab {
    background-color: $tab_bg; color: $tab_text; border: none;
    border-bottom: 2px solid transparent; padding: 8px 14px;
    font-size: ${font_caption}px; font-weight: 500;
}
QTabBar::tab:selected { color: $tab_selected_text; border-bottom-color: $accent; }
QTabBar::tab:hover { color: $tab_hover_text; background-color: $tab_hover_bg; }
QTabBar::tab:disabled { color: $disabled_text; }

QMenuBar {
    background-color: $menubar_bg; color: $menubar_text;
    border-bottom: 1px solid $border;
}
QMenuBar::item { padding: 6px 12px; background: transparent; }
QMenuBar::item:selected { background-color: $surface_2; border-radius: ${radius_md}px; }
QMenuBar::item:disabled { color: $disabled_text; }
QMenu {
    background-color: $menu_bg; color: $menu_text; border: 1px solid $menu_border;
    border-radius: ${radius_lg}px; padding: 6px;
}
QMenu::item { padding: 6px 24px 6px 12px; border-radius: ${radius_md}px; }
QMenu::item:selected { background-color: $menu_selected_bg; color: $menu_selected_text; }
QMenu::item:disabled { color: $disabled_text; }
QMenu::separator { height: 1px; background-color: $border; margin: 6px 8px; }

QToolBar { background-color: $toolbar_bg; border: none; spacing: 6px; padding: 4px; }
QSplitter::handle { background-color: $splitter; }
QSplitter::handle:hover { background-color: $splitter_hover; }

QStatusBar {
    background-color: $statusbar_bg; color: $statusbar_text;
    border-top: 1px solid $statusbar_border;
    font-size: ${font_caption}px; padding: 4px 12px;
}
QStatusBar QLabel { color: $statusbar_muted; font-size: ${font_caption}px; }

QCheckBox, QRadioButton { color: $text; spacing: 6px; }
QCheckBox:disabled, QRadioButton:disabled { color: $disabled_text; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: ${radius_sm}px;
    border: 1px solid $checkbox_border; background-color: $checkbox_bg;
}
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:focus { border-color: $focus; }
QCheckBox::indicator:checked {
    background-color: $checkbox_checked_bg; border-color: $checkbox_checked_border;
}
QCheckBox::indicator:disabled {
    background-color: $disabled_bg; border-color: $disabled_border;
}
QRadioButton::indicator {
    width: 16px; height: 16px; border-radius: 8px;
    border: 2px solid $checkbox_border; background-color: transparent;
}
QRadioButton::indicator:hover { border-color: $accent; }
QRadioButton::indicator:checked {
    border-color: $checkbox_checked_border; background-color: $checkbox_checked_bg;
}
QRadioButton::indicator:disabled { border-color: $disabled_border; }

QScrollBar:vertical { background: $scrollbar_bg; width: 12px; margin: 0; border: none; }
QScrollBar::handle:vertical {
    background: $scrollbar_handle; min-height: 28px;
    border-radius: ${radius_md}px; margin: 2px;
}
QScrollBar::handle:vertical:hover { background: $scrollbar_handle_hover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0; border: none; background: none;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: $scrollbar_bg; height: 12px; margin: 0; border: none; }
QScrollBar::handle:horizontal {
    background: $scrollbar_handle; min-width: 28px;
    border-radius: ${radius_md}px; margin: 2px;
}
QScrollBar::handle:horizontal:hover { background: $scrollbar_handle_hover; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0; border: none; background: none;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

QPlainTextEdit, QTextEdit, QTextBrowser {
    background-color: $code_bg; color: $code_text;
    border: 1px solid $border; border-radius: ${radius_lg}px;
    padding: 8px; selection-background-color: $accent; selection-color: $accent_text;
    font-family: "$font_mono", monospace; font-size: ${font_small}px;
}
QTextBrowser { font-family: "$font_family"; font-size: ${font_body}px; }
QMessageBox { background-color: $surface; }
QMessageBox QLabel { color: $text; }
QToolTip {
    background-color: $tooltip_bg; color: $tooltip_text;
    border: 1px solid $tooltip_border; padding: 4px;
}

QFrame#top_bar, QWidget#top_bar {
    background-color: $surface; color: $text;
    border-bottom: 1px solid $border;
}
QFrame#top_bar QLabel, QFrame#topbar_brand QLabel, QFrame#user_chip QLabel {
    background: transparent;
}
QFrame#topbar_brand, QFrame#user_chip { background: transparent; }
QFrame#topbar_separator { background-color: $border; border: none; }
QLabel#topbar_logo_text {
    color: $accent; font-size: 20px; font-weight: 700; letter-spacing: 1px;
}
QLabel#topbar_logo_subtitle {
    color: $text_muted; font-size: ${font_caption}px;
}
QLineEdit#global_search {
    background-color: $surface_2; color: $input_text;
    border: 1px solid $input_border; border-radius: ${radius_lg}px;
    padding-left: 8px; padding-right: 8px;
}
QLineEdit#global_search:hover { border-color: $input_hover_border; }
QLineEdit#global_search:focus {
    border-color: $focus; background-color: $surface;
}
QLineEdit#global_search[readOnly="true"] {
    background-color: $input_readonly_bg; color: $input_readonly_text;
}
QLabel#user_name { color: $text; font-size: ${font_small}px; font-weight: 600; }
QLabel#user_role { color: $text_muted; font-size: ${font_caption}px; }
QToolButton#icon_button {
    background-color: transparent; color: $text;
    border: 1px solid transparent; border-radius: ${radius_lg}px;
    padding: 6px;
}
QToolButton#icon_button:hover {
    background-color: $hover; border-color: $border;
}
QToolButton#icon_button:pressed { background-color: $pressed; }
QToolButton#icon_button:focus { border-color: $focus; }
QToolButton#icon_button:disabled { background-color: transparent; }
QPushButton#ghost {
    background-color: transparent; color: $text_muted;
    border: 1px solid transparent; border-radius: ${radius_lg}px;
    padding: 6px 12px; font-size: ${font_small}px;
}
QPushButton#ghost:hover {
    background-color: $hover; color: $text; border-color: $border;
}
QPushButton#ghost:pressed { background-color: $pressed; }
QPushButton#quick_action {
    background-color: $button_bg; color: $button_text;
    border: 1px solid $button_border; border-radius: ${radius_lg}px;
    padding: 7px 10px; font-size: ${font_small}px; text-align: left;
}
QPushButton#quick_action:hover {
    background-color: $button_hover; border-color: $accent;
}
QPushButton#quick_action:pressed { background-color: $button_pressed; }
QPushButton#quick_action:focus { border-color: $focus; }
QPushButton#quick_action:disabled {
    background-color: $disabled_bg; color: $button_disabled_text;
    border-color: $button_disabled_border;
}
QListWidget#search_popup {
    background-color: $menu_bg; color: $menu_text;
    border: 1px solid $menu_border; border-radius: ${radius_lg}px;
    padding: 6px; outline: none;
}
QListWidget#search_popup::item {
    padding: 8px 10px; border-radius: ${radius_md}px;
}
QListWidget#search_popup::item:hover,
QListWidget#search_popup::item:selected {
    background-color: $menu_selected_bg; color: $menu_selected_text;
}
QListWidget#search_popup::item:disabled { color: $text_muted; }
QWidget#overview_page, QWidget#overview_scroll { background-color: $bg; }
QLabel#page_title {
    color: $text; font-size: ${font_title}px; font-weight: 700;
}
QLabel#page_subtitle { color: $text_muted; font-size: ${font_small}px; }
QLabel#section_header {
    color: $text; font-size: ${font_section}px; font-weight: 600;
}
QFrame#kpi_card {
    background-color: $card_bg; border: 1px solid $card_border;
    border-radius: ${radius_xl}px;
}
QFrame#kpi_card:hover { border-color: $border_strong; }
QLabel#kpi_title {
    color: $text_muted; font-size: ${font_small}px; font-weight: 500;
}
QLabel#kpi_value { color: $text; font-size: 24px; font-weight: 700; }
QLabel#kpi_hint { color: $text_muted; font-size: ${font_caption}px; }
QLabel#kpi_icon, QLabel#stat_icon { background: transparent; }
QLabel#stat_label { color: $text; font-size: ${font_small}px; }
QLabel#stat_count { color: $text; font-size: ${font_small}px; font-weight: 600; }
QLabel#empty_state { color: $text_muted; font-size: ${font_body}px; padding: 16px; }
QProgressBar#stat_bar {
    background-color: $surface_2; border: none; border-radius: ${radius_sm}px;
    height: 8px; text-align: center;
}
QProgressBar#stat_bar::chunk {
    background-color: $accent; border-radius: ${radius_sm}px;
}
QProgressBar#stat_bar[status="active"]::chunk { background-color: $success; }
QProgressBar#stat_bar[status="stock"]::chunk,
QProgressBar#stat_bar[status="storage"]::chunk { background-color: $accent; }
QProgressBar#stat_bar[status="repair"]::chunk { background-color: $warning; }
QProgressBar#stat_bar[status="written_off"]::chunk { background-color: $danger; }
QProgressBar#stat_bar[status="archived"]::chunk { background-color: $text_muted; }

QWidget#avatar { border: 3px solid $accent; border-radius: 72px; background: transparent; }
QLabel#avatar_fallback {
    background-color: $surface_2; color: $text; font-weight: 700;
}
QLabel#developer_name {
    font-size: ${font_title}px; font-weight: 700; color: $text; background: transparent;
}
QLabel#developer_role {
    font-size: ${font_body}px; color: $text_muted; background: transparent;
}
QLabel#developer_contacts {
    font-size: 14px; color: $text; background: transparent; padding-top: 6px;
}
QLabel#developer_info {
    font-size: ${font_small}px; color: $text_muted; background: transparent;
}
QLabel#developer_copyright {
    font-size: ${font_caption}px; color: $text_muted;
}
"""


def _template_values(palette: tokens.Palette, arrow: str) -> dict[str, str]:
    values = palette.as_dict()
    values.update(
        {
            "font_family": tokens.FONT_FAMILY,
            "font_mono": tokens.FONT_MONO,
            "font_body": str(tokens.FONT_SIZE["body"]),
            "font_small": str(tokens.FONT_SIZE["small"]),
            "font_caption": str(tokens.FONT_SIZE["caption"]),
            "font_section": str(tokens.FONT_SIZE["section_title"]),
            "font_title": str(tokens.FONT_SIZE["page_title"]),
            "radius_sm": str(tokens.RADIUS["sm"]),
            "radius_md": str(tokens.RADIUS["md"]),
            "radius_lg": str(tokens.RADIUS["lg"]),
            "radius_xl": str(tokens.RADIUS["xl"]),
            "space_sm": str(tokens.SPACING["sm"]),
            "arrow": arrow,
            "chevron_closed": _asset_url("icons", palette.theme_id, "chevron-right.png"),
            "chevron_open": _asset_url("icons", palette.theme_id, "chevron-down.png"),
        }
    )
    return values


@lru_cache(maxsize=8)
def render_qss(theme: Any = tokens.DEFAULT_THEME_ID,
               include_fields: bool = True) -> str:
    """QSS темы из токенов. include_fields добавляет правила высоты полей."""
    theme_id = tokens.normalize_theme_id(theme)
    palette = tokens.get_palette(theme_id)
    arrow_name = "arrow_down_light.png" if palette.is_dark else "arrow_down_dark.png"
    text = Template(QSS_TEMPLATE).substitute(
        _template_values(palette, _arrow_url(arrow_name))
    )
    if include_fields:
        text += FIELD_RULES
    return text


def print_css() -> str:
    """CSS печатного документа (всегда светлые цвета из токенов)."""
    sheet = tokens.get_palette("light")
    return (
        "body { font-family: Arial, sans-serif; margin: 20px; "
        f"color: {sheet.print_text}; }}\n"
        "h1 { font-size: 16px; }\n"
        "table { border-collapse: collapse; width: 100%; font-size: 12px; }\n"
        f"th, td {{ border: 1px solid {sheet.print_border}; padding: 4px 6px; }}\n"
        f"th {{ background: {sheet.print_header_bg}; }}\n"
    )


__all__ = ["FIELD_RULES", "QSS_TEMPLATE", "print_css", "render_qss"]
