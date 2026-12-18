"""Тесты дизайн-системы: токены, QSS, смена темы и отсутствие обходных цветов."""
from __future__ import annotations

import re
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QTableWidgetItem

from ui.design import qss, theme, tokens
from ui import style

ROOT = Path(__file__).resolve().parent.parent
UI_DIR = ROOT / "ui"
HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b")


def test_dark_palette_matches_spec():
    """Тёмная палитра строго по цветам ТЗ."""
    palette = tokens.get_palette("dark")
    assert palette.bg == "#111827"
    assert palette.sidebar == "#0B1220"
    assert palette.surface == "#1B2636"
    assert palette.surface_2 == "#243247"
    assert palette.text == "#F1F5F9"
    assert palette.text_muted == "#94A3B8"
    assert palette.accent == "#06B6D4"
    assert palette.success == "#10B981"
    assert palette.warning == "#F59E0B"
    assert palette.danger == "#EF4444"


def test_light_palette_matches_spec():
    """Светлая палитра строго по цветам ТЗ."""
    palette = tokens.get_palette("light")
    assert palette.bg == "#F5F7FA"
    assert palette.sidebar == "#FFFFFF"
    assert palette.surface == "#FFFFFF"
    assert palette.surface_2 == "#EDF2F7"
    assert palette.text == "#172033"
    assert palette.text_muted == "#64748B"
    assert palette.accent == "#0891B2"
    assert palette.success == "#059669"
    assert palette.warning == "#D97706"
    assert palette.danger == "#DC2626"


def test_palette_describes_all_states():
    """В палитре описаны границы, hover, pressed, selected, focus, disabled."""
    required = (
        "bg", "sidebar", "surface", "surface_2", "text", "text_muted",
        "accent", "success", "warning", "danger",
        "border", "border_focus", "hover", "pressed", "selected",
        "selected_text", "focus", "disabled_bg", "disabled_text",
        "input_bg", "input_border", "button_bg", "button_border",
        "table_bg", "table_alt", "table_header_bg", "menu_bg",
        "tooltip_bg", "scrollbar_handle", "code_bg",
    )
    for theme_id in tokens.THEME_IDS:
        palette = tokens.get_palette(theme_id)
        roles = palette.as_dict()
        for role in required:
            assert role in roles, f"{theme_id}: нет роли {role}"
            assert HEX_RE.fullmatch(roles[role]), f"{theme_id}.{role}={roles[role]}"


def test_theme_aliases_and_names():
    """Старые имена тем и короткие псевдонимы распознаются."""
    assert tokens.resolve_theme_id("Тёмная (Catppuccin Mocha)") == "dark"
    assert tokens.resolve_theme_id("Светлая (Catppuccin Latte)") == "light"
    assert tokens.resolve_theme_id("dark") == "dark"
    assert tokens.resolve_theme_id("light") == "light"
    assert tokens.resolve_theme_id("неизвестная") is None
    assert tokens.theme_name("light") == "Светлая (Catppuccin Latte)"
    from ui.themes import DEFAULT_THEME, THEMES

    assert set(THEMES) == {
        "Тёмная (Catppuccin Mocha)",
        "Светлая (Catppuccin Latte)",
    }
    assert DEFAULT_THEME in THEMES


def test_qss_is_generated_from_tokens_only():
    """Шаблон QSS не содержит hex-цветов, а результат берёт цвета темы."""
    assert HEX_RE.search(qss.QSS_TEMPLATE) is None
    dark_qss = qss.render_qss("dark")
    light_qss = qss.render_qss("light")
    assert "#111827" in dark_qss and "#06B6D4" in dark_qss
    assert "#F5F7FA" in light_qss and "#0891B2" in light_qss
    assert "#F5F7FA" not in dark_qss
    assert "#06B6D4" not in light_qss
    assert qss.FIELD_RULES in dark_qss
    assert qss.FIELD_RULES not in qss.render_qss("dark", include_fields=False)


def test_qss_keeps_old_object_names():
    """Старые objectName и псевдосостояния присутствуют в QSS."""
    dark_qss = qss.render_qss("dark")
    for selector in (
        "QTreeWidget#sidebar",
        "QListWidget#sidebar",
        "QLabel#filter_title",
        "QLabel#subtitle",
        "QLabel#section_title",
        "QLabel#hint",
        "QLabel#accent_chip",
        "QLabel#warning",
        "QPushButton#primary",
        "QPushButton#secondary",
        "QPushButton#danger",
        "QWidget#content_area",
        "QWidget#developer_card",
    ):
        assert selector in dark_qss, f"нет селектора {selector}"
    for state in (":hover", ":pressed", ":focus", ":selected", ":disabled"):
        assert state in dark_qss


def test_no_hardcoded_hex_colors_in_ui():
    """Цвета в ui заданы только в ui/design/tokens.py."""
    allowed = {UI_DIR / "design" / "tokens.py"}
    offenders: list[str] = []
    for path in sorted(UI_DIR.rglob("*.py")):
        if path in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        if HEX_RE.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_status_colors_come_from_tokens():
    """Цвета статусов и печати берутся из токенов обеих тем."""
    from ui.models.base import status_color

    assert style.is_dark() or style.current_theme() == tokens.DEFAULT_THEME
    assert status_color("repair").name().upper() == "#F59E0B"
    assert status_color("written_off").name().upper() == "#EF4444"
    assert status_color("active").name().upper() == "#10B981"
    printed = qss.print_css()
    assert tokens.get_palette("light").print_border in printed
    assert "#888" not in printed and "#eee" not in printed


def test_theme_switch_updates_app_and_emits_signal(qapp):
    """Смена темы без перезапуска: QSS, QPalette, сигнал и хелперы style."""
    seen: list[str] = []
    theme.theme_manager().themeChanged.connect(seen.append)
    try:
        light_name = style.apply_theme(qapp, tokens.THEME_NAMES["light"])
        assert light_name == "Светлая (Catppuccin Latte)"
        assert style.current_theme() == light_name
        assert style.is_dark() is False
        assert style.accent_color().name().upper() == "#0891B2"
        assert style.error_color().name().upper() == "#DC2626"
        assert style.warning_color().name().upper() == "#D97706"
        assert "#F5F7FA" in qapp.styleSheet()
        assert qapp.palette().window().color().name().upper() == "#F5F7FA"
        assert seen and seen[-1] == light_name

        dark_name = style.apply_theme(qapp, "dark")
        assert dark_name == "Тёмная (Catppuccin Mocha)"
        assert style.is_dark() is True
        assert style.accent_color().name().upper() == "#06B6D4"
        assert "#111827" in qapp.styleSheet()
        assert qapp.palette().window().color().name().upper() == "#111827"
        assert seen[-1] == dark_name
    finally:
        style.apply_theme(qapp, tokens.DEFAULT_THEME)
        theme.theme_manager().themeChanged.disconnect(seen.append)


def test_login_dialog_error_uses_theme_state(qapp):
    """Ошибка входа больше не задаёт цвет локальным setStyleSheet."""
    from ui.dialogs.login_dialog import LoginDialog

    dialog = LoginDialog(object())
    assert dialog.error_label.objectName() == "hint"
    assert dialog.error_label.property("state") == "error"
    assert dialog.error_label.styleSheet() == ""
    dialog.deleteLater()


def test_help_dialog_repaints_on_theme_change(qapp):
    """Открытая справка перекрашивает HTML и контакты при смене темы."""
    from ui.dialogs.help_dialog import HelpDialog

    dialog = HelpDialog()
    try:
        style.apply_theme(qapp, "light")
        assert "#0891B2" in dialog._css()
        assert "#172033" in dialog._css()
        assert "color:#0891B2" in dialog.contacts_label.text()
        browser, _html = dialog._browsers[0]
        assert "#172033" in browser.document().defaultStyleSheet()

        style.apply_theme(qapp, "dark")
        assert "#06B6D4" in dialog._css()
        assert "#F1F5F9" in dialog._css()
        assert "color:#06B6D4" in dialog.contacts_label.text()
    finally:
        style.apply_theme(qapp, tokens.DEFAULT_THEME)
        dialog.deleteLater()


def test_import_dialog_and_quality_tab_recolor(qapp, services):
    """Таблицы с сохранёнными цветами обновляются после смены темы."""
    from ui.dialogs.import_dialog import ImportDialog
    from ui.tabs.quality_tab import ProblemDelegate, QualityTab

    import_dialog = ImportDialog(services, None)
    quality = QualityTab(services)
    try:
        import_dialog.table.setRowCount(1)
        import_dialog.table.setColumnCount(1)
        item = QTableWidgetItem("Ошибка")
        item.setData(Qt.UserRole, "error")
        import_dialog.table.setItem(0, 0, item)

        quality.table.setRowCount(1)
        problem = QTableWidgetItem("Нет серийного номера")
        quality.table.setItem(0, 0, problem)

        style.apply_theme(qapp, "light")
        assert item.foreground().color().name().upper() == "#DC2626"
        delegate = quality.table.itemDelegateForColumn(0)
        assert isinstance(delegate, ProblemDelegate)
        assert theme.color("danger").name().upper() == "#DC2626"

        style.apply_theme(qapp, "dark")
        assert item.foreground().color().name().upper() == "#EF4444"
        assert theme.color("danger").name().upper() == "#EF4444"
    finally:
        style.apply_theme(qapp, tokens.DEFAULT_THEME)
        import_dialog.deleteLater()
        quality.deleteLater()


def test_model_repaints_after_theme_change(qapp, services):
    """Модель перерисовывает архивные строки после смены темы."""
    from ui.dialogs.import_dialog import ImportDialog  # noqa: F401
    from ui.models.base import Column, DictTableModel

    class SampleModel(DictTableModel):
        COLUMNS = (Column("key", "Ключ"),)

        def load_rows(self):
            return []

    model = SampleModel()
    model.set_rows([{"key": "A", "valid_to": "2024-01-01"}])
    index = model.index(0, 0)
    hits: list[object] = []
    model.dataChanged.connect(lambda *args: hits.append(args))
    try:
        style.apply_theme(qapp, "light")
        color = model.data(index, Qt.ForegroundRole)
        assert color.name().upper() == "#64748B"
        assert hits, "модель не сообщила о смене цвета"
        style.apply_theme(qapp, "dark")
        color = model.data(index, Qt.ForegroundRole)
        assert color.name().upper() == "#94A3B8"
    finally:
        style.apply_theme(qapp, tokens.DEFAULT_THEME)
        model.deleteLater()
