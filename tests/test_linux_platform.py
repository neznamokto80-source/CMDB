"""Тесты веток поведения для Linux (скрытие Windows-only UI и шрифты)."""
from __future__ import annotations

import importlib
import sys
from types import SimpleNamespace

import pytest

from ui.dialogs.web_server_dialog import WebServerDialog


def test_fonts_use_dejavu_on_linux(monkeypatch):
    import ui.design.tokens as tokens

    monkeypatch.setattr(sys, "platform", "linux")
    try:
        importlib.reload(tokens)
        assert tokens.FONT_FAMILY == "DejaVu Sans"
        assert tokens.FONT_MONO == "monospace"
    finally:
        monkeypatch.setattr(sys, "platform", "win32")
        importlib.reload(tokens)


def test_windows_only_ui_hidden_on_linux(qtbot, qapp, monkeypatch, tmp_path):
    import ui.dialogs.web_server_dialog as module

    monkeypatch.setattr(module, "is_windows", lambda: False)
    services = SimpleNamespace(database=SimpleNamespace(path=tmp_path / "cmdb.db"))
    dialog = WebServerDialog(services)
    qtbot.addWidget(dialog)

    tab_titles = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
    assert "Через службу на этом компьютере" not in tab_titles
    assert dialog.start_remote_button.isHidden()