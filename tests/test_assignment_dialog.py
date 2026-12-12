"""Тесты окна выдачи техники: поле «Рабочее место» вторым."""
from __future__ import annotations

from PyQt5.QtWidgets import QFormLayout, QMessageBox

from ui.dialogs.assignment_dialog import AssignmentDialog


def _prepare(services) -> None:
    services.users.create({"login": "ivanov", "fio": "Иванов И. И."}, "tester")
    services.workplaces.create({"code": "РМ-0001", "location": "Каб. 101"}, "tester")
    services.workplaces.create({"code": "РМ-0002", "location": "Каб. 102"}, "tester")
    services.computers.create({"inventory_no": "PC-0001"}, "tester")


def _labels(dialog) -> list[str]:
    form = dialog.findChild(QFormLayout)
    return [
        form.itemAt(row, QFormLayout.LabelRole).widget().text()
        for row in range(form.rowCount())
    ]


def test_workplace_field_follows_user(qapp, services):
    """Поле «Рабочее место» стоит сразу после «Пользователь»."""
    _prepare(services)
    dialog = AssignmentDialog(services)
    labels = _labels(dialog)
    assert labels[:3] == ["Пользователь", "Рабочее место", "Тип техники"]
    assert dialog.workplace_combo.findData("РМ-0001") >= 0


def test_issue_places_device_on_workplace(qapp, services):
    """Выдача с рабочим местом ставит устройство на это РМ."""
    _prepare(services)
    dialog = AssignmentDialog(services)
    dialog.user_combo.setCurrentIndex(dialog.user_combo.findData("ivanov"))
    dialog.workplace_combo.setCurrentIndex(dialog.workplace_combo.findData("РМ-0001"))
    dialog._save()

    owner = services.links.owner_of("pc", "PC-0001")
    assert owner is not None and owner["workplace_code"] == "РМ-0001"
    assert services.assignments.list_active(user_login="ivanov")


def test_issue_without_workplace_keeps_device_free(qapp, services):
    """Без рабочего места выдача не ставит устройство на РМ."""
    _prepare(services)
    dialog = AssignmentDialog(services)
    dialog.user_combo.setCurrentIndex(dialog.user_combo.findData("ivanov"))
    dialog._save()
    assert services.links.owner_of("pc", "PC-0001") is None
    assert services.assignments.list_active(user_login="ivanov")


def test_busy_workplace_is_reported(qapp, services, monkeypatch):
    """Устройство на другом РМ не выдаётся с чужим рабочим местом."""
    warned: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args, **kwargs: warned.append(args[2])
    )
    _prepare(services)
    services.links.attach("РМ-0002", "pc", "PC-0001", "", "tester")
    dialog = AssignmentDialog(services)
    dialog.user_combo.setCurrentIndex(dialog.user_combo.findData("ivanov"))
    dialog.workplace_combo.setCurrentIndex(dialog.workplace_combo.findData("РМ-0001"))
    dialog._save()

    assert warned
    assert services.links.owner_of("pc", "PC-0001")["workplace_code"] == "РМ-0002"
    assert not services.assignments.list_active(user_login="ivanov")
