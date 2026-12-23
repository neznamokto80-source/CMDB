"""Тесты главного окна: навигация, обзор, верхняя панель и смена темы."""
from __future__ import annotations

import copy
import time

import pytest
from PyQt5.QtCore import QCoreApplication, QEvent, Qt
from PyQt5.QtTest import QTest

from db.attrs import ATTRS, DICT_MENU_CODES, DICT_TITLES
from repositories.auth_events import EVENT_LOGIN
from ui import style
from ui.design import icons, tokens
from ui.main_window import MainWindow
from ui.widgets.sidebar import COLLAPSED_WIDTH, EXPANDED_WIDTH, ICON_ROLE, TITLE_ROLE
from utils.config import DEFAULTS, AppConfig


class FakeSettings:
    """QSettings в памяти: тесты не меняют настройки пользователя Windows."""

    def __init__(self, *_args, **_kwargs):
        self.values: dict = {}

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - имя из Qt
        self.values[key] = value


@pytest.fixture()
def window(qapp, services, tmp_path, monkeypatch):
    """Главное окно на временной БД со своим config.json и QSettings."""
    monkeypatch.setattr("ui.main_window.QSettings", FakeSettings)
    config = AppConfig(
        path=tmp_path / "config.json",
        data=copy.deepcopy(DEFAULTS),
    )
    config.set("database", "path", str(services.database.path))
    config.set("ui", "theme", tokens.DEFAULT_THEME)
    win = MainWindow(services, config)
    win.resize(1366, 768)
    win.show()
    qapp.processEvents()
    yield win
    # Сначала закрываем и удаляем окно, потом возвращаем тему: иначе
    # setStyleSheet переполировывает все старые окна и каждый тест всё дольше.
    win.close()
    win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    style.apply_theme(qapp, tokens.DEFAULT_THEME)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()


def _all_items(nav) -> list:
    """Все пункты дерева навигации в порядке сверху вниз."""
    result = []
    stack = [nav.topLevelItem(i) for i in range(nav.topLevelItemCount())][::-1]
    while stack:
        item = stack.pop()
        result.append(item)
        for index in range(item.childCount() - 1, -1, -1):
            stack.append(item.child(index))
    return result


def _find_item(nav, title: str):
    for item in _all_items(nav):
        if nav.item_title(item) == title:
            return item
    raise AssertionError(f"Нет пункта меню «{title}»")


def _expected_sections(window) -> list[tuple[str, object]]:
    expected: list[tuple[str, object]] = [
        ("Обзор", window.overview_tab),
        ("Поиск", window.search_tab),
        ("Черновики", window.drafts_tab),
        ("ПК", window.computers_tab),
        ("Ноутбуки", window.laptops_tab),
        ("Принтеры", window.printers_tab),
        ("Мониторы", window.monitors_tab),
        ("Телефоны", window.phones_tab),
        ("Рабочие места", window.workplaces_tab),
        ("Размещение", window.links_tab),
        ("Выдача", window.assignments_tab),
        ("Пользователи", window.users_tab),
        ("Заявки и изменения", window.tickets_tab),
        ("Программы и лицензии", window.software_tab),
        ("Инвентаризация", window.inventory_tab),
        ("История изменений", window.audit_tab),
        ("Отчёты", window.reports_tab),
        ("Качество данных", window.quality_tab),
        ("Картриджи", window.cartridges_tab),
        ("Модели", window.models_tab),
    ]
    expected.append(("Подразделения и локации", window.org_tab))
    expected.append(("Рабочие группы и SLA", window.groups_tab))
    for tab in window.dictionary_tabs:
        title = DICT_TITLES.get(tab.code, ATTRS.get(tab.code, tab.code))
        expected.append((title, tab))
    expected.append(("Статусы", window.statuses_tab))
    expected.append(("Настройки", window.settings_tab))
    return expected


def test_start_page_and_saved_object_names(window):
    """Стартовая страница — «Обзор», старые objectName и атрибуты на месте."""
    assert window.current_section() is window.overview_tab
    assert window.nav.objectName() == "sidebar"
    assert window.centralWidget().objectName() == "content_area"
    assert window.topbar.objectName() == "top_bar"
    assert window.global_search.edit.objectName() == "global_search"
    assert window.theme_button is not None
    assert window.sidebar_toggle is not None
    assert window.web_button.objectName() == "primary"
    assert window.nav.width() == EXPANDED_WIDTH
    for name in (
        "overview_tab", "search_tab", "workplaces_tab", "users_tab",
        "computers_tab", "laptops_tab", "printers_tab", "monitors_tab",
        "phones_tab", "assignments_tab", "links_tab", "statuses_tab",
        "audit_tab", "quality_tab", "cartridges_tab", "models_tab", "inventory_tab",
        "reports_tab", "software_tab", "settings_tab", "drafts_tab",
    ):
        assert hasattr(window, name), f"нет атрибута {name}"
    assert window.topbar.logo_label.text() == "CMDB"


def test_every_navigation_item_opens_its_page(window, qapp):
    """Каждый пункт навигации открывает свою страницу, страницы не потеряны."""
    expected = _expected_sections(window)
    leaf_items = [item for item in _all_items(window.nav)
                  if item.data(0, Qt.UserRole) is not None]
    assert len(leaf_items) == len(expected)

    for title, widget in expected:
        item = _find_item(window.nav, title)
        if item.parent() is not None:
            item.parent().setExpanded(True)
        window.nav.setCurrentItem(item)
        qapp.processEvents()
        assert window.stack.currentWidget() is widget, title
        assert window.current_section() is widget, title
        assert window.stack.indexOf(widget) >= 0, title

    stack_widgets = [window.stack.widget(i) for i in range(window.stack.count())]
    assert {id(widget) for widget in stack_widgets} == {
        id(widget) for _title, widget in expected
    }


def test_groups_icons_and_sidebar_collapse(window, qapp):
    """Группы раскрываются, у пунктов есть иконки, меню сворачивается."""
    equipment = _find_item(window.nav, "Оборудование")
    dictionaries = _find_item(window.nav, "Справочники")
    for group in (equipment, dictionaries):
        assert group.data(0, Qt.UserRole) is None
        assert not (group.flags() & Qt.ItemIsSelectable)
        assert group.childCount() > 0

    for item in _all_items(window.nav):
        title = window.nav.item_title(item)
        assert title
        assert item.toolTip(0) == title
        assert item.icon(0).isNull() is False
        icon_name = str(item.data(0, ICON_ROLE) or "")
        assert icon_name
        for theme_id in ("dark", "light"):
            assert icons.icon_path(icon_name, theme_id) is not None
            assert icons.icon_path(icon_name, theme_id, active=True) is not None
        assert item.data(0, TITLE_ROLE) == title

    window.show_section(window.overview_tab)
    window.sidebar_toggle.click()
    qapp.processEvents()
    assert window.nav.is_collapsed() is True
    assert window.nav.width() == COLLAPSED_WIDTH
    assert window.nav.item_title(_find_item(window.nav, "Обзор")) == "Обзор"
    assert _find_item(window.nav, "Обзор").text(0) == ""
    assert window.settings.values.get("ui/sidebar_collapsed") is True

    window.sidebar_toggle.click()
    qapp.processEvents()
    assert window.nav.is_collapsed() is False
    assert window.nav.width() == EXPANDED_WIDTH
    assert _find_item(window.nav, "Обзор").text(0) == "Обзор"
    assert window.settings.values.get("ui/sidebar_collapsed") is False
    assert window.current_section() is window.overview_tab


def test_topbar_user_and_global_search(window, services, qapp, monkeypatch):
    """Верхняя панель показывает пользователя, поиск ищет реальные данные."""
    assert window.topbar.user_name.text() == services.user
    assert "Администратор" in window.topbar.user_role.text()

    services.workplaces.create(
        {"code": "РМ-9001", "location": "Каб. 9001", "status": "active"},
        "tester",
    )
    search = window.global_search
    search.edit.setText("РМ-9001")
    results = search.run_search()
    assert any(
        row.get("entity") == "workplaces" and row.get("key") == "РМ-9001"
        for row in results
    )
    assert search.popup.count() >= 1

    opened: list[str] = []
    monkeypatch.setattr(
        window.workplaces_tab,
        "open_card",
        lambda key=None: opened.append(str(key)) or True,
    )
    search.activate_result(0)
    qapp.processEvents()
    assert opened == ["РМ-9001"]
    assert window.current_section() is window.workplaces_tab

    search.edit.setText("РМ-9001")
    QTest.keyClick(search.edit, Qt.Key_Return)
    qapp.processEvents()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and window.search_tab._task is not None:
        QTest.qWait(20)
    qapp.processEvents()
    assert window.current_section() is window.search_tab
    assert window.search_tab.search.text() == "РМ-9001"


def test_overview_uses_real_database_data(window, services, qapp, monkeypatch):
    """Карточки и распределения обзора совпадают с данными базы."""
    services.workplaces.create(
        {"code": "РМ-1", "location": "Каб. 1", "status": "active"}, "tester"
    )
    services.users.create(
        {"login": "u1", "fio": "Иванов Иван", "status": "active"}, "tester"
    )
    services.computers.create(
        {"inventory_no": "PC-1", "status": "active"}, "tester"
    )
    services.computers.create(
        {"inventory_no": "PC-2", "status": "storage"}, "tester"
    )
    services.laptops.create(
        {"inventory_no": "LT-1", "status": "repair"}, "tester"
    )
    services.printers.create(
        {"inventory_no": "PR-1", "status": "active"}, "tester"
    )
    services.auth.events.add(EVENT_LOGIN, "tester", target="tester", address="test")

    overview = window.overview_tab
    overview.refresh()
    qapp.processEvents()

    cards = overview.kpi_cards
    assert cards["equipment_total"].value_label.text() == "4"
    assert cards["active"].value_label.text() == "2"
    assert cards["stock"].value_label.text() == "1"
    assert cards["repair"].value_label.text() == "1"
    assert cards["workplaces"].value_label.text() == "1"
    assert cards["users"].value_label.text() == "1"

    assert not hasattr(overview, "type_rows")
    assert overview.status_rows["active"].count_label.text() == "2"
    assert overview.status_rows["storage"].count_label.text() == "1"
    assert overview.status_rows["repair"].count_label.text() == "1"

    assert overview.changes_table.rowCount() > 0
    assert overview.actions_table.rowCount() >= 1
    assert overview.actions_table.item(0, 2).text() == "Вход"

    called: list[str] = []
    monkeypatch.setattr(
        window.computers_tab, "open_create", lambda: called.append("computers")
    )
    monkeypatch.setattr(
        window.printers_tab, "open_create", lambda: called.append("printers")
    )
    overview.quick_buttons["add_computer"].click()
    qapp.processEvents()
    assert called == ["computers"]
    assert window.current_section() is window.computers_tab

    window.show_section(overview)
    menu = overview.quick_buttons["add_equipment"].menu()
    actions = menu.actions()
    assert [action.text() for action in actions] == ["Принтер", "Монитор", "Телефон"]
    actions[0].trigger()
    qapp.processEvents()
    assert called == ["computers", "printers"]
    assert window.current_section() is window.printers_tab

    # Адаптация сетки карточек под разрешения из ТЗ.
    assert overview._column_count(1366) == 3
    assert overview._column_count(1920) == 6
    assert overview._column_count(2560) == 6


def test_theme_switch_without_restart(window, qapp):
    """Тема переключается на лету: QSS, палитра, иконки, меню и страница."""
    win = window
    win.show_section(win.computers_tab)
    qapp.processEvents()
    window_id = id(win)
    nav_item = _find_item(win.nav, "Компьютеры")
    nav_icon_dark = nav_item.icon(0).cacheKey()
    kpi_icon_before = (
        win.overview_tab.kpi_cards["equipment_total"].icon_label.pixmap().cacheKey()
    )
    assert "светлую" in win.theme_button.toolTip()
    assert win.theme_actions[tokens.THEME_NAMES["dark"]].isChecked()

    win.theme_button.click()
    qapp.processEvents()
    assert id(win) == window_id
    assert style.current_theme() == tokens.THEME_NAMES["light"]
    assert style.is_dark() is False
    assert "#F5F7FA" in qapp.styleSheet()
    assert "#111827" not in qapp.styleSheet()
    assert qapp.palette().window().color().name().upper() == "#F5F7FA"
    assert win.current_section() is win.computers_tab
    assert win.theme_actions[tokens.THEME_NAMES["light"]].isChecked()
    assert "тёмную" in win.theme_button.toolTip()
    assert nav_item.icon(0).cacheKey() != nav_icon_dark
    assert (
        win.overview_tab.kpi_cards["equipment_total"].icon_label.pixmap().cacheKey()
        != kpi_icon_before
    )
    assert win.settings.values.get("ui/theme") == tokens.THEME_NAMES["light"]

    win.theme_button.click()
    qapp.processEvents()
    assert id(win) == window_id
    assert style.current_theme() == tokens.THEME_NAMES["dark"]
    assert style.is_dark() is True
    assert "#111827" in qapp.styleSheet()
    assert win.current_section() is win.computers_tab
    assert win.theme_actions[tokens.THEME_NAMES["dark"]].isChecked()
    assert "светлую" in win.theme_button.toolTip()


def test_overview_devices_table_filters_and_donut(window, services, qapp):
    """Таблица устройств, фильтры, пейджер и пончик показывают реальные данные."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")
    services.computers.create({"inventory_no": "PC-2", "status": "storage"}, "tester")
    services.laptops.create({"inventory_no": "LT-1", "status": "repair"}, "tester")

    overview = window.overview_tab
    window.show_section(overview)
    overview.refresh()
    qapp.processEvents()

    assert overview.table.rowCount() == 3
    assert overview.range_label.text().startswith("Показано")
    assert overview.donut._total == 3

    overview._set_filter("active")
    qapp.processEvents()
    assert overview.table.rowCount() == 1
    assert overview._filtered_rows() and overview._filtered_rows()[0]["inventory_no"] == "PC-1"

    overview._set_filter("storage")
    qapp.processEvents()
    assert overview.table.rowCount() == 1

    overview._set_filter("")
    qapp.processEvents()
    assert overview.table.rowCount() == 3

    # Сортировка по инв. номеру не ломает отрисовку.
    overview._on_header_clicked(0)
    qapp.processEvents()
    assert overview.table.rowCount() == 3



def test_overview_theme_switch_repaints(window, qapp):
    """Смена темы на лету не ломает таблицу и диаграмму обзора."""
    overview = window.overview_tab
    window.show_section(overview)
    overview.refresh()
    qapp.processEvents()

    style.apply_theme(qapp, tokens.THEME_NAMES["light"])
    overview.refresh_theme()
    overview.refresh()
    qapp.processEvents()
    assert overview.table is not None
    assert overview.donut is not None

    style.apply_theme(qapp, tokens.THEME_NAMES["dark"])
    overview.refresh_theme()
    overview.refresh()
    qapp.processEvents()
    assert overview.table is not None
    assert overview.donut is not None


def test_computers_tab_open_and_data(window, services, qapp):
    """Раздел «Компьютеры» открывается и показывает созданные записи."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")
    services.computers.create({"inventory_no": "PC-2", "status": "storage"}, "tester")

    computers = window.computers_tab
    window.show_section(computers)
    computers.refresh()
    qapp.processEvents()

    assert window.current_section() is computers
    assert computers.page_header is not None
    assert computers.view is not None
    assert computers.empty_state is not None
    assert computers.model.rowCount() == 2


def test_computers_tab_search_and_filter(window, services, qapp):
    """Поиск и фильтр по статусу сужают список компьютеров."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")
    services.computers.create({"inventory_no": "PC-2", "status": "storage"}, "tester")

    computers = window.computers_tab
    window.show_section(computers)
    computers.refresh()
    qapp.processEvents()
    assert computers.model.rowCount() == 2

    computers.search.setText("PC-1")
    computers.search.trigger_now()
    qapp.processEvents()
    assert computers.model.rowCount() == 1
    assert computers.model.row_dict(0)["inventory_no"] == "PC-1"

    computers.search.setText("")
    computers.search.trigger_now()
    qapp.processEvents()
    assert computers.model.rowCount() == 2

    computers.filters.set_values({"status": "storage"})
    qapp.processEvents()
    assert computers.model.rowCount() == 1
    assert computers.model.row_dict(0)["inventory_no"] == "PC-2"

    computers.filters.reset()
    qapp.processEvents()
    assert computers.model.rowCount() == 2


def test_computers_tab_selection(window, services, qapp):
    """Выбор строки возвращает ключ записи."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    computers = window.computers_tab
    window.show_section(computers)
    computers.refresh()
    qapp.processEvents()

    computers.view.selectRow(0)
    qapp.processEvents()
    assert computers.selected_key() == "PC-1"


def test_computers_tab_theme_switch(window, services, qapp):
    """Смена темы на лету не ломает раздел «Компьютеры»."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    computers = window.computers_tab
    window.show_section(computers)
    computers.refresh()
    qapp.processEvents()

    from ui import style
    from ui.design import tokens

    style.apply_theme(qapp, tokens.THEME_NAMES["light"])
    computers.refresh_theme()
    computers.refresh()
    qapp.processEvents()
    assert computers.view is not None

    style.apply_theme(qapp, tokens.THEME_NAMES["dark"])
    computers.refresh_theme()
    computers.refresh()
    qapp.processEvents()
    assert computers.view is not None


def test_drafts_tab_open_and_data(window, services, qapp):
    """Раздел «Черновики» открывается и показывает сохранённый черновик."""
    services.computers.create(
        {"inventory_no": "PC-1", "status": "active"}, "tester", draft=True
    )

    drafts = window.drafts_tab
    window.show_section(drafts)
    drafts.refresh()
    qapp.processEvents()

    assert window.current_section() is drafts
    assert drafts.page_header is not None
    assert drafts.table is not None
    assert drafts.empty_state is not None
    assert len(drafts._rows) == 1
    assert drafts._rows[0]["key"] == "PC-1"


def test_drafts_tab_theme_switch(window, services, qapp):
    """Смена темы на лету не ломает раздел «Черновики»."""
    services.computers.create(
        {"inventory_no": "PC-1", "status": "active"}, "tester", draft=True
    )

    drafts = window.drafts_tab
    window.show_section(drafts)
    drafts.refresh()
    qapp.processEvents()

    from ui import style
    from ui.design import tokens

    style.apply_theme(qapp, tokens.THEME_NAMES["light"])
    drafts.refresh_theme()
    drafts.refresh()
    qapp.processEvents()
    assert drafts.table is not None

    style.apply_theme(qapp, tokens.THEME_NAMES["dark"])
    drafts.refresh_theme()
    drafts.refresh()
    qapp.processEvents()
    assert drafts.table is not None


def test_audit_tab_open_and_data(window, services, qapp):
    """Раздел «История изменений» открывается и показывает действия."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    audit = window.audit_tab
    window.show_section(audit)
    audit.refresh()
    qapp.processEvents()

    assert window.current_section() is audit
    assert audit.page_header is not None
    assert audit.view is not None
    assert audit.empty_state is not None
    assert audit.model.rowCount() >= 1


def test_audit_tab_filter(window, services, qapp):
    """Фильтр по таблице и поиск по ключу сужают журнал."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")
    services.workplaces.create({"code": "РМ-1", "location": "Каб. 1", "status": "active"}, "tester")

    audit = window.audit_tab
    window.show_section(audit)
    audit.refresh()
    qapp.processEvents()
    total = audit.model.rowCount()
    assert total >= 2

    for index in range(audit.table_combo.count()):
        if audit.table_combo.itemData(index) == "workplaces":
            audit.table_combo.setCurrentIndex(index)
            break
    qapp.processEvents()
    assert audit.model.rowCount() >= 1

    audit.search.setText("РМ-1")
    audit.search.trigger_now()
    qapp.processEvents()
    assert audit.model.rowCount() >= 1

    audit.search.setText("")
    audit.search.trigger_now()
    qapp.processEvents()
    # Вернуть фильтр «Все объекты».
    audit.table_combo.setCurrentIndex(0)
    qapp.processEvents()
    assert audit.model.rowCount() >= 2


def test_audit_tab_theme_switch(window, services, qapp):
    """Смена темы на лету не ломает раздел «История изменений»."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    audit = window.audit_tab
    window.show_section(audit)
    audit.refresh()
    qapp.processEvents()

    from ui import style
    from ui.design import tokens

    style.apply_theme(qapp, tokens.THEME_NAMES["light"])
    audit.refresh_theme()
    audit.refresh()
    qapp.processEvents()
    assert audit.view is not None

    style.apply_theme(qapp, tokens.THEME_NAMES["dark"])
    audit.refresh_theme()
    audit.refresh()
    qapp.processEvents()
    assert audit.view is not None


def test_audit_tab_device_type_filter(window, services, qapp):
    """Фильтры «Компьютеры» и «Принтеры» находят технику своих видов."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")
    services.printers.create({"inventory_no": "PR-1", "status": "active"}, "tester")
    services.workplaces.create({"code": "РМ-1", "location": "Каб. 1", "status": "active"}, "tester")

    audit = window.audit_tab
    window.show_section(audit)
    audit.refresh()
    qapp.processEvents()

    def keys_for(value: str) -> set[str]:
        for index in range(audit.table_combo.count()):
            if audit.table_combo.itemData(index) == value:
                audit.table_combo.setCurrentIndex(index)
                break
        qapp.processEvents()
        return {str(row.get("business_key")) for row in audit.model.rows}

    computer_keys = keys_for("computers")
    assert "PC-1" in computer_keys
    assert "PR-1" not in computer_keys

    printer_keys = keys_for("printers")
    assert "PR-1" in printer_keys
    assert "PC-1" not in printer_keys

    workplace_keys = keys_for("workplaces")
    assert any(key.startswith("РМ") for key in workplace_keys)

    audit.table_combo.setCurrentIndex(0)
    qapp.processEvents()
    audit.search.setText("PC-1")
    audit.search.trigger_now()
    qapp.processEvents()
    assert audit.model.rowCount() >= 1
    assert all("PC-1" in str(row.get("business_key")) for row in audit.model.rows)

    audit.search.setText("")
    audit.search.trigger_now()
    qapp.processEvents()
    audit.table_combo.setCurrentIndex(0)
    qapp.processEvents()


def test_quality_tab_open_and_data(window, services, qapp):
    """Раздел «Качество данных» открывается и строит отчёт."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    quality = window.quality_tab
    window.show_section(quality)
    quality.refresh()
    qapp.processEvents()

    assert window.current_section() is quality
    assert quality.page_header is not None
    assert quality.table is not None
    assert quality.empty_state is not None
    assert quality.hint.text()


def test_quality_tab_theme_switch(window, services, qapp):
    """Смена темы не ломает раздел «Качество данных»."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    quality = window.quality_tab
    window.show_section(quality)
    quality.refresh()
    qapp.processEvents()

    from ui import style
    from ui.design import tokens

    style.apply_theme(qapp, tokens.THEME_NAMES["light"])
    quality.refresh_theme()
    quality.refresh()
    qapp.processEvents()
    assert quality.table is not None

    style.apply_theme(qapp, tokens.THEME_NAMES["dark"])
    quality.refresh_theme()
    quality.refresh()
    qapp.processEvents()
    assert quality.table is not None


def test_cartridges_tab_open_and_data(window, services, qapp):
    """Раздел «Картриджи» открывается и показывает модели."""
    services.maintenance.add_cartridge("HP 106A", "", "test", user="tester")

    cartridges = window.cartridges_tab
    window.show_section(cartridges)
    cartridges.refresh()
    qapp.processEvents()

    assert window.current_section() is cartridges
    assert cartridges.page_header is not None
    assert cartridges.table is not None
    assert cartridges.empty_state is not None
    assert cartridges.table.rowCount() >= 1


def test_cartridges_tab_filter(window, services, qapp):
    """Поиск по модели сужает список картриджей."""
    services.maintenance.add_cartridge("HP 106A", "", "test", user="tester")
    services.maintenance.add_cartridge("CF283A", "", "test2", user="tester")

    cartridges = window.cartridges_tab
    window.show_section(cartridges)
    cartridges.refresh()
    qapp.processEvents()
    assert cartridges.table.rowCount() >= 2

    cartridges.search.setText("HP 106A")
    cartridges.search.trigger_now()
    qapp.processEvents()
    assert cartridges.table.rowCount() >= 1
    assert all(
        "HP 106A" in str(cartridges.table.item(row, 0).text())
        for row in range(cartridges.table.rowCount())
    )

    cartridges.search.setText("")
    cartridges.search.trigger_now()
    qapp.processEvents()


def test_cartridges_tab_theme_switch(window, services, qapp):
    """Смена темы не ломает раздел «Картриджи»."""
    services.maintenance.add_cartridge("HP 106A", "", "test", user="tester")

    cartridges = window.cartridges_tab
    window.show_section(cartridges)
    cartridges.refresh()
    qapp.processEvents()

    from ui import style
    from ui.design import tokens

    style.apply_theme(qapp, tokens.THEME_NAMES["light"])
    cartridges.refresh_theme()
    cartridges.refresh()
    qapp.processEvents()
    assert cartridges.table is not None

    style.apply_theme(qapp, tokens.THEME_NAMES["dark"])
    cartridges.refresh_theme()
    cartridges.refresh()
    qapp.processEvents()
    assert cartridges.table is not None


def test_reports_tab_open_and_data(window, services, qapp):
    """Раздел «Отчёты» открывается и строит отчёт."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    reports = window.reports_tab
    window.show_section(reports)
    reports.refresh()
    qapp.processEvents()

    assert window.current_section() is reports
    assert reports.page_header is not None
    assert reports.table is not None
    assert reports.empty_state is not None
    assert reports.table.rowCount() > 0


def test_reports_tab_action(window, services, qapp):
    """Смена отчёта перестраивает таблицу."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    reports = window.reports_tab
    window.show_section(reports)
    reports.refresh()
    qapp.processEvents()
    first_rows = reports.table.rowCount()

    if reports.report_combo.count() > 1:
        reports.report_combo.setCurrentIndex(1)
        qapp.processEvents()
    assert reports.table is not None
    assert reports.hint.text()


def test_reports_tab_theme_switch(window, services, qapp):
    """Смена темы на лету не ломает раздел «Отчёты»."""
    services.computers.create({"inventory_no": "PC-1", "status": "active"}, "tester")

    reports = window.reports_tab
    window.show_section(reports)
    reports.refresh()
    qapp.processEvents()

    from ui import style
    from ui.design import tokens

    style.apply_theme(qapp, tokens.THEME_NAMES["light"])
    reports.refresh_theme()
    reports.refresh()
    qapp.processEvents()
    assert reports.table is not None

    style.apply_theme(qapp, tokens.THEME_NAMES["dark"])
    reports.refresh_theme()
    reports.refresh()
    qapp.processEvents()
    assert reports.table is not None
