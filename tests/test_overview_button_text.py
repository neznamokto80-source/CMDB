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
