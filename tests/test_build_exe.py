"""Тесты скрипта сборки: очистка, фильтрация hidden-import и ASCII-обход.

Полная сборка PyInstaller не запускается: проверяются только служебные
функции подготовки временной папки и отсутствие ручных путей пользователя.
"""
from __future__ import annotations

from pathlib import Path

import build_exe


def test_clean_removes_build_dirs(tmp_path, monkeypatch):
    """--clean удаляет dist/ и build/."""
    dist = tmp_path / "dist"
    build = tmp_path / "build"
    dist.mkdir()
    build.mkdir()
    (dist / "app.exe").write_text("x")
    (tmp_path / "CMDB.spec").write_text("x")

    monkeypatch.setattr(build_exe, "DIST_DIR", dist)
    monkeypatch.setattr(build_exe, "BUILD_DIR", build)
    monkeypatch.setattr(build_exe, "PROJECT_ROOT", tmp_path)

    build_exe.clean()

    assert not dist.exists()
    assert not build.exists()
    assert not (tmp_path / "CMDB.spec").exists()


def test_filter_hidden_imports_skips_missing():
    """Неустановленный модуль не попадает в --hidden-import."""
    kept = build_exe.filter_hidden_imports(
        ["sqlite3", "модуль_которого_точно_нет"]
    )
    assert kept == ["sqlite3"]


def test_is_ascii_path():
    """Определение не-ASCII символов в пути."""
    assert build_exe.is_ascii_path("C:/build/CMDB") is True
    assert build_exe.is_ascii_path(Path("C:/cmdb_build_ascii/project")) is True
    assert build_exe.is_ascii_path("C:/Users/Путь/CMDB") is False
    assert build_exe.is_ascii_path(Path("C:/Рабочий стол/CMDB")) is False


def test_needs_ascii_staging(tmp_path):
    """Копирование нужно только при кириллице в пути проекта или .venv."""
    ascii_root = tmp_path / "ascii"
    ascii_venv = ascii_root / ".venv"
    cyr_root = tmp_path / "кириллица"
    assert build_exe.needs_ascii_staging(
        ascii_root, ascii_venv / "Scripts" / "python.exe", ascii_venv
    ) is False
    assert build_exe.needs_ascii_staging(
        cyr_root, ascii_venv / "Scripts" / "python.exe", ascii_venv
    ) is True
    assert build_exe.needs_ascii_staging(
        ascii_root, ascii_venv / "Scripts" / "python.exe",
        tmp_path / "окружение",
    ) is True


def test_prepare_ascii_build_copies_sources_and_venv(tmp_path):
    """Временная папка на ASCII-пути: исходники, .venv и плагины Qt."""
    project = tmp_path / "проект"
    (project / "docs" / "design").mkdir(parents=True)
    (project / "main.py").write_text("# код", encoding="utf-8")
    (project / "docs" / "DATABASES.md").write_text("doc", encoding="utf-8")
    (project / "docs" / "design" / "skip.md").write_text("x", encoding="utf-8")
    (project / "dist").mkdir()
    (project / "dist" / "old.exe").write_text("old", encoding="utf-8")
    venv = tmp_path / "окружение"
    plugin = (venv / "Lib" / "site-packages" / "PyQt5" / "Qt5"
              / "plugins" / "platforms")
    plugin.mkdir(parents=True)
    (plugin / "qwindows.dll").write_bytes(b"MZ")
    (venv / "Scripts").mkdir()
    (venv / "Scripts" / "python.exe").write_bytes(b"MZ")

    root, python_exe = build_exe.prepare_ascii_build(project, venv_path=venv)
    try:
        staged = root / "project"
        assert build_exe.is_ascii_path(root) is True
        assert (staged / "main.py").is_file()
        assert (staged / "docs" / "DATABASES.md").is_file()
        assert not (staged / "docs" / "design").exists()
        assert not (staged / "dist").exists()
        staged_plugin = (staged / ".venv" / "Lib" / "site-packages"
                         / "PyQt5" / "Qt5" / "plugins" / "platforms"
                         / "qwindows.dll")
        assert staged_plugin.is_file()
        assert python_exe == staged / ".venv" / "Scripts" / "python.exe"
        assert build_exe.is_ascii_path(python_exe) is True
        env = build_exe.staging_env(staged)
        assert env[build_exe.STAGING_ENV] == "1"
        assert env["QT_PLUGIN_PATH"] == str(
            staged / ".venv" / "Lib" / "site-packages"
            / "PyQt5" / "Qt5" / "plugins"
        )
        assert env["QT_QPA_PLATFORM_PLUGIN_PATH"].endswith("platforms")
    finally:
        build_exe.cleanup_staging(root)
    assert not root.exists()


def test_ascii_path_does_not_copy(tmp_path, monkeypatch):
    """На ASCII-пути prepare_ascii_build не вызывается."""
    monkeypatch.setattr(build_exe, "needs_ascii_staging", lambda *a, **k: False)
    monkeypatch.setattr(
        build_exe, "prepare_ascii_build",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("копирование")),
    )
    monkeypatch.setattr(build_exe, "check_python_version", lambda: False)
    assert build_exe.main([]) == 2


def test_staging_removed_after_build(tmp_path, monkeypatch):
    """После сборки временная папка удаляется, exe переносится в dist."""
    project = tmp_path / "проект"
    staged_project = tmp_path / "staging" / "project"
    staged_project.mkdir(parents=True)
    root = tmp_path / "staging"
    dist = tmp_path / "dist"

    monkeypatch.setattr(
        build_exe, "prepare_ascii_build",
        lambda _root: (root, Path("python")),
    )
    monkeypatch.setattr(build_exe, "DIST_DIR", dist)

    def fake_run(command, cwd=None, env=None, **kwargs):
        assert cwd == str(staged_project)
        assert env[build_exe.STAGING_ENV] == "1"
        (staged_project / "dist").mkdir()
        (staged_project / "dist" / "CMDB.exe").write_bytes(b"MZ")
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(build_exe.subprocess, "run", fake_run)

    code = build_exe.run_staged_build(["--gui"], project)
    assert code == 0
    assert not root.exists()
    assert (dist / "CMDB.exe").is_file()


def test_segno_included_in_build():
    """Библиотека QR-кода segno попадает в EXE: hidden-import и подмодули."""
    assert "segno" in build_exe.HIDDEN_IMPORTS
    assert "segno" in build_exe.COLLECT_SUBMODULES


def test_no_hardcoded_user_paths_in_build_exe():
    """В build_exe.py нет захардкоженных путей пользователя."""
    source = Path(build_exe.__file__).read_text(encoding="utf-8")
    for forbidden in ("Colns", "OneDrive", "C:\\\\Users\\\\"):
        assert forbidden not in source, f"найден путь: {forbidden}"
