"""Ограничение запуска веб-сервера только администратором (3.25.0)."""
from __future__ import annotations

import copy
import secrets
import sys
from types import SimpleNamespace

import copy
import time

import pytest
from PyQt5.QtCore import QCoreApplication, QEvent, Qt
from PyQt5.QtTest import QTest

from ui import style
from ui.design import tokens
from ui.main_window import MainWindow
from utils.config import AppConfig, DEFAULTS

from ui.dialogs.help_dialog import HelpDialog
from ui.dialogs.database_dialog import DatabaseDialog
from utils.config import AppConfig, DEFAULTS

SECRET = secrets.token_urlsafe(32)


class FakeSettings:
    def __init__(self, *_args, **_kwargs):
        self.values = {}

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


@pytest.fixture()
def window(qapp, services, tmp_path, monkeypatch):
    monkeypatch.setattr("ui.main_window.QSettings", FakeSettings)
    config = AppConfig(
        path=tmp_path / "config.json",
        data=copy.deepcopy(DEFAULTS),
    )
    config.set("database", "path", str(services.database.path))
    config.set("ui", "theme", tokens.DEFAULT_THEME)
    win = MainWindow(services, config)
    win.resize(1366, 768)
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    style.apply_theme(qapp, tokens.DEFAULT_THEME)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()

def _set_role(window, role: str) -> None:
    window.services._role = role
    window.apply_roles()


@pytest.mark.parametrize("role", ["editor", "viewer", "requester"])
def test_web_controls_hidden_for_non_admin(window, role):
    _set_role(window, role)
    assert not window.web_action.isVisible()
    assert not window.web_button.isVisible()


def test_web_controls_visible_for_admin(window):
    _set_role(window, "admin")
    assert window.web_action.isVisible()
    assert window.web_button.isVisible()


def test_open_web_server_non_admin_does_not_open_dialog(window, monkeypatch):
    _set_role(window, "viewer")
    calls = {"n": 0}

    def fake_dialog(*args, **kwargs):
        calls["n"] += 1
        return None

    monkeypatch.setattr("ui.main_window.WebServerDialog", fake_dialog)
    window.open_web_server()
    assert calls["n"] == 0


def test_open_web_server_admin_opens_dialog(window, monkeypatch):
    _set_role(window, "admin")
    calls = {"n": 0}

    class FakeDialog:
        def __init__(self, *args, **kwargs):
            calls["n"] += 1

        def exec_(self):
            return None

    monkeypatch.setattr("ui.main_window.WebServerDialog", FakeDialog)
    window.open_web_server()
    assert calls["n"] == 1


def test_user_switch_does_not_restore_hidden_elements(window):
    _set_role(window, "viewer")
    assert not window.web_action.isVisible()
    assert not window.web_button.isVisible()
    _set_role(window, "admin")
    assert window.web_action.isVisible()
    assert window.web_button.isVisible()
    _set_role(window, "viewer")
    assert not window.web_action.isVisible()
    assert not window.web_button.isVisible()


def test_status_bar_schema_only_for_non_admin(window):
    status = window.status
    status._flash_timer.stop()
    status.set_admin(False)
    status.set_database("/secret/path.db", 7)
    assert status.db_label.text() == "схема v7"
    assert "/secret/path.db" not in status.db_label.text()
    assert status.db_label.toolTip() == ""


def test_settings_path_hidden_for_non_admin(window):
    _set_role(window, "viewer")
    assert not window.settings_tab.database_group.isVisible()
    assert not window.settings_tab.path_edit.isVisible()
    assert not window.settings_tab.network_hint.isVisible()
    assert not window.settings_tab.portal_note.isVisible()


def test_settings_path_visible_for_admin(window):
    from PyQt5.QtCore import QCoreApplication
    window.stack.setCurrentWidget(window.settings_tab)
    QCoreApplication.processEvents()
    _set_role(window, "admin")
    assert window.settings_tab.database_group.isVisible()
    assert window.settings_tab.path_edit.isVisible()


def test_help_web_tab_hidden_for_non_admin(window):
    _set_role(window, "viewer")
    dlg = HelpDialog(window)
    labels = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
    assert "Веб версия" not in labels
    assert dlg.tabs.count() == 3
    dlg.close()


def test_help_web_tab_visible_for_admin(window):
    _set_role(window, "admin")
    dlg = HelpDialog(services=window.services)
    labels = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
    assert "Веб версия" in labels
    dlg.close()


def test_database_dialog_path_hidden_for_non_admin(window):
    window.services._role = "viewer"
    dlg = DatabaseDialog(window.config, window, window.services)
    assert not dlg.path_edit.isVisible()
    assert not dlg.browse_button.isVisible()
    assert not dlg.current_label.isVisible()
    dlg.close()


def test_serve_web_non_admin_does_not_start(monkeypatch, tmp_path, capsys):
    import main

    config = AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))
    config.set("access", "role", "viewer")
    config.set("user", "current_user", "")
    monkeypatch.setattr("utils.config.load_config", lambda: config)

    called = {"run": 0}

    def fake_run(*args, **kwargs):
        called["run"] += 1

    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=fake_run))

    args = SimpleNamespace(
        serve_web=True, host="127.0.0.1", port=8000,
        ssl_certfile="", ssl_keyfile="",
    )
    result = main.serve_web(args)
    assert result != 0
    assert called["run"] == 0
    assert "администратор" in capsys.readouterr().err


def test_serve_web_admin_starts(monkeypatch, tmp_path, capsys):
    import main

    config = AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))
    config.set("access", "role", "admin")
    config.set("user", "current_user", "")
    monkeypatch.setattr("utils.config.load_config", lambda: config)
    monkeypatch.setenv("CMDB_WEB_SECRET", SECRET)

    called = {"run": 0}

    def fake_run(*args, **kwargs):
        called["run"] += 1

    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=fake_run))

    args = SimpleNamespace(
        serve_web=True, host="127.0.0.1", port=8000,
        ssl_certfile="", ssl_keyfile="",
    )
    result = main.serve_web(args)
    assert result == 0
    assert called["run"] == 1
