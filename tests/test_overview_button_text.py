"""Кнопки «Обзора» должны помещать текст целиком при любой ширине окна."""
from __future__ import annotations

from PyQt5.QtWidgets import QPushButton

from ui.tabs.overview_tab import OverviewTab


def _buttons_fit(tab) -> list[str]:
    problems = []
    for button in tab.findChildren(QPushButton):
        if not button.isVisible() or not button.text().strip():
            continue
        metrics = button.fontMetrics()
        text_width = metrics.horizontalAdvance(button.text())
        icon_width = (
            button.iconSize().width()
            if button.icon() and not button.icon().isNull()
            else 0
        )
        spacing = 6 if icon_width else 0
        available = button.contentsRect().width()
        if text_width + icon_width + spacing > available + 2:
            problems.append(
                f"{button.text()!r}: нужно {text_width + icon_width + spacing}, "
                f"есть {available}"
            )
    return problems


def test_overview_buttons_text_fits(qapp, services):
    tab = OverviewTab(services, None)
    tab.show()
    qapp.processEvents()

    assert not _buttons_fit(tab), _buttons_fit(tab)

    for width in (1200, 900, 700, 500):
        tab.resize(width, 700)
        qapp.processEvents()
        problems = _buttons_fit(tab)
        assert not problems, f"ширина {width}: " + "; ".join(problems)


from ui.main_window import MainWindow
from utils.config import DEFAULTS, AppConfig
import copy
from ui.design import tokens


def _buttons_fit_widget(widget) -> list[str]:
    from PyQt5.QtWidgets import QPushButton

    problems = []
    for button in widget.findChildren(QPushButton):
        if not button.isVisible() or not button.text().strip():
            continue
        metrics = button.fontMetrics()
        text_width = metrics.horizontalAdvance(button.text())
        icon_width = (
            button.iconSize().width()
            if button.icon() and not button.icon().isNull()
            else 0
        )
        spacing = 6 if icon_width else 0
        available = button.contentsRect().width()
        if text_width + icon_width + spacing > available + 2:
            problems.append(
                f"{button.text()!r}: нужно {text_width + icon_width + spacing}, "
                f"есть {available}"
            )
    return problems


def test_all_panel_buttons_text_fits(qapp, services, tmp_path, monkeypatch):
    import os

    class FakeSettings:
        def __init__(self, *_args, **_kwargs):
            self.values = {}

        def value(self, key, default=None):
            return self.values.get(key, default)

        def setValue(self, key, value):
            self.values[key] = value

    monkeypatch.setattr("ui.main_window.QSettings", FakeSettings)
    config = AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))
    config.set("database", "path", str(services.database.path))
    config.set("ui", "theme", tokens.DEFAULT_THEME)
    win = MainWindow(services, config)
    win.resize(1200, 800)
    win.show()
    qapp.processEvents()

    tabs = [
        win.overview_tab, win.search_tab, win.drafts_tab, win.computers_tab,
        win.laptops_tab, win.printers_tab, win.monitors_tab, win.phones_tab,
        win.workplaces_tab, win.links_tab, win.assignments_tab, win.users_tab,
        win.tickets_tab, win.software_tab, win.inventory_tab, win.audit_tab,
        win.reports_tab, win.quality_tab, win.cartridges_tab, win.models_tab,
        win.statuses_tab, win.settings_tab,
    ] + list(win.dictionary_tabs)
    for tab in tabs:
        for width in (1200, 900, 700):
            tab.resize(width, 700)
            qapp.processEvents()
            problems = _buttons_fit_widget(tab)
            assert not problems, f"{type(tab).__name__} ширина {width}: " + "; ".join(problems)
    win.close()
    win.deleteLater()
    qapp.processEvents()
