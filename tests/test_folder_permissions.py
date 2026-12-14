"""Проверка прав папок при старте.

Папка базы должна быть доступна для записи: иначе работа невозможна и
приложение останавливается. Папка приложения должна быть только для чтения;
по умолчанию это предупреждение, жёсткий отказ — по настройке.
"""
from __future__ import annotations

from utils import folders


def test_writable_folders_pass(tmp_path):
    app = tmp_path / "app"
    data = tmp_path / "data"
    app.mkdir()
    data.mkdir()
    result = folders.check_folders(app, data / "cmdb.db")
    assert result["ok"] is True
    assert result["problems"] == []
    assert result["warnings"], "записываемая папка приложения — предупреждение"


def test_readonly_app_folder_has_no_warning(tmp_path, monkeypatch):
    app = tmp_path / "app"
    data = tmp_path / "data"
    app.mkdir()
    data.mkdir()
    monkeypatch.setattr(
        folders, "is_writable",
        lambda path: str(path) != str(app),
    )
    result = folders.check_folders(app, data / "cmdb.db")
    assert result["ok"] is True
    assert result["warnings"] == []


def test_database_folder_must_be_writable(tmp_path, monkeypatch):
    app = tmp_path / "app"
    data = tmp_path / "data"
    app.mkdir()
    data.mkdir()
    monkeypatch.setattr(
        folders, "is_writable",
        lambda path: str(path) != str(data),
    )
    result = folders.check_folders(app, data / "cmdb.db")
    assert result["ok"] is False
    assert any("папку базы" in item for item in result["problems"])


def test_readonly_app_folder_can_be_required(tmp_path):
    app = tmp_path / "app"
    data = tmp_path / "data"
    app.mkdir()
    data.mkdir()
    result = folders.check_folders(app, data / "cmdb.db",
                                   require_readonly_app=True)
    assert result["ok"] is False
    assert any("только чтение" in item for item in result["problems"])
