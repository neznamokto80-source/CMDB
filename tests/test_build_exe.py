"""Тесты скрипта сборки: очистка и фильтрация hidden-import."""
from __future__ import annotations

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
