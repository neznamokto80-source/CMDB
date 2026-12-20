"""Проверка службы Windows: служба сообщает о запуске и пишет журнал."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest


def test_service_host_command_uses_exe_without_python(monkeypatch):
    """Службу запускает сам CMDB.exe, без Python и pywin32 на компьютере."""
    from web import windows_service

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\CMDB\CMDB.exe")
    assert windows_service._service_host_command() == [
        r"C:\CMDB\CMDB.exe", "--service-run",
    ]
    image_path = windows_service._service_image_path()
    assert windows_service._service_host_command() == [
        r"C:\CMDB\CMDB.exe", "--service-run",
    ]
    assert image_path == subprocess.list2cmdline(
        [r"C:\CMDB\CMDB.exe", "--service-run"]
    )
    assert "PythonService" not in image_path
    assert "web.windows_service" not in image_path


def test_service_host_command_source_uses_main(monkeypatch):
    """Из исходников служба запускается как python main.py --service-run."""
    from web import windows_service

    monkeypatch.delattr(sys, "frozen", raising=False)
    command = windows_service._service_host_command()
    assert command[0] == sys.executable
    assert command[1].endswith("main.py")
    assert command[-1] == "--service-run"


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
