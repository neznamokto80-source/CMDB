"""Тестовая БД (SQLite и внешние СУБД) и удалённый запуск через WMI."""
from __future__ import annotations

import base64
import secrets
import subprocess

from db.connection import Database
from ui.dialogs.help_dialog import GUIDE_HTML, WEB_HTML
from utils.testdb import create_test_database

REMOTE_USER = "user-" + secrets.token_hex(4)
REMOTE_PASSWORD = "Rem-" + secrets.token_hex(8)


def test_test_database_contains_software_and_licenses(tmp_path):
    target = tmp_path / "cmdb_test.db"
    created = create_test_database(target, count=4)
    assert created["software"] >= 5
    assert created["licenses"] >= 3
    assert created["license_devices"] >= 1
    database = Database(target)
    try:
        assert database.scalar("SELECT COUNT(*) FROM software") >= 5
        assert database.scalar("SELECT COUNT(*) FROM licenses") >= 3
        assert database.scalar("SELECT COUNT(*) FROM license_devices") >= 1
        names = {row["name"] for row in database.query("SELECT name FROM software")}
        assert "Windows 11 Pro" in names
        assert "7-Zip" in names
        expired = database.query_one(
            "SELECT valid_until FROM licenses WHERE license_key = ?",
            ("TEST-KES-0000-0000-0000",),
        )
        assert expired["valid_until"] == "2025-12-31"
    finally:
        database.close()


def test_help_and_readme_describe_new_features():
    for text in (
        "PostgreSQL", "MSSQL", "Oracle", "Массовые операции", "Передать дела",
        "Экспорт Excel", "Служба Windows", "Запустить удалённо",
        "Программы и лицензии", "WMI",
    ):
        assert text in GUIDE_HTML, text
    for text in (
        "Служба Windows", "Запустить удалённо", "Импорт", "Массовые операции",
        "Передать дела", "Экспорт Excel", "WMI",
    ):
        assert text in WEB_HTML, text
    from pathlib import Path

    readme = Path(__file__).resolve().parent.parent.joinpath("README.md").read_text(
        encoding="utf-8"
    )
    for text in (
        "PostgreSQL", "MSSQL", "Oracle", "Массовые операции", "Передать дела",
        "Экспорт Excel", "Служба Windows", "Запустить удалённо", "WMI",
        "make_test_db.py --engine",
    ):
        assert text in readme, text


def test_remote_start_windows_uses_wmi_and_sanitizes_token(tmp_path, monkeypatch):
    from web import server as web_server

    controller = web_server.WebServerController(
        root=tmp_path, db_path=tmp_path / "cmdb.db"
    )
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured["env"] = kwargs.get("env") or {}
        return subprocess.CompletedProcess(args, 0, "PID 1234", "")

    monkeypatch.setattr(web_server.subprocess, "run", fake_run)
    result = controller.remote_start_windows(
        "http://192.168.0.105:8000", REMOTE_USER, REMOTE_PASSWORD,
        r"D:\CMDB", token="abc\" & calc",
    )
    assert result["ok"] is True
    assert "192.168.0.105" in result["message"]
    assert captured["env"]["CMDB_REMOTE_HOST"] == "192.168.0.105"
    assert captured["env"]["CMDB_REMOTE_USER"] == REMOTE_USER
    assert captured["env"]["CMDB_REMOTE_PASSWORD"] == REMOTE_PASSWORD
    assert captured["env"]["CMDB_REMOTE_FOLDER"] == r"D:\CMDB"
    assert captured["env"]["CMDB_REMOTE_TOKEN"] == "abccalc"
    args = captured["args"]
    assert args[0] == "powershell.exe"
    assert "-EncodedCommand" in args
    script = base64.b64decode(args[-1]).decode("utf-16-le")
    assert "Invoke-CimMethod" in script
    assert "Win32_Process" in script
    assert "Test-Path" in script
    assert "ensure_https" in script
    assert "uvicorn web.main:app" in script
    assert "CMDB_REMOTE_PASSWORD" in script
    assert REMOTE_PASSWORD not in " ".join(args)
    assert "cmd /c" not in " ".join(args)


def test_remote_start_windows_requires_credentials(tmp_path):
    from web import server as web_server

    controller = web_server.WebServerController(
        root=tmp_path, db_path=tmp_path / "cmdb.db"
    )
    result = controller.remote_start_windows(
        "http://192.168.0.105:8000", "", "", r"C:\CMDB"
    )
    assert result["ok"] is False
    assert "пользователя и пароль" in result["message"]
    result = controller.remote_start_windows(
        "http://127.0.0.1:8000", REMOTE_USER, REMOTE_PASSWORD
    )
    assert result["ok"] is False
    assert "другого компьютера" in result["message"]


def test_remote_start_windows_rejects_bad_folder_and_maps_errors(
    tmp_path, monkeypatch
):
    from web import server as web_server

    controller = web_server.WebServerController(
        root=tmp_path, db_path=tmp_path / "cmdb.db"
    )
    result = controller.remote_start_windows(
        "http://192.168.0.105:8000", REMOTE_USER, REMOTE_PASSWORD,
        r'C:\CMDB" & calc'
    )
    assert result["ok"] is False
    assert "недопустимые символы" in result["message"]

    def fake_run(args, **kwargs):
        return subprocess.CompletedProcess(
            args, 1, "", "Не удалось запустить процесс: WMI вернул код 3"
        )

    monkeypatch.setattr(web_server.subprocess, "run", fake_run)
    result = controller.remote_start_windows(
        "http://192.168.0.105:8000", REMOTE_USER, REMOTE_PASSWORD,
        r"C:\CMDB"
    )
    assert result["ok"] is False
    assert "Нет доступа к WMI" in result["message"]
    assert "192.168.0.105\\имя" in result["message"]


def test_remote_start_timeout_is_reported_as_error(tmp_path, monkeypatch):
    from web import server as web_server

    controller = web_server.WebServerController(
        root=tmp_path, db_path=tmp_path / "cmdb.db"
    )

    def fake_run(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 20)

    monkeypatch.setattr(web_server.subprocess, "run", fake_run)
    result = controller.remote_start(
        "ssh -o BatchMode=yes user@192.168.0.105 hostname"
    )
    assert result["ok"] is False
    assert "20 секунд" in result["message"]


def test_windows_service_install_error_with_zero_exit(tmp_path, monkeypatch):
    from web import windows_service

    def fake_run(args, **kwargs):
        return subprocess.CompletedProcess(
            args, 0,
            "Installing service CMDBWeb\nError installing service: "
            "Отказано в доступе. (5)\n", "",
        )

    monkeypatch.setattr(windows_service, "_is_admin", lambda: True)
    monkeypatch.setattr(windows_service.subprocess, "run", fake_run)
    result = windows_service._run_script("install")
    assert result["ok"] is False
    assert "администратора" in result["message"]


def test_windows_service_elevates_only_service_command(monkeypatch):
    from web import windows_service

    calls = []
    monkeypatch.setattr(windows_service, "_is_admin", lambda: False)
    monkeypatch.setattr(
        windows_service, "_run_script_elevated",
        lambda args: calls.append(args) or {"ok": True, "message": "ok"},
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("без прав администратора команда не должна идти напрямую")

    monkeypatch.setattr(windows_service.subprocess, "run", forbidden)
    result = windows_service._run_script("start")
    assert result["ok"] is True
    assert calls == [("start",)]


def test_webserver_dialog_has_three_tabs():
    from pathlib import Path

    source = Path(__file__).resolve().parent.parent.joinpath(
        "ui", "dialogs", "web_server_dialog.py"
    ).read_text(encoding="utf-8")
    for title in (
        "На этом компьютере",
        "Через службу на этом компьютере",
        "На другом компьютере",
    ):
        assert title in source
