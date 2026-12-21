"""Проверка службы Windows: служба сообщает о запуске и пишет журнал."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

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
    monkeypatch.setattr(windows_service, "HOST_STATE_FILE",
                        tmp_path / "host_missing.json")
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
    assert "Нет файла настроек службы" in text


def test_elevated_command_does_not_repeat_exe(monkeypatch):
    """ShellExecuteExW получает EXE через lpFile, а не в параметрах."""
    from web import windows_service

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\CMDB\CMDB.exe")
    program, parameters = windows_service._elevated_command(
        ("install",), Path(r"C:\Temp\out.json")
    )
    assert program == r"C:\CMDB\CMDB.exe"
    assert parameters.startswith("--service-command --elevated-run")
    assert "CMDB.exe" not in parameters
    assert "--state=" in parameters
    assert parameters.endswith(" install")


def test_elevated_command_source_does_not_repeat_python(monkeypatch):
    """Из исходников python передаётся через lpFile, без повтора в аргументах."""
    from web import windows_service

    monkeypatch.delattr(sys, "frozen", raising=False)
    program, parameters = windows_service._elevated_command(
        ("start",), Path("out.json")
    )
    assert program == sys.executable
    assert sys.executable not in parameters
    assert "windows_service.py" in parameters
    assert "--elevated-run" in parameters


def test_service_settings_store_user_data_dir(tmp_path, monkeypatch):
    """Настройки службы хранят профиль пользователя для LocalSystem."""
    from web import windows_service

    monkeypatch.setattr(windows_service, "STATE_FILE", tmp_path / "web_service.json")
    monkeypatch.setattr(windows_service, "LOG_FILE", tmp_path / "logs" / "web_service.log")
    monkeypatch.setattr(windows_service, "_ensure_web_secret", lambda: None)
    monkeypatch.setenv("CMDB_DATA_DIR", str(tmp_path / "profile"))

    windows_service.save_service_settings("0.0.0.0", 8000)
    data = json.loads((tmp_path / "web_service.json").read_text(encoding="utf-8"))
    assert data["data_dir"] == str(tmp_path / "profile")
    env = windows_service.service_child_environment(data)
    assert env["CMDB_DATA_DIR"] == str(tmp_path / "profile")
    assert env["PYTHONUTF8"] == "1"


def test_sync_host_state_copies_settings(tmp_path, monkeypatch):
    """Копия настроек рядом с EXE нужна службе под LocalSystem."""
    from web import windows_service

    source = tmp_path / "profile" / "web_service.json"
    source.parent.mkdir(parents=True)
    source.write_text('{"command": ["x"]}', encoding="utf-8")
    host = tmp_path / "app" / "data" / "web_service.json"
    monkeypatch.setattr(windows_service, "HOST_STATE_FILE", host)

    windows_service._sync_host_state(source)
    assert host.read_text(encoding="utf-8") == source.read_text(encoding="utf-8")


def test_service_host_logs_missing_pywin32_reason(tmp_path, monkeypatch):
    """Причина ошибки запуска службы всегда пишется в журнал."""
    from web import windows_service

    monkeypatch.setattr(windows_service, "LOG_FILE", tmp_path / "web_service.log")
    monkeypatch.setattr(windows_service, "CmdbWebService", None)

    assert windows_service.run_service_host() == 2
    text = (tmp_path / "web_service.log").read_text(encoding="utf-8")
    assert "Ошибка запуска службы" in text
    assert "pywin32" in text


def test_user_data_dir_env_override(monkeypatch, tmp_path):
    """CMDB_DATA_DIR задаёт профиль явно (для службы Windows)."""
    from utils import paths

    override = tmp_path / "profile" / "CMDB"
    monkeypatch.setenv("CMDB_DATA_DIR", str(override))
    assert paths.user_data_dir() == override
    assert paths.data_dir() == override
