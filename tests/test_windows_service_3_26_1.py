"""Служба Windows (3.26.1): проверка настроек и понятные ошибки запуска."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest


def test_read_settings_falls_back_to_project_data_for_dist(tmp_path, monkeypatch):
    from web import windows_service

    dist = tmp_path / "dist"
    dist.mkdir()
    legacy = tmp_path / "data" / "web_service.json"
    legacy.parent.mkdir()
    legacy.write_text(json.dumps({
        "command": [sys.executable, str(tmp_path / "main.py"), "--serve-web"],
        "cwd": str(tmp_path),
    }), encoding="utf-8")
    monkeypatch.setattr(windows_service, "ROOT", dist)
    monkeypatch.setattr(windows_service, "STATE_FILE", tmp_path / "profile" / "web_service.json")
    monkeypatch.setattr(windows_service, "HOST_STATE_FILE", dist / "data" / "web_service.json")

    path, data = windows_service.read_service_settings()
    assert path == legacy
    assert data["command"][0] == sys.executable


def test_read_settings_clear_errors(tmp_path, monkeypatch):
    from web import windows_service

    monkeypatch.setattr(windows_service, "ROOT", tmp_path / "app")
    monkeypatch.setattr(windows_service, "STATE_FILE", tmp_path / "missing_profile.json")
    host = tmp_path / "missing_host.json"
    monkeypatch.setattr(windows_service, "HOST_STATE_FILE", host)

    with pytest.raises(windows_service.ServiceSettingsError) as missing:
        windows_service.read_service_settings()
    assert "Нет файла настроек службы" in str(missing.value)

    host.write_text("{broken", encoding="utf-8")
    with pytest.raises(windows_service.ServiceSettingsError) as broken:
        windows_service.read_service_settings()
    assert "не читается" in str(broken.value)

    host.write_text(json.dumps({"cwd": str(tmp_path)}), encoding="utf-8")
    with pytest.raises(windows_service.ServiceSettingsError) as command:
        windows_service.read_service_settings()
    assert "нет команды запуска" in str(command.value)


def test_prepare_repairs_missing_interpreter_and_certificate(tmp_path, monkeypatch):
    from web import windows_service

    root = tmp_path / "app"
    root.mkdir()
    (root / "main.py").write_text("# test\n", encoding="utf-8")
    profile = tmp_path / "profile" / "CMDB"
    data = {
        "command": [
            str(tmp_path / "old_python" / "python.exe"),
            str(root / "main.py"),
            "--serve-web", "--host", "0.0.0.0", "--port", "8000",
            "--ssl-certfile", "dist/data/certs/cert.pem",
            "--ssl-keyfile", "dist/data/certs/key.pem",
        ],
        "cwd": str(root),
    }
    pytest.importorskip("cryptography")

    command, notes = windows_service.prepare_service_command(
        data, root=root, profile_dir=profile,
        executable=sys.executable, frozen=False,
    )

    assert command[0] == sys.executable
    assert command[1] == str(root / "main.py")
    cert = profile / "data" / "certs" / "cert.pem"
    key = profile / "data" / "certs" / "key.pem"
    assert cert.is_file() and key.is_file()
    assert command[command.index("--ssl-certfile") + 1] == str(cert)
    assert command[command.index("--ssl-keyfile") + 1] == str(key)
    text = "\n".join(notes)
    assert "интерпретатор" in text
    assert "сертификат" in text


def test_prepare_falls_back_to_http_if_cert_create_fails(tmp_path, monkeypatch):
    from web import windows_service

    root = tmp_path / "app"
    root.mkdir()
    (root / "main.py").write_text("# test\n", encoding="utf-8")

    def fail(*args, **kwargs):
        raise RuntimeError("нет доступа к папке")

    monkeypatch.setattr("web.server.create_self_signed_cert", fail)
    data = {
        "command": [
            sys.executable, str(root / "main.py"),
            "--serve-web", "--host", "0.0.0.0", "--port", "8000",
            "--ssl-certfile", str(tmp_path / "gone" / "cert.pem"),
            "--ssl-keyfile", str(tmp_path / "gone" / "key.pem"),
        ],
        "cwd": str(root),
    }

    command, notes = windows_service.prepare_service_command(
        data, root=root, profile_dir=tmp_path / "profile",
        executable=sys.executable, frozen=False,
    )

    assert "--ssl-certfile" not in command
    assert "--ssl-keyfile" not in command
    assert "--serve-web" in command
    text = "\n".join(notes)
    assert "создать сертификат не удалось" in text
    assert "по HTTP" in text


def test_prepare_keeps_valid_settings_unchanged(tmp_path):
    from web import windows_service

    root = tmp_path / "app"
    root.mkdir()
    (root / "main.py").write_text("# test\n", encoding="utf-8")
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cert.write_text("cert", encoding="utf-8")
    key.write_text("key", encoding="utf-8")
    command_in = [
        sys.executable, str(root / "main.py"),
        "--serve-web", "--ssl-certfile", str(cert),
        "--ssl-keyfile", str(key),
    ]
    data = {"command": list(command_in), "cwd": str(root)}

    command, notes = windows_service.prepare_service_command(
        data, root=root, profile_dir=tmp_path / "profile",
        executable=sys.executable, frozen=False,
    )

    assert command == command_in
    assert notes == []


def test_prepare_frozen_replaces_missing_exe_with_current_executable(tmp_path):
    from web import windows_service

    exe = tmp_path / "new" / "CMDB.exe"
    exe.parent.mkdir()
    exe.write_text("exe", encoding="utf-8")
    data = {
        "command": [str(tmp_path / "old" / "CMDB.exe"), "--serve-web"],
        "cwd": str(tmp_path),
    }

    command, notes = windows_service.prepare_service_command(
        data, root=tmp_path, profile_dir=tmp_path / "profile",
        executable=str(exe), frozen=True,
    )

    assert command == [str(exe), "--serve-web"]
    assert any("интерпретатор" in note for note in notes)
