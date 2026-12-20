"""Проверка службы Windows: служба сообщает о запуске и пишет журнал."""
from __future__ import annotations

import json
import sys

import pytest


def test_service_reports_running_first(tmp_path, monkeypatch):
    from web import windows_service

    if windows_service.CmdbWebService is None:
        pytest.skip("pywin32 не установлен")
    state = tmp_path / "web_service.json"
    state.write_text(json.dumps({
        "command": [sys.executable, "-c", "pass"],
        "cwd": str(tmp_path),
        "log": str(tmp_path / "child.log"),
    }), encoding="utf-8")
    monkeypatch.setattr(windows_service, "STATE_FILE", state)
    monkeypatch.setattr(windows_service, "LOG_FILE", tmp_path / "service.log")

    calls: list[int] = []

    class FakeProcess:
        pid = 4242
        returncode = 0

        def poll(self):
            return 0

    monkeypatch.setattr(
        windows_service.subprocess, "Popen",
        lambda *args, **kwargs: FakeProcess(),
    )
    monkeypatch.setattr(
        windows_service.win32event, "WaitForSingleObject",
        lambda *args: windows_service.win32event.WAIT_OBJECT_0,
    )
    monkeypatch.setattr(windows_service.servicemanager, "LogMsg",
                        lambda *args: None)
    monkeypatch.setattr(windows_service.servicemanager, "LogErrorMsg",
                        lambda *args: None)

    service = object.__new__(windows_service.CmdbWebService)
    service.stop_event = None
    service.process = None
    service.ReportServiceStatus = lambda status: calls.append(status)
    service.SvcDoRun()

    assert calls and calls[0] == windows_service.win32service.SERVICE_RUNNING
    text = (tmp_path / "service.log").read_text(encoding="utf-8")
    assert "Служба запущена" in text
    assert "PID 4242" in text


def test_service_settings_bind_network_with_https():
    from ui.dialogs.web_server_dialog import WebServerDialog

    class FakeEdit:
        def text(self):
            return "127.0.0.1"

    class FakeController:
        def __init__(self):
            self.https = False
            self.asked = []

        def https_enabled(self):
            return self.https

        def ensure_https(self, host):
            self.asked.append(host)
            self.https = True
            return {"ok": True}

        def cert_file(self):
            return "C:/data/certs/cert.pem"

        def key_file(self):
            return "C:/data/certs/key.pem"

    dialog = type("DummyDialog", (), {})()
    dialog.host_edit = FakeEdit()
    dialog.controller = FakeController()
    target = WebServerDialog._service_network_settings(dialog)
    assert dialog.controller.asked == ["0.0.0.0"]
    assert target == (
        "0.0.0.0", "C:/data/certs/cert.pem", "C:/data/certs/key.pem",
    )


def test_service_missing_state_still_reports_running(tmp_path, monkeypatch):
    from web import windows_service

    if windows_service.CmdbWebService is None:
        pytest.skip("pywin32 не установлен")
    monkeypatch.setattr(windows_service, "STATE_FILE",
                        tmp_path / "missing.json")
    monkeypatch.setattr(windows_service, "LOG_FILE", tmp_path / "service.log")
    monkeypatch.setattr(windows_service.servicemanager, "LogMsg",
                        lambda *args: None)
    monkeypatch.setattr(windows_service.servicemanager, "LogErrorMsg",
                        lambda *args: None)
    calls: list[int] = []
    service = object.__new__(windows_service.CmdbWebService)
    service.stop_event = None
    service.process = None
    service.ReportServiceStatus = lambda status: calls.append(status)
    service.SvcDoRun()
    assert calls[0] == windows_service.win32service.SERVICE_RUNNING
    text = (tmp_path / "service.log").read_text(encoding="utf-8")
    assert "Ошибка запуска службы" in text
