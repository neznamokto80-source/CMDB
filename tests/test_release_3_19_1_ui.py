"""Qt-тесты CMDB 3.19.1: поиск, окна форм, картриджи, рабочие места."""
from __future__ import annotations

import pytest

pytest.importorskip("pytestqt")

from PyQt5.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QLineEdit,
    QMessageBox,
)

from ui.dialogs.entity_dialog import EntityDialog  # noqa: E402
from ui.dialogs.printer_cartridges_dialog import (  # noqa: E402
    PrinterCartridgesDialog,
)
from ui.dialogs.workplace_dialog import WorkplaceDialog  # noqa: E402
from ui.tabs.cartridges_tab import CartridgeDialog, CartridgesTab  # noqa: E402
from ui.tabs.computers_tab import ComputersTab  # noqa: E402
from ui.tabs.search_tab import SearchTab  # noqa: E402
from ui.tabs.workplaces_tab import WorkplacesTab  # noqa: E402
from ui.widgets.topbar import GlobalSearch  # noqa: E402
from utils.validators import EQUIPMENT_LABELS  # noqa: E402

pytestmark = pytest.mark.usefixtures("qapp")


def _entity_dialog(services, entity: str) -> EntityDialog:
    dialog = EntityDialog.__new__(EntityDialog)
    dialog.ENTITY = entity
    EntityDialog.__init__(dialog, services, None, None)
    return dialog


# --- Пункт 1: глобальный поиск --------------------------------------------

def test_global_search_accepts_typing_and_click_without_freeze(
    qtbot, services,
):
    services.computers.create(
        {"inventory_no": "PC-777", "model": "Dell", "status": "active"},
        "tester",
    )
    search = GlobalSearch(services)
    qtbot.addWidget(search)
    search.resize(520, 40)
    search.show()
    search.edit.setFocus()
    QTest.qWait(20)

    # Окно подсказок не забирает ввод: это не Qt.Popup.
    assert search.popup.windowType() != Qt.Popup
    assert search.popup.testAttribute(Qt.WA_ShowWithoutActivating)
    assert search.popup.focusPolicy() == Qt.NoFocus

    search.edit.setText("")
    QTest.keyClicks(search.edit, "PC-777")
    assert search.edit.text() == "PC-777"
    assert search.edit.hasFocus()

    # Таймер запускает поиск; ждём подсказки.
    search.run_search()
    qtbot.waitUntil(
        lambda: search.popup.isVisible() and search.popup.count() > 0,
        timeout=15000,
    )
    assert search._popup_items[0] == ("computers", "PC-777")
    # Подсказки не забирают фокус: ввод продолжается до последней буквы.
    assert not search.popup.hasFocus()

    QTest.keyClicks(search.edit, "0")
    assert search.edit.text() == "PC-7770"
    QTest.keyClick(search.edit, Qt.Key_Backspace)
    qtbot.waitUntil(
        lambda: search.popup.isVisible() and search.popup.count() > 0,
        timeout=15000,
    )

    opened: list[tuple[str, str]] = []
    search.openRequested.connect(
        lambda entity, key: opened.append((str(entity), str(key)))
    )
    item = search.popup.item(0)
    rect = search.popup.visualItemRect(item)
    QTest.mouseClick(
        search.popup.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center()
    )
    qtbot.waitUntil(lambda: opened == [("computers", "PC-777")], timeout=8000)
    assert not search.popup.isVisible()


def test_search_tab_has_one_visible_search_field(qtbot, services):
    plain = SearchTab(services)
    qtbot.addWidget(plain)
    plain.show()
    QApplication.processEvents()
    edits = [
        widget for widget in plain.findChildren(QLineEdit)
        if widget.isVisible()
    ]
    assert len(edits) == 1
    assert plain.search is edits[0]
    assert plain.scan_edit is plain.search

    embedded = SearchTab(services, embedded=True)
    qtbot.addWidget(embedded)
    embedded.show()
    QApplication.processEvents()
    assert embedded.search.isHidden()
    assert embedded.scan_edit is embedded.search


# --- Пункт 2: окно формы устройства целиком на экране ----------------------

@pytest.mark.parametrize(
    "entity", ["computers", "laptops", "printers", "monitors", "phones"]
)
def test_entity_dialog_fits_content_without_scroll(qtbot, services, entity):
    dialog = _entity_dialog(services, entity)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.height() <= 760
    assert dialog.width() <= 1900
    assert dialog.scroll.verticalScrollBar().maximum() == 0
    assert dialog.scroll.horizontalScrollBar().maximum() == 0
    # Кнопки вне прокрутки и видны.
    assert dialog.buttons.isVisible()
    assert not dialog.scroll.isAncestorOf(dialog.buttons)
    # Поля не наезжают на подписи: подпись и поле в одной строке сетки.
    assert dialog.form_columns >= 2
    for layout in dialog.form_layouts:
        assert layout.rowWrapPolicy() == 0  # QFormLayout.DontWrapRows


# --- Пункт 3: картриджи и новая строка в таблице ---------------------------

def test_cartridge_dialog_shows_new_row_and_window_is_big(qtbot, services):
    for index in range(4):
        services.printers.create(
            {"inventory_no": f"PRN-2{index}", "model": "HP LaserJet",
             "status": "active"},
            "tester",
        )
    dialog = CartridgeDialog(services, None)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.width() >= 560
    assert dialog.height() >= 480
    assert dialog.printers_table.minimumHeight() >= 200

    for index in range(1, dialog.printer_combo.count()):
        dialog.printer_combo.setCurrentIndex(index)
        dialog._attach_printer()
    QApplication.processEvents()

    last = dialog.printers_table.rowCount() - 1
    assert last >= 3
    selected = [index.row() for index in
                dialog.printers_table.selectionModel().selectedRows()]
    assert selected == [last]
    assert dialog.printers_table.rowViewportPosition(last) >= 0
    assert dialog.printers_table.viewport().height() >= 200


def test_cartridges_tab_selects_added_and_visible(qtbot, services):
    tab = CartridgesTab(services)
    qtbot.addWidget(tab)
    tab.resize(1000, 500)
    tab.show()
    for index in range(12):
        services.maintenance.add_cartridge(
            f"Модель {index:02d}", "", "комментарий", user="tester",
            printers=[],
        )
    tab.refresh()
    added = services.maintenance.add_cartridge(
        "Новая модель", "", "длинный комментарий", user="tester", printers=[]
    )
    tab.refresh()
    QApplication.processEvents()
    assert tab.select_cartridge(model="Новая модель")
    selected = [index.row() for index in
                tab.table.selectionModel().selectedRows()]
    assert len(selected) == 1
    row = selected[0]
    assert tab.table.item(row, 0).text() == "Новая модель"
    assert 0 <= tab.table.rowViewportPosition(row) < tab.table.viewport().height()
    assert tab.table.columnWidth(0) >= 150
    assert tab.table.columnWidth(1) >= 200
    assert added


def test_printer_cartridges_dialog_selects_new_model(qtbot, services):
    services.printers.create(
        {"inventory_no": "PRN-30", "model": "HP LaserJet", "status": "active"},
        "tester",
    )
    dialog = PrinterCartridgesDialog(services, "PRN-30")
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.width() >= 520
    assert dialog.table.minimumHeight() >= 200
    dialog.model_combo.setEditText("Новая модель X")
    dialog._add()
    QApplication.processEvents()
    assert dialog.models() == ["Новая модель X"]
    selected = [index.row() for index in
                dialog.table.selectionModel().selectedRows()]
    assert selected == [0]


def test_entity_tab_selects_created_record(qtbot, services):
    services.computers.create({"inventory_no": "PC-1"}, "tester")
    services.computers.create({"inventory_no": "PC-2"}, "tester")
    tab = ComputersTab(services)
    qtbot.addWidget(tab)
    tab.resize(1000, 500)
    tab.show()
    QApplication.processEvents()
    assert tab.select_record("PC-2")
    selected = tab.selected_keys()
    assert selected == ["PC-2"]


# --- Пункт 4: колонка «Техника» в GUI --------------------------------------

def test_workplaces_view_shows_all_equipment_types(qtbot, services):
    db = services.database
    services.users.create(
        {"login": "ivanov", "fio": "Иванов Иван", "status": "active"},
        "tester",
    )
    services.workplaces.create(
        {"code": "РМ-1", "location": "Каб. 1", "user_login": "ivanov",
         "status": "active"},
        "tester",
    )
    mapping = (
        ("computers", "pc", "PC-1"),
        ("laptops", "laptop", "LT-1"),
        ("monitors", "monitor", "MON-1"),
        ("phones", "phone", "PH-1"),
        ("printers", "printer", "PRN-1"),
    )
    for entity, _kind, number in mapping:
        services.entity_service(entity).create(
            {"inventory_no": number, "status": "active"}, "tester"
        )
    workplace = db.query(
        "SELECT row_id FROM workplaces WHERE code = 'РМ-1'"
        " AND valid_to IS NULL AND IFNULL(is_draft, 0) = 0"
    )[0]
    for _entity, _kind, number in mapping:
        device = db.query(
            "SELECT device_id FROM devices WHERE inventory_no = ?"
            " AND valid_to IS NULL AND IFNULL(is_draft, 0) = 0",
            (number,),
        )[0]
        db.execute(
            "INSERT INTO workplace_equipment_data"
            " (workplace_id, device_id, valid_from, valid_to, created_by)"
            " VALUES (?, ?, ?, ?, ?)",
            (int(workplace["row_id"]), int(device["device_id"]),
             "2026-01-01", None, "tester"),
        )

    tab = WorkplacesTab(services)
    qtbot.addWidget(tab)
    tab.resize(1300, 500)
    tab.show()
    QApplication.processEvents()
    column = tab.model.COLUMNS.index(
        next(col for col in tab.model.COLUMNS if col.attr == "devices")
    )
    text = str(tab.model.index(0, column).data(Qt.DisplayRole) or "")
    for kind in ("pc", "laptop", "monitor", "phone", "printer"):
        assert EQUIPMENT_LABELS[kind] in text, (kind, text)
    for number in ("PC-1", "LT-1", "MON-1", "PH-1", "PRN-1"):
        assert number in text, text


# --- Пункт 5: ответственный в GUI ------------------------------------------

def test_workplace_dialog_responsible_new_name_and_clear(
    qtbot, services, monkeypatch,
):
    services.users.create(
        {"login": "ivanov", "fio": "Иванов Иван", "status": "active"},
        "tester",
    )
    services.workplaces.create(
        {"code": "РМ-1", "location": "Каб. 1", "user_login": "ivanov",
         "status": "active"},
        "tester",
    )
    warnings: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args)
    )
    dialog = WorkplaceDialog(services, "РМ-1")
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    combo = dialog.widgets["user_login"]
    assert isinstance(combo, QComboBox)
    assert combo.isEditable()
    assert combo.lineEdit().isClearButtonEnabled()
    items = [combo.itemText(index) for index in range(combo.count())]
    assert "Иванов Иван" in items
    assert combo.currentText() == "Иванов Иван"

    # Подсказка срабатывает при ручном вводе знакомого имени.
    combo.setEditText("")
    dialog._update_soft_hint("user_login", "иванов иван")
    QApplication.processEvents()
    assert not dialog.hints["user_login"].isHidden()
    assert "Иванов Иван" in dialog.hints["user_login"].text()

    # После выбора значение можно очистить до пустого.
    combo.setEditText("")
    assert combo.currentText() == ""
    assert dialog._save(False) is True
    assert services.workplaces.get_current("РМ-1")["user_login"] is None
    dialog.close()

    # Новое имя сохраняется в справочнике и видно в поле и в списке РМ.
    dialog = WorkplaceDialog(services, "РМ-1")
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    combo = dialog.widgets["user_login"]
    combo.setEditText("Петров Пётр")
    assert dialog._save(False) is True
    workplace = services.workplaces.get_current("РМ-1")
    login = workplace["user_login"]
    assert login and login != "Петров Пётр"
    assert services.users.get_current(login)["fio"] == "Петров Пётр"
    assert services.workplaces.list_current()[0]["user_fio"] == "Петров Пётр"
    assert not warnings
    dialog.close()

    # При повторном открытии поле показывает ФИО, а список — всех сотрудников.
    dialog = WorkplaceDialog(services, "РМ-1")
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    combo = dialog.widgets["user_login"]
    assert combo.currentText() == "Петров Пётр"
    items = [combo.itemText(index) for index in range(combo.count())]
    assert "Иванов Иван" in items
    assert "Петров Пётр" in items
    # Выбор существующего ФИО не создаёт дубль сотрудника.
    combo.setEditText("Иванов Иван")
    assert dialog._save(False) is True
    assert services.workplaces.get_current("РМ-1")["user_login"] == "ivanov"
    assert services.users.count_current() == 2
    dialog.close()
