"""Тесты PR #6: версия 3.15.0, флаг --version, проверка версии EXE, docs."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# Offscreen-окружение для Qt без графического сеанса.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
try:
    import PyQt5

    _PLUGINS = (
        Path(PyQt5.__file__).resolve().parent
        / "Qt5" / "plugins" / "platforms"
    )
    os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", str(_PLUGINS))
except Exception:  # noqa: BLE001 - без PyQt5 проверки Qt не нужны
    pass

ROOT = Path(__file__).resolve().parent.parent


def test_app_version_is_3_15_0():
    from gui.version import APP_VERSION, APP_VERSION_LABEL

    assert APP_VERSION == "3.23.0"
    assert APP_VERSION_LABEL == "v3.23.0"


def test_version_flag_prints_and_exits_without_gui(monkeypatch, capsys):
    import main as main_module

    class _Forbidden:
        def __init__(self, *args, **kwargs):
            raise AssertionError("GUI не должен запускаться для --version")

    monkeypatch.setattr(main_module, "QApplication", _Forbidden)
    monkeypatch.setattr(
        main_module, "load_config",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("конфиг и база не должны читаться для --version")
        ),
    )

    code = main_module.main(["--version"])
    captured = capsys.readouterr()

    assert code == 0
    assert captured.out.strip() == "CMDB 3.23.0"


def test_version_flag_subprocess_with_timeout():
    env = dict(os.environ)
    result = subprocess.run(
        [sys.executable, "main.py", "--version"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        env=env,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "CMDB 3.23.0"


def test_build_exe_checks_version(tmp_path, monkeypatch):
    import build_exe

    exe = tmp_path / "CMDB.exe"
    exe.write_bytes(b"MZ")

    class _Done:
        def __init__(self, stdout, returncode=0):
            self.stdout = stdout
            self.stderr = ""
            self.returncode = returncode

    monkeypatch.setattr(
        build_exe.subprocess, "run", lambda *a, **k: _Done("CMDB 3.23.0\n")
"))
    )
    ok, note = build_exe.check_exe_version(exe)
    assert ok, note
    assert "3.23.0" in note

    monkeypatch.setattr(
        build_exe.subprocess, "run", lambda *a, **k: _Done("CMDB 3.23.0\n")
    )
    ok, note = build_exe.check_exe_version(exe)
    assert not ok
    assert "не совпадает" in note

    def _timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=60)

    monkeypatch.setattr(build_exe.subprocess, "run", _timeout)
    ok, note = build_exe.check_exe_version(exe)
    assert not ok
    assert "не ответил" in note

    source = (ROOT / "build_exe.py").read_text(encoding="utf-8")
    assert "check_exe_version" in source
    assert "--version" in source
    assert "verify_dist" in source


def test_upgrade_has_pre_update_check_section():
    text = (ROOT / "docs" / "UPGRADE.md").read_text(encoding="utf-8")
    assert "Проверка перед обновлением" in text
    for phrase in (
        "audit_log",
        "device_id",
        "v25",
        "было → стало",
        "Проверить",
        "Подтвердить",
        "Изменить",
        "подсказки значений",
        "--db",
    ):
        assert phrase in text, phrase


def test_changelog_has_3_15_0_section():
    text = (ROOT / "ChangeLog.md").read_text(encoding="utf-8")
    assert "## 3.15.0" in text
    section = text.split("## 3.15.0", 1)[1].split("## 3.14.0", 1)[0]
    for phrase in (
        "--version",
        "BatchScan",
        "QR",
        "SECURITY.md",
        "PostgreSQL",
        "Проверка перед обновлением",
        "3.15.0",
    ):
        assert phrase in section, phrase
