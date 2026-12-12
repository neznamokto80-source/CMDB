"""Тесты окна «Префиксы номеров»."""
from __future__ import annotations

from PyQt5.QtWidgets import QMessageBox

from ui.dialogs.prefix_dialog import PrefixDialog
from utils.config import DEFAULTS, AppConfig, load_config


def _config(tmp_path) -> AppConfig:
    """Настройки во временном файле."""
    data = {
        name: dict(value) if isinstance(value, dict) else value
        for name, value in DEFAULTS.items()
    }
    return AppConfig(path=tmp_path / "config.json", data=data)


def test_dialog_shows_current_prefixes(qapp, tmp_path):
    """Окно показывает действующие префиксы."""
    dialog = PrefixDialog(_config(tmp_path))
    values = dialog.values()
    assert values["computers"] == "PC-"
    assert values["users"] == "user-"


def test_dialog_saves_prefixes(qapp, tmp_path):
    """Сохранение в окне пишет префиксы в config.json."""
    config = _config(tmp_path)
    dialog = PrefixDialog(config)
    dialog._edits["computers"].setText("WS-")
    dialog._edits["phones"].setText("TEL-")
    dialog.accept()

    saved = load_config(tmp_path / "config.json")
    assert saved.value("numbering", "computers") == "WS-"
    assert saved.value("numbering", "phones") == "TEL-"


def test_dialog_rejects_bad_prefix(qapp, tmp_path, monkeypatch):
    """Неверный префикс не сохраняется, окно остаётся открытым."""
    warned: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args, **kwargs: warned.append(args[2])
    )
    config = _config(tmp_path)
    dialog = PrefixDialog(config)
    dialog._edits["computers"].setText("PC 1")
    dialog.accept()

    assert warned
    assert config.value("numbering", "computers", "PC-") != "PC 1"
    assert dialog.isVisible() is False  # окно не закрылось само
