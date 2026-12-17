"""
Смоук-запуск GUI без дисплея: проверка окна, данных и тем, скриншоты.

Запуск: python tools/smoke_gui.py
Результат: PNG-снимки главного окна в двух темах и карточки РМ,
печать счётчиков и путей к файлам.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

# Без дисплея: Qt рисует в память, снимки сохраняются через widget.grab().
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from db.connection import Database, ensure_database  # noqa: E402
from services import AppServices  # noqa: E402
from ui import style  # noqa: E402
from ui.dialogs.assignment_dialog import AssignmentDialog  # noqa: E402
from ui.dialogs.card_dialog import CardDialog  # noqa: E402
from ui.dialogs.diff_dialog import DiffDialog  # noqa: E402
from ui.dialogs.help_dialog import HelpDialog  # noqa: E402
from ui.dialogs.history_dialog import HistoryDialog  # noqa: E402
from ui.dialogs.link_dialog import LinkDialog  # noqa: E402
from ui.dialogs.state_at_date_dialog import StateAtDateDialog  # noqa: E402
from ui.dialogs.workplace_dialog import WorkplaceDialog  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from utils.config import DEFAULTS, AppConfig  # noqa: E402
from utils.demo import seed_demo  # noqa: E402
from utils.export import default_name, export_csv  # noqa: E402
from utils.fields import FIELDS  # noqa: E402


def pump(app: QApplication, times: int = 5) -> None:
    """Прокручивает очередь событий, чтобы интерфейс отрисовался."""
    for _ in range(times):
        app.processEvents()


def register_system_fonts() -> None:
    """Подгружает шрифты для offscreen-отрисовки.

    В безоконном режиме Qt на Windows не видит системные шрифты (0 семейств),
    и текст на снимках пропадает. Приложению это не нужно: там шрифты даёт
    обычная оконная платформа.
    """
    from PyQt5.QtGui import QFontDatabase

    fonts = QFontDatabase()
    if fonts.families():
        return
    candidates = []
    windows_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates.extend(windows_dir / name for name in ("segoeui.ttf", "arial.ttf", "tahoma.ttf"))
    candidates.extend(
        Path(path)
        for path in (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        )
    )
    for path in candidates:
        if path.exists():
            fonts.addApplicationFont(str(path))
    print("Шрифты для снимков:", fonts.families())


def main() -> int:
    workdir = Path(tempfile.mkdtemp(prefix="cmdb_smoke_"))
    shots = Path(tempfile.gettempdir()) / "cmdb_shots"
    shots.mkdir(parents=True, exist_ok=True)

    db_path = workdir / "cmdb.db"
    ensure_database(db_path)
    database = Database(db_path)
    created = seed_demo(database, "demo", 40)
    print("Демо-данные:", created)

    services = AppServices(database, user="demo", lenient_codes=False, table_limit=500)
    config = AppConfig(path=workdir / "config.json", data={name: dict(value) if isinstance(value, dict) else value for name, value in DEFAULTS.items()})
    config.set("database", "path", str(db_path))
    config.set("export", "dir", str(workdir / "exports"))

    app = QApplication.instance() or QApplication([])
    register_system_fonts()
    style.apply_theme(app, "Тёмная")

    window = MainWindow(services, config)
    window.resize(1380, 860)
    window.show()
    # Тема из QSettings прошлого запуска не должна влиять на снимки.
    window.apply_theme("Тёмная")
    pump(app)

    dark_path = shots / "cmdb_dark.png"
    window.grab().save(str(dark_path))
    print("Снимок (тёмная тема):", dark_path)

    # Карточка РМ с привязанной техникой — в тёмной теме.
    dialog = CardDialog(services, "workplaces", "РМ-0001", window)
    dialog.show()
    pump(app)
    card_path = shots / "cmdb_card.png"
    dialog.grab().save(str(card_path))
    print("Снимок (карточка РМ):", card_path)
    assert dialog.tabs.count() == 4, "в карточке должно быть четыре вкладки"
    assert not (dialog.windowFlags() & Qt.WindowContextHelpButtonHint), (
        "кнопка «?» в заголовке карточки не должна показываться"
    )
    assert [dialog.tabs.tabText(i) for i in range(4)] == [
        "Реквизиты", "Пользователь", "Рабочее место", "История"
    ], "неверные названия вкладок карточки"
    dialog.close()

    # Карточка пользователя: техника и рабочие места.
    user_card = CardDialog(services, "users", "user001", window)
    user_card.show()
    pump(app)
    print("Карточка пользователя: вкладок", user_card.tabs.count())
    user_card.close()

    window.apply_theme("Светлая")
    pump(app)
    light_path = shots / "cmdb_light.png"
    window.grab().save(str(light_path))
    print("Снимок (светлая тема):", light_path)

    # История версий: делаем правку, чтобы появилась вторая версия.
    services.workplaces.update("РМ-0002", {"location": "Корпус Г, каб. 501"}, "demo")
    history = services.workplaces.get_history("РМ-0002")
    print("Версий у РМ-0002:", len(history))
    assert len(history) >= 2

    # Остальные диалоги: история, сравнение версий, состояние на дату, привязка.
    history_dialog = HistoryDialog(services.workplaces, "workplaces", "РМ-0002", window)
    history_dialog.show()
    pump(app)
    history_path = shots / "cmdb_history.png"
    history_dialog.grab().save(str(history_path))
    print("Снимок (история версий):", history_path)

    diff_dialog = DiffDialog(history[1], history[0], FIELDS["workplaces"], parent=window)
    diff_dialog.show()
    pump(app)
    diff_dialog.close()

    at_date = StateAtDateDialog(
        services.workplaces, "workplaces", "РМ-0002", FIELDS["workplaces"], window
    )
    at_date.show()
    pump(app)
    at_date.close()

    link_dialog = LinkDialog(services, "РМ-0003", window)
    link_dialog.show()
    pump(app)
    link_dialog.close()
    history_dialog.close()

    # Выдача техники и справка.
    assignment_dialog = AssignmentDialog(services, user_login="user001", parent=window)
    assignment_dialog.show()
    pump(app)
    assignment_dialog.close()

    help_dialog = HelpDialog(window)
    help_dialog.show()
    pump(app)
    print("Справка: вкладок", help_dialog.tabs.count())
    assert help_dialog.tabs.count() == 3
    assert [help_dialog.tabs.tabText(i) for i in range(3)] == [
        "Локальная версия", "Веб версия", "Разработчик"
    ], "неверные вкладки справки"
    help_path = shots / "cmdb_help.png"
    help_dialog.grab().save(str(help_path))
    print("Снимок (справка):", help_path)
    help_dialog.close()

    # Смена базы данных из интерфейса: диалог видит текущий путь.
    from ui.dialogs.database_dialog import DatabaseDialog  # noqa: E402

    db_dialog = DatabaseDialog(config, window)
    db_dialog.show()
    pump(app)
    assert str(db_dialog.path_edit.text()) == str(config.db_path)
    print("Диалог смены БД: путь", db_dialog.path_edit.text())
    db_dialog.close()

    # Раздел поиска: запрос идёт в фоновом потоке.
    window.nav.setCurrentItem(window.nav.topLevelItem(0))
    window.search_tab.search.setText("РМ-0007")
    window.search_tab.run_search()
    for _ in range(100):
        app.processEvents()
        if window.search_tab.model.rowCount():
            break
        time.sleep(0.05)
    assert window.search_tab.model.rowCount() > 0, "поиск на вкладке не дал результатов"
    print("Поиск на вкладке: найдено", window.search_tab.model.rowCount())

    # Экспорт CSV.
    rows = services.workplaces.list_current()
    csv_path = workdir / default_name("workplaces", "csv")
    columns = [("code", "Код РМ"), ("location", "Расположение"),
               ("user_fio", "Ответственный"), ("status", "Статус")]
    count = export_csv(csv_path, columns, rows, ";", "utf-8-sig")
    print("CSV:", count, "строк →", csv_path)

    # Новые возможности 2.7.0.
    from services.report_service import REPORTS  # noqa: E402
    from utils.documents import build_record_document  # noqa: E402

    window.inventory_tab.refresh()
    window.reports_tab.refresh()
    for key, _title in REPORTS:
        report = services.reports.build(key, 30)
        assert "rows" in report
    print("Отчёты: построено", len(REPORTS))

    session = services.inventory.start("Смоук-проверка", "")
    expected = services.inventory.expected(session)
    assert expected, "в списке инвентаризации должна быть техника"
    number = str(expected[0]["inventory_no"])
    found = services.inventory.mark_by_code(session, number)
    assert found and services.inventory.totals(session)["ok"] >= 1
    services.inventory.close(session)
    print("Инвентаризация: отмечено", found["equipment_no"])

    services.maintenance.add(
        "pc", number, "12.12.2026", "repair", "Смоук-ремонт", 150, "demo",
    )
    jobs = services.maintenance.jobs("pc", number)
    assert jobs, "журнал обслуживания должен содержать запись"
    print("Обслуживание: записей", len(jobs), "| гарантия:", len(services.maintenance.warranty_due(30)))

    # Справочники: одна общая таблица на атрибут, без привязки к типу.
    names = [item["table_name"] for item in services.values_dict.repo.registry()]
    from db.attrs import ATTRS  # noqa: E402

    assert len(names) == len(set(names)) and len(names) == len(ATTRS)
    assert all(name.startswith("attr_") for name in names)
    assert not services.database.query(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'dict\\_%'"
        " ESCAPE '\\'"
    ), "таблиц dict_<сущность>_<поле> быть не должно"
    services.computers.repo.remember_value("model", "Смоук-модель", "demo")
    assert any(
        item["value"] == "Смоук-модель"
        for item in services.computers.repo.known_values("model", 1000)
    ), "значение справочника должно попасть в подсказки"
    print("Справочников атрибутов:", len(names))

    name, page = build_record_document(services, "users", "user001")
    assert "Акт приёма-передачи" in page
    name, page = build_record_document(services, "computers", number if number.startswith("PC") else "PC-0001")
    assert "Паспорт техники" in page
    print("Документы: собраны акт и паспорт")

    target = services.users.list_current()[0]["login"]
    summary = services.transfer.run(target, mode="storage", status="fired", author="demo")
    print("Передача дел:", summary["devices"], "техники,", summary["workplaces"], "РМ")
    assert not summary["errors"]

    # Проверки навигации.
    # 12 разделов (включая «Черновики») + группы «Оборудование» и
    # «Справочники» + 2 последних пункта.
    assert window.nav.topLevelItemCount() == 16, "ожидалось 16 пунктов меню"
    assert window.stack.count() == 28, "ожидалось 28 страниц навигации"
    assert window.current_section() is window.overview_tab, "стартовый раздел — Обзор"
    groups = [
        window.nav.topLevelItem(index)
        for index in range(window.nav.topLevelItemCount())
        if window.nav.topLevelItem(index).childCount()
    ]
    assert groups and all(not item.isExpanded() for item in groups), (
        "группы меню должны быть свёрнуты по умолчанию"
    )
    assert hasattr(window, "drafts_tab"), "нужен раздел «Черновики»"
    assert hasattr(window, "conn_sync_value"), "нужна карточка подключения"
    menu_titles = [action.text() for action in window.menuBar().actions()]
    assert "Веб-сервер…" in menu_titles, "пункт меню «Веб-сервер…» пропал"
    assert (menu_titles.index("Веб-сервер…") < menu_titles.index("Вид")
            < menu_titles.index("Справка")), (
        "пункт «Веб-сервер…» должен стоять перед «Вид» и «Справка»"
    )
    assert window.workplaces_tab.model.rowCount() == 40
    assert window.users_tab.model.rowCount() == 22
    assert window.links_tab.model.rowCount() >= 100
    assert window.assignments_tab.model.rowCount() > 0
    assert services.search.search("РМ-0005"), "поиск по коду РМ не работает"
    assert services.search.search("user001"), "поиск пользователя не работает"
    assert services.consistency.check() == [], "нарушений быть не должно"

    # Импорт CSV: диалог показывает строки и ловит пустые обязательные поля.
    from ui.dialogs.import_dialog import ImportDialog  # noqa: E402
    from utils.importer import apply_rows, prepare_rows, read_table  # noqa: E402

    import_path = workdir / "users_import.csv"
    import_path.write_text(
        "Логин;ФИО\nsmoke_user;Тестовый Пользователь\n;Без логина\n",
        encoding="utf-8-sig",
    )
    import_dialog = ImportDialog(services, config, entity="users", parent=window)
    import_dialog.show()
    pump(app)
    import_dialog.path = import_path
    import_dialog.path_label.setText(str(import_path))
    # Лист читается без диалога выбора файла: подставляем его напрямую.
    from utils.importer import read_sheets  # noqa: E402

    import_dialog.sheets = read_sheets(import_path)
    import_dialog.sheet_combo.clear()
    for sheet_index, (sheet_title, sheet_rows) in enumerate(import_dialog.sheets):
        import_dialog.sheet_combo.addItem(sheet_title or "Лист 1", sheet_index)
    import_dialog._reload()
    good = sum(1 for row in import_dialog.rows if row.ok)
    bad = len(import_dialog.rows) - good
    print("Импорт: готово", good, "с ошибками", bad)
    assert (good, bad) == (1, 1), "импорт должен отсеять пустой логин"
    assert import_dialog.entity_combo.count() == 7
    assert import_dialog.load_button.isEnabled()
    import_path_shot = shots / "cmdb_import.png"
    import_dialog.grab().save(str(import_path_shot))
    print("Снимок (импорт):", import_path_shot)
    import_dialog.close()

    table = read_table(import_path)
    prepared = prepare_rows("users", table[0], table, services.users)
    outcome = apply_rows(services.users, prepared)
    assert outcome.imported == 1 and outcome.skipped == 1
    assert services.users.get_current("smoke_user") is not None
    services.users.soft_delete("smoke_user", "demo")

    stats = database.stats()
    print("Счётчики БД:", stats)
    print("Проверки смоука пройдены.")

    database.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
