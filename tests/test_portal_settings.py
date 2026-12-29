"""Тесты настройки портала заявителя."""
from __future__ import annotations

import copy
import secrets

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from services.auth_service import AuthService  # noqa: E402
from utils.config import DEFAULTS, AppConfig, load_config  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402


SECRET = secrets.token_urlsafe(32)
PASSWORD = "Req-" + secrets.token_hex(8) + "!aA1"


def _client(tmp_path, portal_enabled=True, monkeypatch=None):
    if monkeypatch is not None:
        if portal_enabled:
            monkeypatch.setenv("CMDB_PORTAL_ENABLED", "1")
        else:
            monkeypatch.setenv("CMDB_PORTAL_ENABLED", "0")
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def test_portal_enabled_default_config():
    cfg_data = copy.deepcopy(DEFAULTS)
    assert cfg_data.get("portal", {}).get("enabled") is True


def test_portal_config_persist(tmp_path):
    path = tmp_path / "config.json"
    config = AppConfig(path=path, data=copy.deepcopy(DEFAULTS))
    config.set("portal", "enabled", False)
    config.save()
    reloaded = load_config(path)
    assert reloaded.section("portal").get("enabled") is False
    config2 = AppConfig(path=path, data=__import__("copy").deepcopy(DEFAULTS))
    config2.data = reloaded.data
    config2.set("portal", "enabled", True)
    config2.save()
    assert load_config(path).section("portal").get("enabled") is True


def test_portal_disabled_returns_404(tmp_path, monkeypatch):
    client = _client(tmp_path, portal_enabled=False, monkeypatch=monkeypatch)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add("requester", PASSWORD, "requester")
    assert client.post("/login", data={"login": "requester",
                                     "password": PASSWORD}).status_code == 403
    # no session established; portal pages still 404
    assert client.get("/portal").status_code == 404
    assert client.get("/portal/new").status_code == 404
    assert client.get("/portal/tickets").status_code == 404


def test_portal_enabled_works(tmp_path, monkeypatch):
    client = _client(tmp_path, portal_enabled=True, monkeypatch=monkeypatch)
    auth = AuthService(client.app.state.database, iterations=1000)
    auth.add("requester", PASSWORD, "requester")
    assert client.post("/login", data={"login": "requester",
                                     "password": PASSWORD}).status_code == 303
    assert client.get("/portal").status_code == 200



def test_settings_tab_has_portal_controls(qapp, services, tmp_path, monkeypatch):
    import copy
    monkeypatch.setattr("ui.main_window.QSettings", lambda *a, **k: type("S", (), {"value": lambda self, key, default=None: default, "setValue": lambda self, key, value: None})())
    from ui.main_window import MainWindow
    from utils.config import DEFAULTS, AppConfig
    config = AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))
    config.set("database", "path", str(services.database.path))
    win = MainWindow(services, config)
    qapp.processEvents()
    tab = win.settings_tab
    assert hasattr(tab, "portal_enabled_box")
    assert hasattr(tab, "portal_settings_btn")
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_portal_settings_dialog_opens_and_saves(qapp, tmp_path):
    pytest.importorskip("PyQt5")
    from ui.dialogs.portal_settings_dialog import PortalSettingsDialog
    from utils.config import DEFAULTS, AppConfig
    import copy
    config = AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))
    dlg = PortalSettingsDialog(config)
    assert dlg.windowTitle() == "Настройки портала заявителя"
    dlg.enabled_box.setChecked(False)
    dlg._save()
    assert config.section("portal").get("enabled") is False
    # reload
    assert config.section("portal").get("enabled") is False


def test_settings_tab_portal_button_opens_itsm_settings(qapp, services, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "ui.main_window.QSettings",
        lambda *a, **k: type(
            "S", (), {"value": lambda self, key, default=None: default,
                      "setValue": lambda self, key, value: None}
        )(),
    )
    from ui.main_window import MainWindow
    from utils.config import DEFAULTS, AppConfig
    from ui.dialogs.portal_settings_dialog import PortalSettingsDialog
    import copy

    config = AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))
    config.set("database", "path", str(services.database.path))
    win = MainWindow(services, config)
    qapp.processEvents()
    tab = win.settings_tab

    opened = {}

    def fake_exec(self):
        opened["dlg"] = self
        return 0

    orig_exec = PortalSettingsDialog.exec_
    PortalSettingsDialog.exec_ = fake_exec
    try:
        tab.portal_settings_btn.click()
        qapp.processEvents()
    finally:
        PortalSettingsDialog.exec_ = orig_exec

    assert "dlg" in opened, "Диалог настроек портала не открылся"
    dlg = opened["dlg"]
    assert dlg.windowTitle() == "Настройки портала заявителя"
    assert hasattr(dlg, "enabled_box")
    assert hasattr(dlg, "itsm_db_edit")
    assert dlg.itsm_db_edit is not None

    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_portal_settings_defaults(qapp, tmp_path):
    from ui.dialogs.portal_settings_dialog import PortalSettingsDialog
    from utils.config import DEFAULTS, AppConfig
    import copy

    config = AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))
    dlg = PortalSettingsDialog(config)
    assert dlg.enabled_box.isChecked() is True
    assert dlg.host_edit.text() == "127.0.0.1"
    assert dlg.port_spin.value() == 8000
    assert dlg.session_spin.value() == 480
    assert dlg.type_interaction_box.isChecked() is True
    assert dlg.type_incident_box.isChecked() is True
    assert dlg.type_change_box.isChecked() is True
    assert dlg.attachments_dir_edit.text() == "data/attachments"
    assert dlg.ticket_prefix_edit.text() == "HD-"
    assert dlg.ticket_counter_spin.value() == 1


def test_portal_settings_save_and_reload(qapp, tmp_path):
    from ui.dialogs.portal_settings_dialog import PortalSettingsDialog
    from utils.config import DEFAULTS, AppConfig, load_config
    import copy

    config = AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))
    dlg = PortalSettingsDialog(config)
    dlg.enabled_box.setChecked(False)
    dlg.host_edit.setText("0.0.0.0")
    dlg.port_spin.setValue(9000)
    dlg.session_spin.setValue(30)
    dlg.type_incident_box.setChecked(False)
    dlg.attachments_dir_edit.setText("data/files")
    dlg.ticket_prefix_edit.setText("TK-")
    dlg.ticket_counter_spin.setValue(42)
    dlg.itsm_db_edit.setText("data/custom_itsm.db")
    dlg._save()

    reloaded = load_config(tmp_path / "config.json")
    section = reloaded.section("portal")
    assert section.get("enabled") is False
    assert section.get("host") == "0.0.0.0"
    assert section.get("port") == 9000
    assert section.get("session_minutes") == 30
    assert section.get("ticket_types") == ["interaction", "change"]
    assert section.get("attachments_dir") == "data/files"
    assert section.get("ticket_prefix") == "TK-"
    assert section.get("ticket_counter") == 42
    assert section.get("db") == "data/custom_itsm.db"
