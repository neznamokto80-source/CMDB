"""UI-тесты карточки устройства: меню актов и отображение номеров."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("pytestqt")

from PyQt5.QtCore import QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QMessageBox

from ui.dialogs.card_dialog import CardDialog

pytestmark = pytest.mark.usefixtures("qapp")


def _make_device(services):
    services.computers.create(
        {"inventory_no": "INV-CARD-001", "name": "ПК", "status": "active"},
        services.user,
    )
    return services.computers.get_current("INV-CARD-001")


def test_document_menu_items(qtbot, services):
    _make_device(services)
    dialog = CardDialog(services, "computers", "INV-CARD-001")
    qtbot.addWidget(dialog)
    menu = dialog.document_button.menu()
    assert menu is not None
    texts = [a.text() for a in menu.actions()]
    assert "Карточка устройства" in texts
    assert "Акт выдачи" in texts
    assert "Акт возврата" in texts


def test_last_act_dash_when_missing(qtbot, services):
    _make_device(services)
    dialog = CardDialog(services, "computers", "INV-CARD-001")
    qtbot.addWidget(dialog)
    values = [
        dialog.details_view.item(r, 1).text()
        for r in range(dialog.details_view.rowCount())
    ]
    captions = [
        dialog.details_view.item(r, 0).text()
        for r in range(dialog.details_view.rowCount())
    ]
    idx = captions.index("Последний акт выдачи")
    assert values[idx] == "—"


def test_last_act_displayed(qtbot, services):
    current = _make_device(services)
    device_id = int(current["device_id"])
    no = services.acts.next_act_no("02.02.2026")
    services.acts.save_act(device_id, "issue", act_date="02.02.2026",
                          act_no=no)
    dialog = CardDialog(services, "computers", "INV-CARD-001")
    qtbot.addWidget(dialog)
    captions = [
        dialog.details_view.item(r, 0).text()
        for r in range(dialog.details_view.rowCount())
    ]
    values = [
        dialog.details_view.item(r, 1).text()
        for r in range(dialog.details_view.rowCount())
    ]
    idx = captions.index("Последний акт выдачи")
    assert values[idx] == f"{no} от 02.02.2026"


def test_create_act_updates_card(qtbot, services, tmp_path, monkeypatch):
    _make_device(services)
    dialog = CardDialog(services, "computers", "INV-CARD-001")
    qtbot.addWidget(dialog)
    dialog.services.config = SimpleNamespace(export_dir=tmp_path)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: None)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda *a, **k: warnings.append(a))

    action = [a for a in dialog.document_button.menu().actions()
              if a.text() == "Акт выдачи"][0]
    action.trigger()

    device_id = int(dialog.services.computers.get_current(
        "INV-CARD-001")["device_id"])
    assert dialog.services.acts.last_act(device_id, "issue") is not None
    captions = [
        dialog.details_view.item(r, 0).text()
        for r in range(dialog.details_view.rowCount())
    ]
    values = [
        dialog.details_view.item(r, 1).text()
        for r in range(dialog.details_view.rowCount())
    ]
    idx = captions.index("Последний акт выдачи")
    assert values[idx].startswith("АКТ-")


def test_act_error_does_not_crash(qtbot, services, tmp_path, monkeypatch):
    _make_device(services)
    dialog = CardDialog(services, "computers", "INV-CARD-001")
    qtbot.addWidget(dialog)
    # Папка-файл: запись акта должна упасть.
    bad = tmp_path / "bad"
    bad.write_text("x", encoding="utf-8")
    dialog.services.config = SimpleNamespace(export_dir=bad)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: None)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda *a, **k: warnings.append(a))

    action = [a for a in dialog.document_button.menu().actions()
              if a.text() == "Акт выдачи"][0]
    action.trigger()

    assert warnings, "ожидалось предупреждение об ошибке"
    # Карточка жива.
    assert dialog.details_view.rowCount() > 0
