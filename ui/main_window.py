"""
Главное окно CMDB с боковой навигацией.

Слева — список разделов (пользователи, рабочие места, техника, связи, поиск,
журнал), справа — выбранный раздел. Карточка объекта открывается двойным
кликом. Тема переключается в меню «Вид», справка — по F1. Версия программы
видна только в справке.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from PyQt5.QtCore import QProcess, QSettings, QTimer, Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QAction,
    QActionGroup,
    QApplication,
    QDialog,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui.version import APP_NAME, app_title
from services import AppServices
from ui import style
from ui.dialogs.access_dialog import AccessDialog
from ui.dialogs.database_dialog import DatabaseDialog
from ui.dialogs.help_dialog import HelpDialog
from ui.dialogs.import_dialog import ImportDialog
from ui.dialogs.reminder_dialog import ReminderDialog
from ui.dialogs.web_server_dialog import WebServerDialog
from ui.tabs.assignments_tab import AssignmentsTab
from ui.tabs.audit_tab import AuditTab
from ui.tabs.cartridges_tab import CartridgesTab
from ui.tabs.computers_tab import ComputersTab
from ui.tabs.dictionary_tab import DictionaryTab
from ui.tabs.laptops_tab import LaptopsTab
from ui.tabs.inventory_tab import InventoryTab
from ui.tabs.links_tab import LinksTab
from ui.tabs.monitors_tab import MonitorsTab
from ui.tabs.phones_tab import PhonesTab
from ui.tabs.printers_tab import PrintersTab
from ui.tabs.quality_tab import QualityTab
from ui.tabs.reports_tab import ReportsTab
from ui.tabs.search_tab import SearchTab
from ui.tabs.settings_tab import SettingsTab
from ui.tabs.software_tab import SoftwareTab
from ui.tabs.statuses_tab import StatusesTab
from ui.tabs.users_tab import UsersTab
from ui.tabs.workplaces_tab import WorkplacesTab
from ui.themes import DEFAULT_THEME, THEMES
from ui.widgets.status_bar import AppStatusBar
from db.attrs import ATTRS, DICT_MENU_CODES, DICT_TITLES
from utils.export import ExportUnavailable, default_name, export_workbook
from utils.fields import ENTITY_LABELS_PLURAL, FIELDS
from utils.paths import app_dir
from utils.startup import open_log

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """Единое окно приложения с боковым списком разделов."""

    def __init__(self, services: AppServices, config, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.settings = QSettings("CMDB", "App")

        # Версия в заголовке не дублируется — она есть только в справке.
        self.setWindowTitle(f"{app_title()} — учёт рабочих мест и техники")
        self.setMinimumSize(1180, 720)
        self.resize(1480, 900)

        self._build_ui()
        self._build_menu()
        self._build_status_bar()

        theme = str(self.settings.value("ui/theme", config.theme))
        self.apply_theme(theme)

        geometry = self.settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)

        self.refresh_counts()
        self._start_session_timer()

    def _start_session_timer(self) -> None:
        """Отметка работы: кто ещё открыл базу и кто давно не отвечает."""
        try:
            self.services.sessions.start()
        except Exception:  # noqa: BLE001 - отметка не должна мешать запуску
            logger.warning("Не удалось отметить начало работы", exc_info=True)
        self.session_timer = QTimer(self)
        self.session_timer.setInterval(60_000)
        self.session_timer.timeout.connect(self._heartbeat)
        self.session_timer.start()

    def _heartbeat(self) -> None:
        """Обновляет отметку и подсказывает о других пользователях."""
        try:
            self.services.sessions.heartbeat()
            others = self.services.sessions.others()
        except Exception:  # noqa: BLE001
            return
        if others:
            names = ", ".join(sorted({str(item["user_login"]) for item in others}))
            self.status.flash(f"С базой работают: {names}")

    def show_reminders(self) -> None:
        """Напоминания о гарантии, ТО и инвентаризации при запуске."""
        try:
            items = self.services.reminders.collect()
        except Exception:  # noqa: BLE001 - напоминания не должны мешать работе
            logger.warning("Не удалось построить напоминания", exc_info=True)
            return
        if not items:
            return
        dialog = ReminderDialog(items, self)
        dialog.openRequested.connect(self.open_record)
        dialog.exec_()

    # ------------------------------------------------------------------ #
    #  Построение окна
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("content_area")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 6)
        layout.setSpacing(8)

        # Боковое меню — дерево: раздел «Справочники» раскрывается.
        self.nav = QTreeWidget(central)
        self.nav.setObjectName("sidebar")
        self.nav.setFixedWidth(260)
        self.nav.setHeaderHidden(True)
        self.nav.setRootIsDecorated(True)
        self.nav.setIndentation(12)
        self.nav.setExpandsOnDoubleClick(False)
        #: Номер страницы стека → пункт меню.
        self._nav_items: dict[int, QTreeWidgetItem] = {}
        layout.addWidget(self.nav)

        self.stack = QStackedWidget(central)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.workplaces_tab = WorkplacesTab(self.services, self.config, self)
        self.users_tab = UsersTab(self.services, self.config, self)
        self.computers_tab = ComputersTab(self.services, self.config, self)
        self.laptops_tab = LaptopsTab(self.services, self.config, self)
        self.printers_tab = PrintersTab(self.services, self.config, self)
        self.monitors_tab = MonitorsTab(self.services, self.config, self)
        self.phones_tab = PhonesTab(self.services, self.config, self)
        self.assignments_tab = AssignmentsTab(self.services, self.config, self)
        self.links_tab = LinksTab(self.services, self.config, self)
        self.search_tab = SearchTab(self.services, self)
        self.statuses_tab = StatusesTab(self.services, self.config, self)
        self.audit_tab = AuditTab(self.services, self.config, self)
        self.quality_tab = QualityTab(self.services, self.config, self)
        self.cartridges_tab = CartridgesTab(self.services, self.config, self)
        # Свой раздел-справочник для значений, которые не правятся в
        # карточках пользователей и техники (модели, помещения, ОС…).
        self.dictionary_tabs = [
            DictionaryTab(self.services, code, self.config, self)
            for code in DICT_MENU_CODES
        ]
        self.inventory_tab = InventoryTab(self.services, self.config, self)
        self.reports_tab = ReportsTab(self.services, self.config, self)
        self.software_tab = SoftwareTab(self.services, self.config, self)
        self.settings_tab = SettingsTab(self.services, self.config, self)
        self.settings_tab.databaseChangeRequested.connect(
            self._on_database_change_requested
        )

        self.entity_tabs = (
            self.workplaces_tab,
            self.users_tab,
            self.computers_tab,
            self.laptops_tab,
            self.printers_tab,
            self.monitors_tab,
            self.phones_tab,
        )

        # Поиск — первым: с него начинают работу.
        sections = (
            (self.search_tab, "Поиск"),
            (self.workplaces_tab, "Рабочие места"),
            (self.assignments_tab, "Выдача"),
            (self.links_tab, "Размещение"),
            (self.inventory_tab, "Инвентаризация"),
            (self.reports_tab, "Отчёты"),
        )
        # Все справочники, включая виды техники, картриджи и значения атрибутов.
        reference_sections: list[tuple[QWidget, str]] = [
            (self.users_tab, "Пользователи"),
            (self.cartridges_tab, "Картриджи"),
            (self.computers_tab, "ПК"),
            (self.laptops_tab, "Ноутбуки"),
            (self.printers_tab, "Принтеры"),
            (self.monitors_tab, "Мониторы"),
            (self.phones_tab, "Телефоны"),
        ]
        for tab in self.dictionary_tabs:
            reference_sections.append(
                (tab, DICT_TITLES.get(tab.code, ATTRS.get(tab.code, tab.code)))
            )
            # Статусы — сразу под Моделями.
            if tab.code == "model":
                reference_sections.append((self.statuses_tab, "Статусы"))
        last_sections = (
            (self.software_tab, "Программы и лицензии"),
            (self.quality_tab, "Качество данных"),
            (self.audit_tab, "Журнал изменений"),
            (self.settings_tab, "Настройки"),
        )

        def add_item(title: str, widget: QWidget, parent: QTreeWidgetItem | None = None):
            """Добавляет пункт меню и ставит раздел в стек."""
            item = QTreeWidgetItem([f"  {title}"])
            item.setData(0, Qt.UserRole, self.stack.count())
            self.stack.addWidget(widget)
            if parent is None:
                self.nav.addTopLevelItem(item)
            else:
                parent.addChild(item)
            self._nav_items[self.stack.count() - 1] = item
            return item

        for widget, title in sections:
            add_item(title, widget)

        # Все справочники — в один раскрывающийся пункт.
        group = QTreeWidgetItem(["  Справочники"])
        group.setFlags(Qt.ItemIsEnabled)  # группа раскрывается, но не открывается
        self.nav.addTopLevelItem(group)
        for widget, title in reference_sections:
            add_item(title, widget, group)
        group.setExpanded(True)

        for widget, title in last_sections:
            add_item(title, widget)

        self.nav.currentItemChanged.connect(self._on_section_changed)
        self.nav.itemClicked.connect(self._on_nav_clicked)
        self.show_section(self.search_tab)

        for tab in self.entity_tabs + (self.assignments_tab, self.links_tab):
            tab.recordsChanged.connect(self._on_records_changed)

        # Правка справочника меняет подписи и списки статусов во всех разделах.
        self.statuses_tab.recordsChanged.connect(self._on_statuses_changed)

        self.search_tab.openRequested.connect(self.open_record)
        self.quality_tab.openRequested.connect(self.open_record)
        self.cartridges_tab.recordsChanged.connect(self._on_values_changed)
        for tab in self.dictionary_tabs:
            tab.recordsChanged.connect(self._on_values_changed)

    def _build_menu(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("Файл")
        switch_db_action = QAction("Сменить базу данных…", self)
        switch_db_action.setShortcut(QKeySequence("Ctrl+D"))
        switch_db_action.triggered.connect(self.open_database_dialog)
        file_menu.addAction(switch_db_action)

        settings_action = QAction("Настройки…", self)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.triggered.connect(self.open_settings)
        file_menu.addAction(settings_action)
        file_menu.addSeparator()

        export_action = QAction("Экспорт текущей вкладки в CSV…", self)
        export_action.setShortcut(QKeySequence("Ctrl+E"))
        export_action.triggered.connect(self._export_current)
        file_menu.addAction(export_action)

        self.import_action = QAction("Импорт из CSV, Excel или ODS…", self)
        self.import_action.setShortcut(QKeySequence("Ctrl+I"))
        self.import_action.triggered.connect(self.open_import)
        file_menu.addAction(self.import_action)

        self.transfer_action = QAction("Увольнение и перевод сотрудника…", self)
        self.transfer_action.setShortcut(QKeySequence("Ctrl+T"))
        self.transfer_action.triggered.connect(self.open_transfer)
        file_menu.addAction(self.transfer_action)

        access_action = QAction("Пользователь и роль…", self)
        access_action.triggered.connect(self.open_access)
        file_menu.addAction(access_action)

        # Веб-версия: запуск и остановка кнопкой. Только администратор.
        self.web_action = QAction("Веб-сервер…", self)
        self.web_action.setToolTip(
            "Запуск и остановка веб-версии: этот компьютер или удалённый"
        )
        self.web_action.triggered.connect(self.open_web_server)
        self.web_action.setVisible(self.services.can_admin)
        file_menu.addAction(self.web_action)

        export_all_action = QAction("Экспорт всей базы в Excel…", self)
        export_all_action.triggered.connect(self.export_all_excel)
        file_menu.addAction(export_all_action)

        restore_action = QAction("Восстановить из копии…", self)
        restore_action.triggered.connect(self.restore_from_backup)
        file_menu.addAction(restore_action)

        consistency_action = QAction("Проверка согласованности…", self)
        consistency_action.triggered.connect(self.run_consistency_check)
        file_menu.addAction(consistency_action)

        file_menu.addSeparator()
        exit_action = QAction("Выход", self)
        exit_action.setShortcut(QKeySequence("Ctrl+Q"))
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        view_menu = menu_bar.addMenu("Вид")
        refresh_action = QAction("Обновить", self)
        refresh_action.setShortcut(QKeySequence("F5"))
        refresh_action.triggered.connect(self.refresh_all)
        view_menu.addAction(refresh_action)

        find_action = QAction("Перейти к поиску", self)
        find_action.setShortcut(QKeySequence("Ctrl+F"))
        find_action.triggered.connect(self._focus_search)
        view_menu.addAction(find_action)

        reminders_action = QAction("Напоминания…", self)
        reminders_action.triggered.connect(self.show_reminders)
        view_menu.addAction(reminders_action)

        scan_action = QAction("Сканировать код (QR, штрихкод)", self)
        scan_action.setShortcut(QKeySequence("Ctrl+L"))
        scan_action.triggered.connect(self.focus_scan)
        view_menu.addAction(scan_action)

        view_menu.addSeparator()
        theme_menu = view_menu.addMenu("Тема")
        self.theme_group = QActionGroup(self)
        self.theme_group.setExclusive(True)
        self.theme_actions: dict[str, QAction] = {}
        for name in THEMES:
            action = QAction(name, self, checkable=True)
            action.triggered.connect(lambda _checked, theme=name: self.apply_theme(theme))
            self.theme_group.addAction(action)
            theme_menu.addAction(action)
            self.theme_actions[name] = action

        help_menu = menu_bar.addMenu("Справка")
        help_action = QAction("Руководство и разработчик", self)
        help_action.setShortcut(QKeySequence.HelpContents)  # F1
        help_action.triggered.connect(self.show_help)
        help_menu.addAction(help_action)

        log_action = QAction("Открыть журнал", self)
        log_action.triggered.connect(lambda: open_log(self))
        help_menu.addAction(log_action)

    def _build_status_bar(self) -> None:
        self.status = AppStatusBar(self)
        self.setStatusBar(self.status)
        self.status.set_database(
            self.services.database.path, self.services.database.schema_version()
        )
        self.status.set_user(self.services.user)
        # Кнопка веб-версии в правом верхнем углу: только у администратора.
        self.web_button = QPushButton("Веб-сервер")
        self.web_button.setObjectName("primary")
        self.web_button.setToolTip(
            "Запустить или остановить веб-версию: на этом компьютере "
            "или удалённом"
        )
        self.web_button.clicked.connect(self.open_web_server)
        self.web_button.setVisible(self.services.can_admin)
        self.menuBar().setCornerWidget(self.web_button, Qt.TopRightCorner)
        self.apply_roles()

    # ------------------------------------------------------------------ #
    #  Навигация
    # ------------------------------------------------------------------ #
    def _on_section_changed(self, current, previous=None) -> None:  # noqa: ARG002
        """Смена раздела: открываем его страницу и обновляем счётчики."""
        if current is None:
            return
        index = current.data(0, Qt.UserRole)
        if index is None:
            return  # нажата группа «Справочники»
        self.stack.setCurrentIndex(int(index))
        self.refresh_counts()

    def _on_nav_clicked(self, item: QTreeWidgetItem, column: int = 0) -> None:
        """Клик по группе «Справочники» раскрывает и сворачивает её."""
        if item.childCount():
            item.setExpanded(not item.isExpanded())

    def current_section(self) -> QWidget:
        """Виджет активного раздела."""
        return self.stack.currentWidget()

    def show_section(self, widget: QWidget) -> None:
        """Переключает боковую навигацию на нужный раздел."""
        index = self.stack.indexOf(widget)
        if index < 0:
            return
        item = self._nav_items.get(index)
        if item is not None and item.parent() is not None:
            item.parent().setExpanded(True)
        if item is not None:
            self.nav.setCurrentItem(item)
        self.stack.setCurrentIndex(index)

    # ------------------------------------------------------------------ #
    #  Смена базы данных
    # ------------------------------------------------------------------ #
    def open_database_dialog(self) -> None:
        """Диалог смены БД: файл, тестовая база, пересоздание тестовой."""
        dialog = DatabaseDialog(self.config, self)
        if dialog.exec_() != QDialog.Accepted:
            return
        target = dialog.selected_path()
        logger.info("Пользователь выбрал другую БД: %s", target)
        self.config.set("database", "path", str(target))
        try:
            self.config.save()
        except OSError as exc:
            logger.exception("Не удалось сохранить путь БД в config.json")
            QMessageBox.warning(
                self, "Смена базы", f"Не удалось сохранить настройку:\n{exc}"
            )
            return
        self._restart_with_database(target)

    def open_settings(self) -> None:
        """Открывает раздел «Настройки»: база данных и префиксы номеров."""
        self.show_section(self.settings_tab)
        self.settings_tab.refresh()

    def _on_database_change_requested(self, path: str) -> None:
        """Смена файла БД из настроек: сохраняет путь и перезапускает окно."""
        answer = QMessageBox.question(
            self,
            "Смена базы данных",
            f"Открыть базу\n{path}\nи перезапустить приложение?",
        )
        if answer != QMessageBox.Yes:
            return
        self.config.set("database", "path", path)
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(
                self, "Смена базы", f"Не удалось сохранить настройку:\n{exc}"
            )
            return
        self._restart_with_database(Path(path))

    def _restart_with_database(self, path: Path) -> None:
        """Запускает новый экземпляр с другой БД и закрывает текущее окно."""
        if getattr(sys, "frozen", False):
            program = sys.executable
            arguments = ["--db", str(path)]
        else:
            program = sys.executable
            arguments = [str(app_dir() / "main.py"), "--db", str(path)]

        started = QProcess.startDetached(program, arguments, str(app_dir()))
        if not started:
            logger.error("Не удалось запустить приложение с БД %s", path)
            QMessageBox.warning(
                self,
                "Смена базы",
                "Не удалось перезапустить приложение.\n"
                "Закройте его и запустите снова: путь уже сохранён.",
            )
            return
        logger.info("Приложение перезапускается с БД %s", path)
        self.close()

    # ------------------------------------------------------------------ #
    #  Тема
    # ------------------------------------------------------------------ #
    def apply_theme(self, name: str) -> None:
        """Применяет тему и сохраняет выбор."""
        theme = style.apply_theme(QApplication.instance(), name)
        for action_name, action in self.theme_actions.items():
            action.setChecked(action_name == theme)
        self.settings.setValue("ui/theme", theme)
        self.config.set("ui", "theme", theme)
        try:
            self.config.save()
        except OSError as exc:  # pragma: no cover - права доступа
            logger.warning("Не удалось сохранить тему в config.json: %s", exc)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh_all(self) -> None:
        """Перечитывает все разделы."""
        for tab in self.entity_tabs:
            tab.refresh()
        self.assignments_tab.refresh()
        self.links_tab.refresh()
        self.statuses_tab.refresh()
        self.audit_tab.refresh()
        self.quality_tab.refresh()
        self.cartridges_tab.refresh()
        for tab in self.dictionary_tabs:
            tab.refresh()
        self.inventory_tab.refresh()
        self.reports_tab.refresh()
        self.settings_tab.refresh()
        self.refresh_counts()
        self.status.flash("Данные обновлены")

    def refresh_counts(self) -> None:
        """Обновляет счётчики в статус-баре."""
        if not hasattr(self, "status"):
            return  # окно ещё строится: строка состояния появится позже
        try:
            self.status.set_counts(self.services.database.stats())
        except Exception as exc:  # noqa: BLE001 - статус не должен падать
            logger.warning("Не удалось прочитать статистику: %s", exc)

    def _on_records_changed(self) -> None:
        """После изменения данных: пересчёт и обновление журнала."""
        self.refresh_counts()
        self.audit_tab.refresh()
        if hasattr(self, "quality_tab"):
            self.quality_tab.refresh()

    def _on_values_changed(self) -> None:
        """Переименование в справочнике значений: обновляем разделы."""
        for tab in self.entity_tabs:
            tab.refresh()
        self.quality_tab.refresh()
        self.status.flash("Значения обновлены")

    def _on_statuses_changed(self) -> None:
        """Справочник статусов изменён: обновляем списки и подписи."""
        for tab in self.entity_tabs:
            tab.refresh()
        self.status.flash("Справочник статусов обновлён")

    def open_record(self, entity: str, key: str) -> None:
        """Открывает карточку объекта из поиска."""
        if entity in ("placements", "links"):
            self.show_section(self.links_tab)
            self.links_tab.refresh()
            return
        if entity == "assignments":
            self.show_section(self.assignments_tab)
            self.assignments_tab.refresh()
            return

        mapping = {
            "workplaces": self.workplaces_tab,
            "users": self.users_tab,
            "computers": self.computers_tab,
            "laptops": self.laptops_tab,
            "printers": self.printers_tab,
            "monitors": self.monitors_tab,
            "phones": self.phones_tab,
        }
        tab = mapping.get(entity)
        if tab is None:
            return
        self.show_section(tab)
        tab.refresh()
        tab.open_card(key)

    # ------------------------------------------------------------------ #
    #  Роль пользователя
    # ------------------------------------------------------------------ #
    def open_access(self) -> None:
        """Учётные записи, роли и пароли: данные берутся из базы."""
        AccessDialog(self.services, self).exec_()
        self.status.set_user(self.services.user)

    def open_web_server(self) -> None:
        """Запуск и остановка веб-версии кнопкой (только администратор)."""
        if not self.services.can_admin:
            QMessageBox.information(
                self, "Веб-сервер",
                "Запускать и останавливать веб-версию может только "
                "администратор.",
            )
            return
        WebServerDialog(self.services, self).exec_()
        self.apply_roles()

    def apply_roles(self) -> None:
        """Скрывает действия, недоступные текущей роли."""
        editable = bool(getattr(self.services, "can_edit", True))
        admin = bool(getattr(self.services, "can_admin", True))
        for tab in self.entity_tabs:
            apply = getattr(tab, "apply_role", None)
            if callable(apply):
                apply()
        if hasattr(self, "import_action"):
            self.import_action.setEnabled(editable)
        if hasattr(self, "transfer_action"):
            self.transfer_action.setEnabled(editable)
        inventory_role = getattr(self.inventory_tab, "apply_role", None)
        if callable(inventory_role):
            inventory_role()
        software_role = getattr(self.software_tab, "apply_role", None)
        if callable(software_role):
            software_role()
        for widget in (
            self.statuses_tab,
            self.cartridges_tab,
            *self.dictionary_tabs,
            self.settings_tab,
        ):
            index = self.stack.indexOf(widget)
            item = self._nav_items.get(index)
            if item is not None:
                item.setDisabled(not admin)
        self.status.flash(
            f"Роль: {self.services.role}. Правка записей: {'да' if editable else 'нет'}."
        )

    # ------------------------------------------------------------------ #
    #  Сканирование и передача дел
    # ------------------------------------------------------------------ #
    def focus_scan(self) -> None:
        """Ctrl+L: поле сканера на вкладке «Поиск»."""
        self.show_section(self.search_tab)
        self.search_tab.focus_scan()

    def open_transfer(self) -> None:
        """Увольнение и перевод сотрудника."""
        if not getattr(self.services, "can_edit", True):
            QMessageBox.information(self, "Доступ", "Роль не даёт права на правку.")
            return
        from ui.dialogs.transfer_dialog import TransferDialog

        dialog = TransferDialog(self.services, "", self)
        dialog.exec_()
        self.refresh_all()

    def _focus_search(self) -> None:
        """Ctrl+F: фокус на фильтре текущего раздела."""
        section = self.current_section()
        focus = getattr(section, "focus_search", None)
        if callable(focus):
            focus()
            return
        search = getattr(section, "search", None)
        if search is not None:
            search.setFocus()
            search.selectAll()
            return
        self.show_section(self.search_tab)
        self.search_tab.focus_search()

    def open_import(self) -> None:
        """Импорт из CSV, Excel или ODS. Раздел — тот, что открыт слева."""
        current = self.current_section()
        entity = getattr(current, "ENTITY", None)
        dialog = ImportDialog(self.services, self.config, entity=entity, parent=self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh_all()
            for tab in self.entity_tabs:
                if getattr(tab, "ENTITY", None) == entity:
                    self.show_section(tab)
                    break

    def export_all_excel(self) -> None:
        """Вся база в одну книгу Excel: лист на раздел."""
        from PyQt5.QtWidgets import QFileDialog

        folder = self.config.export_dir
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Экспорт всей базы в Excel",
            str(folder / default_name("cmdb_all", "xlsx")),
            "Excel (*.xlsx)",
        )
        if not path:
            return
        sheets: list[tuple[str, list[tuple[str, str]], list[dict]]] = []
        for entity, fields in FIELDS.items():
            service = self.services.entity_service(entity)
            columns = [(field.name, field.label) for field in fields]
            try:
                rows = service.list_current("", "", None)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Экспорт", f"Раздел {entity} не прочитан: {exc}")
                return
            sheets.append((ENTITY_LABELS_PLURAL.get(entity, entity), columns, rows))
        try:
            total = export_workbook(Path(path), sheets)
        except ExportUnavailable as exc:
            QMessageBox.warning(self, "Экспорт", str(exc))
            return
        except OSError as exc:
            QMessageBox.warning(self, "Экспорт", f"Не удалось записать файл:\n{exc}")
            return
        QMessageBox.information(self, "Экспорт", f"Готово. Строк: {total}. Файл: {path}")

    def restore_from_backup(self) -> None:
        """Восстановление БД из выбранной копии: копия становится текущей БД.

        Файл копии копируется рядом с делом: текущая БД сначала сохраняется
        как копия с меткой времени, чтобы восстановление можно было отменить.
        """
        from PyQt5.QtWidgets import QFileDialog
        import shutil

        start = str(self.config.backup_dir)
        chosen, _filter = QFileDialog.getOpenFileName(
            self,
            "Восстановить базу из копии",
            start,
            "Резервные копии (*.db);;Все файлы (*)",
        )
        if not chosen:
            return
        source = Path(chosen).resolve()
        target = Path(self.services.database.path).resolve()
        if source == target:
            QMessageBox.information(self, "Восстановление", "Эта база уже открыта.")
            return
        if QMessageBox.question(
            self,
            "Восстановить базу",
            f"Заменить текущую базу копией\n{source.name}?\n\n"
            "Текущая база сначала сохранится как копия. Приложение перезапустится.",
        ) != QMessageBox.Yes:
            return
        try:
            if target.exists():
                keep = self.config.backup_dir
                keep.mkdir(parents=True, exist_ok=True)
                stamp = default_name("before_restore", "db")
                shutil.copy2(target, keep / stamp)
            shutil.copy2(source, target)
        except OSError as exc:
            QMessageBox.warning(self, "Восстановление", f"Не удалось восстановить:\n{exc}")
            return
        self._restart_with_database(target)

    def _export_current(self) -> None:
        """Экспорт в CSV текущего раздела."""
        exporter = getattr(self.current_section(), "export_csv", None)
        if callable(exporter):
            exporter()
        else:
            QMessageBox.information(
                self, "Экспорт", "Для этого раздела экспорт не предусмотрен."
            )

    # ------------------------------------------------------------------ #
    #  Проверки и справка
    # ------------------------------------------------------------------ #
    def run_consistency_check(self) -> None:
        """Проверка целостности данных и вывод отчёта."""
        try:
            summary = self.services.consistency.summary()
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка проверки согласованности")
            QMessageBox.critical(self, "Проверка", f"Не удалось выполнить: {exc}")
            return
        box = QMessageBox(self)
        box.setWindowTitle("Проверка согласованности")
        box.setIcon(QMessageBox.Information)
        box.setText("Результат проверки данных")
        box.setDetailedText(summary)
        box.exec_()

    def show_help(self) -> None:
        """Справка: руководство и сведения о разработчике (F1)."""
        HelpDialog(self).exec_()

    # ------------------------------------------------------------------ #
    #  Завершение
    # ------------------------------------------------------------------ #
    def closeEvent(self, event) -> None:  # noqa: N802 - имя из Qt
        """Сохраняет геометрию окна и снимает отметку работы."""
        self.settings.setValue("window/geometry", self.saveGeometry())
        try:
            self.services.sessions.stop()
        except Exception:  # noqa: BLE001 - закрытие не должно падать
            logger.warning("Не удалось снять отметку работы", exc_info=True)
        super().closeEvent(event)
