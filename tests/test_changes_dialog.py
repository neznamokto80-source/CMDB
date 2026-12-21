"""Тесты окна изменений перед сохранением записи."""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt5")

from PyQt5.QtWidgets import QDialog, QLineEdit, QMessageBox  # noqa: E402

from ui.dialogs.changes_dialog import (  # noqa: E402
    ChangesDialog,
    FieldChange,
    ReviewField,
    diff_fields,
    review_changes,
    snapshot,
)


def test_changes_dialog_shows_only_changed_fields(qapp):
    """Окно изменений показывает поля «Было → Стало» по строкам."""
    changes = [
        FieldChange("Модель", "Dell", "HP"),
        FieldChange("Кабинет", "101", "202"),
    ]
    dialog = ChangesDialog(changes)
    assert dialog.windowTitle() == "Изменения"
    assert dialog.table.rowCount() == 2
    assert dialog.table.item(0, 0).text() == "Модель"
    assert dialog.table.item(0, 1).text() == "Dell"
    assert dialog.table.item(0, 2).text() == "HP"
    assert dialog.table.item(1, 0).text() == "Кабинет"
    assert dialog.confirm_button.text() == "Подтвердить"
    assert dialog.edit_button.text() == "Изменить"


def test_diff_fields_returns_only_changed_fields(qapp):
    """Сравнение формы возвращает только изменённые поля."""
    model = QLineEdit("Dell")
    cabinet = QLineEdit("101")
    fields = [
        ReviewField("model", "Модель", widget=model),
        ReviewField("cabinet", "Кабинет", widget=cabinet),
    ]
    initial = snapshot(fields)
    model.setText("HP")
    changes = diff_fields(fields, initial)
    assert [change.label for change in changes] == ["Модель"]
    assert changes[0].before == "Dell"
    assert changes[0].after == "HP"


def test_no_changes_means_nothing_to_save(qapp, monkeypatch):
    """Если изменений нет, окно говорит, что сохранять нечего."""
    messages: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox, "information",
        lambda *args, **kwargs: messages.append(args),
    )
    assert review_changes(None, []) is False
    assert messages
    assert "Изменений нет" in messages[0][2]
    assert "Сохранять нечего" in messages[0][2]


def test_entity_dialog_confirm_saves(qapp, services, monkeypatch):
    """«Подтвердить» сохраняет изменения записи."""
    from ui.dialogs.computer_dialog import ComputerDialog

    services.computers.create({
        "inventory_no": "INV-1", "model": "Dell",
    }, "tester")
    dialog = ComputerDialog(services, "INV-1")
    shown: list[list[FieldChange]] = []

    def confirm(self):
        shown.append(list(self.changes))
        return QDialog.Accepted

    monkeypatch.setattr(ChangesDialog, "exec_", confirm)
    dialog.widgets["model"].setEditText("HP")
    dialog.review()

    assert len(shown) == 1
    assert [(item.label, item.before, item.after) for item in shown[0]] == [
        ("Модель", "Dell", "HP"),
    ]
    assert services.computers.get_current("INV-1")["model"] == "HP"


def test_entity_dialog_edit_returns_values(qapp, services, monkeypatch):
    """«Изменить» возвращает в форму, введённые значения остаются."""
    from ui.dialogs.computer_dialog import ComputerDialog

    services.computers.create({
        "inventory_no": "INV-2", "model": "Dell",
    }, "tester")
    dialog = ComputerDialog(services, "INV-2")
    monkeypatch.setattr(ChangesDialog, "exec_", lambda self: QDialog.Rejected)
    dialog.widgets["model"].setEditText("Lenovo")
    dialog.review()

    assert services.computers.get_current("INV-2")["model"] == "Dell"
    assert dialog.widgets["model"].currentText() == "Lenovo"


def test_entity_dialog_no_changes_does_not_save(qapp, services, monkeypatch):
    """Без изменений запись не сохраняется."""
    from ui.dialogs.computer_dialog import ComputerDialog

    services.computers.create({
        "inventory_no": "INV-3", "model": "Dell",
    }, "tester")
    dialog = ComputerDialog(services, "INV-3")
    messages: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox, "information",
        lambda *args, **kwargs: messages.append(args),
    )
    dialog.review()

    assert messages and "Изменений нет" in messages[0][2]
    assert services.computers.get_current("INV-3")["model"] == "Dell"
