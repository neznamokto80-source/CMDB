"""Тесты настройки столбцов таблиц (3.24.0)."""
from __future__ import annotations

import copy
import json

import pytest

from utils.column_settings import (
    apply_column_settings,
    default_column_settings,
    load_column_settings,
    normalize_column_settings,
    reset_column_settings,
    save_column_settings,
)
from utils.config import DEFAULTS, AppConfig, load_config

COLUMNS = (("a", "Альфа"), ("b", "Бета"), ("c", "Гамма"))


class _FakeHeader:
    """Заголовок таблицы без Qt: помнит визуальный порядок секций."""

    def __init__(self, count: int):
        self.order = list(range(count))
        self.blocked = False

    def count(self) -> int:
        return len(self.order)

    def visualIndex(self, logical: int) -> int:
        return self.order.index(logical)

    def moveSection(self, source: int, target: int) -> None:
        item = self.order.pop(source)
        self.order.insert(target, item)

    def blockSignals(self, value: bool) -> None:  # noqa: N802 - имя из Qt
        self.blocked = value


class _FakeView:
    """Вид таблицы без Qt: помнит скрытые логические столбцы."""

    def __init__(self, count: int):
        self.header = _FakeHeader(count)
        self.hidden: dict[int, bool] = {}

    def horizontalHeader(self):  # noqa: N802 - имя из Qt
        return self.header

    def setColumnHidden(self, index: int, value: bool) -> None:  # noqa: N802
        self.hidden[index] = bool(value)


def _config(tmp_path) -> AppConfig:
    return AppConfig(path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS))


def test_column_settings_save_and_load_roundtrip(tmp_path):
    """Настройка вкладки сохраняется в config.json и читается при запуске."""
    config = _config(tmp_path)
    settings = {"order": ["c", "a", "b"], "hidden": ["b"]}
    saved = save_column_settings(config, "laptops", COLUMNS, settings)
    assert saved == {"order": ["c", "a", "b"], "hidden": ["b"]}

    raw = json.loads(config.path.read_text(encoding="utf-8"))
    assert raw["ui"]["columns"]["laptops"] == {
        "order": ["c", "a", "b"],
        "hidden": ["b"],
    }
    reloaded = load_config(config.path)
    assert load_column_settings(reloaded, "laptops", COLUMNS) == saved
    # Другая вкладка хранит свою настройку отдельно.
    assert load_column_settings(reloaded, "computers", COLUMNS) == (
        default_column_settings(COLUMNS)
    )


def test_column_settings_normalize_unknown_and_duplicates():
    """Неизвестные и повторные колонки отбрасываются, остальные сохраняются."""
    normalized = normalize_column_settings(
        COLUMNS,
        {"order": ["c", "x", "c", "a"], "hidden": ["x", "b", "b"]},
    )
    assert normalized == {"order": ["c", "a", "b"], "hidden": ["b"]}
    assert normalize_column_settings(COLUMNS, None) == (
        default_column_settings(COLUMNS)
    )


def test_column_settings_reset_to_defaults(tmp_path):
    """Сброс возвращает исходный порядок, все столбцы видны."""
    config = _config(tmp_path)
    save_column_settings(
        config, "laptops", COLUMNS, {"order": ["c", "b", "a"], "hidden": ["a"]}
    )
    save_column_settings(
        config, "computers", COLUMNS, {"order": ["b", "a", "c"], "hidden": ["c"]}
    )
    reset = reset_column_settings(config, "laptops", COLUMNS)
    assert reset == default_column_settings(COLUMNS)
    assert load_column_settings(config, "laptops", COLUMNS) == reset
    # Сброс одной вкладки не меняет настройку другой.
    assert load_column_settings(config, "computers", COLUMNS) == {
        "order": ["b", "a", "c"],
        "hidden": ["c"],
    }
    raw = json.loads(config.path.read_text(encoding="utf-8"))
    assert "laptops" not in raw["ui"]["columns"]


def test_apply_column_settings_hides_and_orders_columns():
    """Скрытие и порядок применяются к таблице по ключам колонок."""
    view = _FakeView(3)
    apply_column_settings(view, COLUMNS, {"order": ["c", "a", "b"], "hidden": ["b"]})
    assert view.hidden == {0: False, 1: True, 2: False}
    # Ключи a,b,c соответствуют логическим 0,1,2; порядок стал c,a,b.
    assert view.header.order == [2, 0, 1]
    assert view.header.blocked is False


def test_laptops_owner_column_visible_by_default():
    """В ноутбуках есть столбец «Ответственный» и он виден по умолчанию."""
    pytest.importorskip("PyQt5.QtCore")
    from ui.models.laptops_model import LaptopsModel

    defs = [(column.attr, column.header) for column in LaptopsModel.COLUMNS]
    assert ("owner", "Ответственный") in defs
    settings = default_column_settings(defs)
    assert "owner" in settings["order"]
    assert "owner" not in settings["hidden"]


# --------------------------------------------------------------------------- #
#  Qt-тесты вкладок: сохранение, скрытие, поиск, сортировка и выгрузка
# --------------------------------------------------------------------------- #
def test_laptops_tab_columns_saved_between_runs(qapp, services, tmp_path):
    """Скрытый столбец и порядок сохраняются и применяются после повтора."""
    from PyQt5.QtCore import Qt
    from ui.tabs.laptops_tab import LaptopsTab

    config = _config(tmp_path)
    tab = LaptopsTab(services, config)
    try:
        assert tab.columns_button.text() == "Столбцы"
        assert tab.view.horizontalHeader().contextMenuPolicy() == Qt.CustomContextMenu
        assert not tab.view.isColumnHidden(0)
        tab.set_column_settings({
            "order": ["owner", "inventory_no", "model"],
            "hidden": ["mac"],
        })
        owner_index = next(
            index for index, (key, _label) in enumerate(tab._columns)
            if key == "owner"
        )
        mac_index = next(
            index for index, (key, _label) in enumerate(tab._columns)
            if key == "mac"
        )
        assert tab.view.horizontalHeader().visualIndex(owner_index) == 0
        assert tab.view.isColumnHidden(mac_index)
    finally:
        tab.deleteLater()
        qapp.processEvents()

    second = LaptopsTab(services, config)
    try:
        mac_index = next(
            index for index, (key, _label) in enumerate(second._columns)
            if key == "mac"
        )
        owner_index = next(
            index for index, (key, _label) in enumerate(second._columns)
            if key == "owner"
        )
        assert second.view.isColumnHidden(mac_index)
        assert second.view.horizontalHeader().visualIndex(owner_index) == 0
        second.reset_column_settings()
        assert not second.view.isColumnHidden(mac_index)
        assert second.view.horizontalHeader().visualIndex(owner_index) == owner_index
    finally:
        second.deleteLater()
        qapp.processEvents()


def test_column_settings_dialog_check_arrows_and_reset(qapp):
    """В окне есть галочки, стрелки вверх/вниз и кнопка «Сбросить»."""
    from PyQt5.QtCore import Qt
    from ui.dialogs.column_settings_dialog import ColumnSettingsDialog

    dialog = ColumnSettingsDialog(
        COLUMNS, {"order": ["a", "b", "c"], "hidden": ["b"]}
    )
    try:
        assert dialog.reset_button.text() == "Сбросить"
        assert dialog.up_button.text() == "Вверх"
        assert dialog.down_button.text() == "Вниз"
        assert dialog.list.count() == 3
        beta = dialog.list.item(1)
        assert beta.text() == "Бета"
        assert beta.checkState() == Qt.Unchecked
        dialog.list.setCurrentRow(1)
        dialog._move(-1)
        assert [dialog.list.item(i).text() for i in range(3)] == [
            "Бета", "Альфа", "Гамма"
        ]
        assert dialog.current_settings() == {
            "order": ["b", "a", "c"], "hidden": ["b"]
        }
        dialog.list.item(0).setCheckState(Qt.Checked)
        assert dialog.current_settings()["hidden"] == []
        dialog.reset_to_defaults()
        assert dialog.current_settings() == default_column_settings(COLUMNS)
        dialog.accept()
        assert dialog.result_settings() == default_column_settings(COLUMNS)
    finally:
        dialog.deleteLater()
        qapp.processEvents()


def test_hidden_columns_do_not_break_search_sort_and_export(
    qapp, services, tmp_path
):
    """Скрытые столбцы не мешают поиску, сортировке и выгрузке."""
    from PyQt5.QtCore import Qt
    from ui.tabs.laptops_tab import LaptopsTab

    services.laptops.create({
        "inventory_no": "LT-1", "model": "Модель A",
        "owner": "Иванов Иван", "status": "active",
    }, "tester")
    services.laptops.create({
        "inventory_no": "LT-2", "model": "Модель Б",
        "owner": "Петров Пётр", "status": "active",
    }, "tester")
    config = _config(tmp_path)
    tab = LaptopsTab(services, config)
    try:
        tab.set_column_settings({
            "order": ["inventory_no", "owner", "model"],
            "hidden": ["owner", "model"],
        })
        owner_index = next(
            index for index, (key, _label) in enumerate(tab._columns)
            if key == "owner"
        )
        model_index = next(
            index for index, (key, _label) in enumerate(tab._columns)
            if key == "model"
        )
        inventory_index = next(
            index for index, (key, _label) in enumerate(tab._columns)
            if key == "inventory_no"
        )
        assert tab.view.isColumnHidden(owner_index)
        assert tab.view.isColumnHidden(model_index)

        # Поиск идёт по данным, а не по видимым столбцам.
        tab.search.setText("Петров")
        tab.refresh()
        assert tab.model.rowCount() == 1
        assert tab.proxy.index(0, inventory_index).data() == "LT-2"
        assert tab.view.isColumnHidden(owner_index)
        tab.search.setText("")
        tab.refresh()
        assert tab.model.rowCount() == 2

        # Сортировка работает при скрытых столбцах.
        tab.proxy.sort(inventory_index, Qt.DescendingOrder)
        assert tab.proxy.index(0, inventory_index).data() == "LT-2"
        tab.proxy.sort(inventory_index, Qt.AscendingOrder)
        assert tab.proxy.index(0, inventory_index).data() == "LT-1"

        # Выгрузка содержит все поля, включая скрытые.
        columns = dict(tab._export_columns())
        assert "owner" in columns and "model" in columns
        rows = tab._export_rows()
        by_number = {row["inventory_no"]: row for row in rows}
        assert by_number["LT-1"]["owner"] == "Иванов Иван"
        assert by_number["LT-2"]["model"] == "Модель Б"
    finally:
        tab.deleteLater()
        qapp.processEvents()


def test_cartridges_tab_column_settings(qapp, services, tmp_path):
    """Вкладка картриджей хранит свою настройку столбцов."""
    from ui.tabs.cartridges_tab import CartridgesTab

    services.maintenance.add_cartridge(
        "HP 58A", "", "комментарий", user="tester", printers=[]
    )
    config = _config(tmp_path)
    tab = CartridgesTab(services, config)
    try:
        assert tab.columns_button.text() == "Столбцы"
        comment_column = next(
            index for index, (key, _label) in enumerate(tab._columns)
            if key == "comment"
        )
        tab.set_column_settings({
            "order": ["comment", "model", "printers", "usage"],
            "hidden": ["comment"],
        })
        assert tab.table.isColumnHidden(comment_column)
        assert tab.table.horizontalHeader().visualIndex(0) == 1
        tab.reset_column_settings()
        assert not tab.table.isColumnHidden(comment_column)
        assert tab.table.horizontalHeader().visualIndex(0) == 0
    finally:
        tab.deleteLater()
        qapp.processEvents()
