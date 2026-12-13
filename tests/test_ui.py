"""UI-тесты на pytest-qt (пропускаются, если pytest-qt не установлен)."""
from __future__ import annotations

import pytest

pytest.importorskip("pytestqt")

from PyQt5.QtWidgets import QMessageBox  # noqa: E402

from ui.dialogs.workplace_dialog import WorkplaceDialog  # noqa: E402
from ui.tabs.search_tab import SearchTab  # noqa: E402

pytestmark = pytest.mark.usefixtures("qapp")


def test_workplace_dialog_rejects_empty_code(qtbot, services, monkeypatch):
    """Диалог не сохраняет РМ без кода и подсвечивает ошибку."""
    dialog = WorkplaceDialog(services, None)
    qtbot.addWidget(dialog)

    # Текстовые поля формы — выпадающие списки с вводом: чистим строку ввода.
    code = dialog.widgets["code"]
    if hasattr(code, "clearEditText"):
        code.clearEditText()
    else:
        code.setText("")
    warnings: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args)
    )

    dialog.accept()

    assert warnings, "ожидалось предупреждение валидации"
    assert services.workplaces.count_current() == 0


def test_search_tab_finds_workplace_by_code(qtbot, services):
    """Вкладка поиска находит РМ по коду в фоновом потоке."""
    services.workplaces.create(
        {"code": "РМ-0500", "location": "Каб. 500", "status": "active"},
        "tester",
    )

    tab = SearchTab(services)
    qtbot.addWidget(tab)
    tab.search.setText("РМ-0500")
    tab.run_search()

    qtbot.waitUntil(lambda: tab.model.rowCount() > 0, timeout=5000)
    found = tab.model.row_dict(0)
    assert found is not None
    assert found["key"] == "РМ-0500"
    assert found["entity"] == "workplaces"
