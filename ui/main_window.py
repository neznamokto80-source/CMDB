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
from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import QProcess, QSettings, QTimer, QUrl, Qt
from PyQt5.QtGui import QDesktopServices, QKeySequence
from PyQt5.QtWidgets import (
    QAction,
    QActionGroup,
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui.version import app_title
from services import AppServices
from ui import style
from ui.design import icons as design_icons
from ui.design import theme as design_theme
from ui.dialogs.access_dialog import AccessDialog
from ui.dialogs.twofa_dialog import TwoFactorDialog
from ui.dialogs.database_dialog import DatabaseDialog
from ui.dialogs.help_dialog import HelpDialog
from ui.dialogs.import_dialog import ImportDialog
from ui.dialogs.reminder_dialog import ReminderDialog
from ui.dialogs.web_server_dialog import WebServerDialog
from ui.tabs.assignments_tab import AssignmentsTab
from ui.tabs.audit_tab import AuditTab
from ui.tabs.cartridges_tab import CartridgesTab
from ui.tabs.cartridge_movement_tab import CartridgeMovementTab
from ui.tabs.computers_tab import ComputersTab
from ui.tabs.dictionary_tab import DictionaryTab
from ui.tabs.drafts_tab import DraftsTab
from ui.tabs.laptops_tab import LaptopsTab
from ui.tabs.inventory_tab import InventoryTab
from ui.tabs.links_tab import LinksTab
from ui.tabs.models_tab import ModelsTab
from ui.tabs.monitors_tab import MonitorsTab
from ui.tabs.overview_tab import OverviewTab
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
from ui.themes import THEMES
from ui.widgets.sidebar import Sidebar
from ui.widgets.status_bar import AppStatusBar
from ui.widgets.topbar import TopBar
from db.attrs import ATTRS, DICT_MENU_CODES, DICT_TITLES
from repositories.audit import record_settings_change
from utils.access import ROLE_LABELS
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

        theme_name = str(self.settings.value("ui/theme", config.theme))
        self.apply_theme(theme_name)

        geometry = self.settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)

        collapsed = self.settings.value("ui/sidebar_collapsed", False)
        if isinstance(collapsed, str):
            collapsed = collapsed.strip().lower() in ("true", "1", "yes", "да")
        self.set_sidebar_collapsed(bool(collapsed))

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
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Верхняя панель: логотип, глобальный поиск, пользователь, тема.
        self.topbar = TopBar(self.services, central)
        self.global_search = self.topbar.search
        self.theme_button = self.topbar.theme_button
        self.sidebar_toggle = self.topbar.toggle_button
        self.topbar.sidebarToggleRequested.connect(self.toggle_sidebar)
        self.topbar.themeToggleRequested.connect(self.toggle_theme)
        self.topbar.searchRequested.connect(self._global_search_requested)
        self.topbar.openRequested.connect(self.open_record)
        self.topbar.refreshRequested.connect(self.refresh_all)
        root.addWidget(self.topbar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root.addLayout(body, 1)

        # Боковая навигация: дерево разделов с иконками и сворачиванием.
        side_container = QWidget(central)
        side_layout = QVBoxLayout(side_container)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(0)
        self.nav = Sidebar(side_container)
        #: Номер страницы стека → пункт меню.
        self._nav_items: dict[int, QTreeWidgetItem] = {}
        side_layout.addWidget(self.nav, 1)
        self.conn_box = self._build_connection_panel()
        side_layout.addWidget(self.conn_box)
        body.addWidget(side_container)

        self.stack = QStackedWidget(central)
        body.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.overview_tab = OverviewTab(self.services, self.config, self)
        self.drafts_tab = DraftsTab(self.services, self.config, self)
        self.workplaces_tab = WorkplacesTab(self.services, self.config, self)
        self.users_tab = UsersTab(self.services, self.config, self)
        self.computers_tab = ComputersTab(self.services, self.config, self)
        self.laptops_tab = LaptopsTab(self.services, self.config, self)
        self.printers_tab = PrintersTab(self.services, self.config, self)
        self.monitors_tab = MonitorsTab(self.services, self.config, self)
        self.phones_tab = PhonesTab(self.services, self.config, self)
        self.assignments_tab = AssignmentsTab(self.services, self.config, self)
        self.links_tab = LinksTab(self.services, self.config, self)
        from ui.tabs.org_tab import OrgTab
        self.org_tab = OrgTab(self.services, self.config, self)
        self.search_tab = SearchTab(self.services, self, embedded=True)
        self.search_tab.set_global_search(self.global_search)
        self.global_search.edit.textChanged.connect(self._sync_global_search)
        self.statuses_tab = StatusesTab(self.services, self.config, self)
        self.audit_tab = AuditTab(self.services, self.config, self)
        self.quality_tab = QualityTab(self.services, self.config, self)
        self.cartridges_tab = CartridgesTab(self.services, self.config, self)
        self.cartridge_movement_tab = CartridgeMovementTab(self.services, self)
        # Справочник моделей техники — свой раздел со своими полями.
        self.models_tab = ModelsTab(self.services, self.config, self)
        # Свой раздел-справочник для значений, которые не правятся в
        # карточках пользователей и техники (помещения, ОС…).
        self.dictionary_tabs = [
            DictionaryTab(self.services, code, self.config, self)
            for code in DICT_MENU_CODES
            if code != "model"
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

        def add_item(title: str, widget: QWidget,
                     parent: QTreeWidgetItem | None = None,
                     icon_name: str = "book"):
            """Добавляет пункт меню и ставит раздел в стек."""
            if parent is None:
                item = self.nav.add_section(title, icon_name)
            else:
                item = self.nav.add_section(title, icon_name, parent)
            item.setData(0, Qt.UserRole, self.stack.count())
            self.stack.addWidget(widget)
            self._nav_items[self.stack.count() - 1] = item
            return item

        def add_group(title: str, icon_name: str = ""):
            """Добавляет группу меню, которая раскрывается, но не открывает страницу."""
            item = self.nav.add_section(title, icon_name)
            item.setFlags(Qt.ItemIsEnabled)
            return item

        # Порядок разделов — по ТЗ; существующие разделы сохранены.
        add_item("Обзор", self.overview_tab, icon_name="layout-dashboard")
        add_item("Поиск", self.search_tab, icon_name="search")
        add_item("Черновики", self.drafts_tab, icon_name="file-text")
        # «Компьютеры» — только группа, внутри «ПК» и «Ноутбуки».
        computers_item = add_group("Компьютеры", "monitor")
        add_item("ПК", self.computers_tab, computers_item, "monitor")
        add_item("Ноутбуки", self.laptops_tab, computers_item, "laptop")
        computers_item.setExpanded(False)

        equipment_group = add_group("Оборудование", "printer")
        add_item("Принтеры", self.printers_tab, equipment_group, "printer")
        add_item("Мониторы", self.monitors_tab, equipment_group, "monitor")
        add_item("Телефоны", self.phones_tab, equipment_group, "phone")
        equipment_group.setExpanded(True)

        workplaces_item = add_item(
            "Рабочие места", self.workplaces_tab, icon_name="armchair"
        )
        add_item("Размещение", self.links_tab, workplaces_item, "link")
        add_item("Выдача", self.assignments_tab, workplaces_item, "user-check")
        workplaces_item.setExpanded(False)

        add_item("Пользователи", self.users_tab, icon_name="users")
        add_item("Программы и лицензии", self.software_tab, icon_name="package")
        add_item("Инвентаризация", self.inventory_tab, icon_name="clipboard-check")
        add_item("История изменений", self.audit_tab, icon_name="history")
        add_item("Отчёты", self.reports_tab, icon_name="file-text")
        add_item("Качество данных", self.quality_tab, icon_name="shield-check")

        # Все справочники — в один раскрывающийся пункт.
        dictionaries_group = add_group("Справочники", "book-open")
        add_item("Подразделения и локации", self.org_tab, dictionaries_group, "globe")
        add_item("Картриджи", self.cartridges_tab, dictionaries_group, "package")
        add_item(
            "Движение картриджей", self.cartridge_movement_tab,
            dictionaries_group, "package",
        )
        add_item("Модели", self.models_tab, dictionaries_group, "book")
        # Статусы — сразу под Моделями.
        add_item("Статусы", self.statuses_tab, dictionaries_group, "tag")
        for tab in self.dictionary_tabs:
            title = DICT_TITLES.get(tab.code, ATTRS.get(tab.code, tab.code))
            add_item(title, tab, dictionaries_group, "book")
        dictionaries_group.setExpanded(True)

        add_item("Настройки", self.settings_tab, icon_name="settings")

        self.nav.currentItemChanged.connect(self._on_section_changed)
        self.nav.itemClicked.connect(self._on_nav_clicked)
        # Стартовая страница — «Обзор».
        self.show_section(self.overview_tab)

        for tab in self.entity_tabs + (self.assignments_tab, self.links_tab):
            tab.recordsChanged.connect(self._on_records_changed)

        self.overview_tab.openRequested.connect(self.open_record)
        self.overview_tab.quickActionRequested.connect(self._run_quick_action)
        if hasattr(self.overview_tab, "sectionRequested"):
            self.overview_tab.sectionRequested.connect(self._open_overview_section)
        self.drafts_tab.openRequested.connect(self.open_record)
        self.drafts_tab.recordsChanged.connect(self._on_records_changed)
        self.audit_tab.openRequested.connect(self.open_record)

        # Правка справочника меняет подписи и списки статусов во всех разделах.
        self.statuses_tab.recordsChanged.connect(self._on_statuses_changed)

        self.search_tab.openRequested.connect(self.open_record)
        self.quality_tab.openRequested.connect(self.open_record)
        self.cartridges_tab.recordsChanged.connect(self._on_values_changed)
        self.cartridge_movement_tab.recordsChanged.connect(self._on_records_changed)
        self.models_tab.recordsChanged.connect(self._on_values_changed)
        for tab in self.dictionary_tabs:
            tab.recordsChanged.connect(self._on_values_changed)

    def _build_connection_panel(self) -> QWidget:
        """Карточка подключения в левом нижнем углу: база и синхронизация."""
        box = QWidget(self)
        box.setObjectName("conn_box")
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(10, 8, 10, 10)
        box_layout.setSpacing(0)

        panel = QFrame(box)
        panel.setObjectName("conn_panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)

        db_row = QHBoxLayout()
        db_row.setSpacing(8)
        self.conn_dot = QLabel(panel)
        self.conn_dot.setObjectName("conn_dot")
        self.conn_dot.setFixedSize(10, 10)
        db_row.addWidget(self.conn_dot, 0, Qt.AlignTop)
        db_text = QVBoxLayout()
        db_text.setSpacing(1)
        db_caption = QLabel("База данных", panel)
        db_caption.setObjectName("conn_caption")
        self.conn_db_value = QLabel("Подключено", panel)
        self.conn_db_value.setObjectName("conn_value")
        db_text.addWidget(db_caption)
        db_text.addWidget(self.conn_db_value)
        db_row.addLayout(db_text, 1)
        layout.addLayout(db_row)

        sync_row = QHBoxLayout()
        sync_row.setSpacing(8)
        self.conn_sync_icon = QLabel(panel)
        self.conn_sync_icon.setFixedSize(16, 16)
        self.conn_sync_icon.setPixmap(design_icons.icon_pixmap("refresh-cw", 16))
        sync_row.addWidget(self.conn_sync_icon, 0, Qt.AlignTop)
        sync_text = QVBoxLayout()
        sync_text.setSpacing(1)
        sync_caption = QLabel("Синхронизация", panel)
        sync_caption.setObjectName("conn_caption")
        self.conn_sync_value = QLabel("Сегодня, —", panel)
        self.conn_sync_value.setObjectName("conn_value")
        sync_text.addWidget(sync_caption)
        sync_text.addWidget(self.conn_sync_value)
        sync_row.addLayout(sync_text, 1)
        layout.addLayout(sync_row)
        box_layout.addWidget(panel)
        return box

    def _update_connection_panel(self) -> None:
        """Показывает время последнего обновления данных."""
        if hasattr(self, "conn_sync_value"):
            moment = datetime.now().strftime("%H:%M")
            self.conn_sync_value.setText(f"Сегодня, {moment}")
        if hasattr(self, "conn_db_value"):
            self.conn_db_value.setToolTip(str(self.services.database.path))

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

        twofa_action = QAction("Двухфакторная аутентификация…", self)
        twofa_action.triggered.connect(self.open_twofa)
        file_menu.addAction(twofa_action)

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

        databases_action = QAction("PostgreSQL и миграции", self)
        databases_action.triggered.connect(self.open_databases_doc)
        help_menu.addAction(databases_action)

        log_action = QAction("Открыть журнал", self)
        log_action.triggered.connect(lambda: open_log(self))
        help_menu.addAction(log_action)

    def _build_status_bar(self) -> None:
        self.status = AppStatusBar(self, services=self.services)
        self.setStatusBar(self.status)
        self.status.set_database(
            self.services.database.path, self.services.database.schema_version(),
            self.services.can_admin,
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
        self.topbar.add_action(self.web_button)
        self._update_topbar_user()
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
            return  # нажата группа «Справочники» или «Оборудование»
        self.stack.setCurrentIndex(int(index))
        widget = self.stack.currentWidget()
        if widget is getattr(self, "overview_tab", None):
            self.overview_tab.refresh()
        self.refresh_counts()

    def _on_nav_clicked(self, item: QTreeWidgetItem, column: int = 0) -> None:
        """Клик по группе раскрывает и сворачивает её, пункт с детьми — раскрывает."""
        if item.childCount():
            if item.data(0, Qt.UserRole) is None:
                item.setExpanded(not item.isExpanded())
            else:
                item.setExpanded(True)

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
    #  Верхняя панель и сворачивание меню
    # ------------------------------------------------------------------ #
    def _update_topbar_user(self) -> None:
        """Показывает в верхней панели текущего пользователя и его роль."""
        if not hasattr(self, "topbar"):
            return
        role = str(getattr(self.services, "role", "") or "")
        role_label = ROLE_LABELS.get(role, role)
        self.topbar.set_user(str(self.services.user), role_label)

    def set_sidebar_collapsed(self, collapsed: bool) -> None:
        """Сворачивает или разворачивает боковое меню."""
        collapsed = bool(collapsed)
        self.nav.set_collapsed(collapsed)
        if hasattr(self, "topbar"):
            self.topbar.set_sidebar_collapsed(collapsed)
        if hasattr(self, "conn_box"):
            self.conn_box.setVisible(not collapsed)

    def toggle_sidebar(self) -> None:
        """Кнопка в верхней панели: свернуть или развернуть меню."""
        collapsed = not self.nav.is_collapsed()
        self.set_sidebar_collapsed(collapsed)
        self.settings.setValue("ui/sidebar_collapsed", collapsed)

    def _global_search_requested(self, text: str) -> None:
        """Enter в глобальном поиске: открыть раздел поиска с запросом."""
        query = str(text or "").strip()
        if not query:
            return
        self.show_section(self.search_tab)
        self.search_tab.set_query(query)
        self.search_tab.run_search()

    def _sync_global_search(self, text: str) -> None:
        """Ввод в едином поле поиска обновляет и результаты вкладки «Поиск»."""
        if self.current_section() is not self.search_tab:
            return
        self.search_tab.set_query(text, schedule=True)

    def _run_quick_action(self, action: str) -> None:
        """Быстрые действия обзора открывают существующие формы добавления."""
        mapping = {
            "add_computer": self.computers_tab,
            "add_laptop": self.laptops_tab,
            "add_printer": self.printers_tab,
            "add_monitor": self.monitors_tab,
            "add_phone": self.phones_tab,
            "add_user": self.users_tab,
            "add_workplace": self.workplaces_tab,
        }
        tab = mapping.get(str(action))
        if tab is None:
            return
        self.show_section(tab)
        tab.open_create()

    def _open_overview_section(self, name: str) -> None:
        """Открывает раздел по имени из обзора (совместимость с 3.12)."""
        mapping = {
            "computers": self.computers_tab,
            "laptops": self.laptops_tab,
            "printers": self.printers_tab,
            "monitors": self.monitors_tab,
            "phones": self.phones_tab,
            "workplaces": self.workplaces_tab,
            "users": self.users_tab,
            "audit": self.audit_tab,
            "quality": self.quality_tab,
            "reports": self.reports_tab,
            "drafts": self.drafts_tab,
            "inventory": self.inventory_tab,
            "software": self.software_tab,
            "search": self.search_tab,
            "settings": self.settings_tab,
            "overview": self.overview_tab,
        }
        tab = mapping.get(str(name or "").strip().lower())
        if tab is None:
            return
        self.show_section(tab)
        refresh = getattr(tab, "refresh", None)
        if callable(refresh):
            refresh()

    def _quick_add(self, entity: str) -> None:
        """Совместимость с обзором 3.12: открыть форму добавления."""
        mapping = {
            "workplaces": self.workplaces_tab,
            "users": self.users_tab,
            "computers": self.computers_tab,
            "laptops": self.laptops_tab,
            "printers": self.printers_tab,
            "monitors": self.monitors_tab,
            "phones": self.phones_tab,
        }
        tab = mapping.get(str(entity or "").strip().lower())
        if tab is None:
            return
        self.show_section(tab)
        tab.open_create()

    # ------------------------------------------------------------------ #
    #  Смена базы данных
    # ------------------------------------------------------------------ #
    def open_database_dialog(self) -> None:
        """Диалог смены БД: SQLite или внешняя СУБД."""
        dialog = DatabaseDialog(self.config, self)
        if dialog.exec_() != QDialog.Accepted:
            return
        record_settings_change(
            self.services.database, self.services.user, dialog.changed_fields
        )
        if dialog.selected_engine() == "sqlite":
            target = dialog.selected_path()
            logger.info("Пользователь выбрал другую БД: %s", target)
            self._restart_with_database(target)
            return
        logger.info("Пользователь выбрал внешнюю СУБД: %s", self.config.db_target)
        self._restart_with_current_config()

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

    def _restart_with_database(self, path: Path | None = None) -> None:
        """Запускает новый экземпляр с другой БД и закрывает текущее окно."""
        if getattr(sys, "frozen", False):
            program = sys.executable
            arguments = ["--db", str(path)] if path is not None else []
        else:
            program = sys.executable
            arguments = [str(app_dir() / "main.py")]
            if path is not None:
                arguments += ["--db", str(path)]
        self._start_restarted(program, arguments, f"БД {path}")

    def _restart_with_current_config(self) -> None:
        """Перезапуск с настройками подключения из config.json."""
        if getattr(sys, "frozen", False):
            program = sys.executable
            arguments: list[str] = []
        else:
            program = sys.executable
            arguments = [str(app_dir() / "main.py")]
        self._start_restarted(program, arguments, self.config.db_target)

    def _start_restarted(self, program: str, arguments: list[str],
                         target: str) -> None:
        """Запускает новый экземпляр и закрывает текущее окно."""
        started = QProcess.startDetached(program, arguments, str(app_dir()))
        if not started:
            logger.error("Не удалось запустить приложение с БД %s", target)
            QMessageBox.warning(
                self,
                "Смена базы",
                "Не удалось перезапустить приложение.\n"
                "Закройте его и запустите снова: настройки уже сохранены.",
            )
            return
        logger.info("Приложение перезапускается с БД %s", target)
        self.close()

    # ------------------------------------------------------------------ #
    #  Тема
    # ------------------------------------------------------------------ #
    def apply_theme(self, name: str) -> None:
        """Применяет тему и сохраняет выбор."""
        theme_name = style.apply_theme(QApplication.instance(), name)
        for action_name, action in self.theme_actions.items():
            action.setChecked(action_name == theme_name)
        if hasattr(self, "topbar"):
            self.topbar.set_theme(design_theme.current_theme_id())
        if hasattr(self, "nav"):
            self.nav.update_icons()
        self.settings.setValue("ui/theme", theme_name)
        self.config.set("ui", "theme", theme_name)
        try:
            self.config.save()
        except OSError as exc:  # pragma: no cover - права доступа
            logger.warning("Не удалось сохранить тему в config.json: %s", exc)

    def toggle_theme(self) -> None:
        """Кнопка в верхней панели: переключение светлой и тёмной темы."""
        current = design_theme.current_theme_id()
        self.apply_theme("light" if current == "dark" else "dark")

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh_all(self) -> None:
        """Перечитывает все разделы."""
        for tab in self.entity_tabs:
            tab.refresh()
        if hasattr(self, "overview_tab"):
            self.overview_tab.refresh()
        if hasattr(self, "drafts_tab"):
            self.drafts_tab.refresh()
        self.assignments_tab.refresh()
        self.links_tab.refresh()
        self.statuses_tab.refresh()
        self.audit_tab.refresh()
        self.quality_tab.refresh()
        self.cartridges_tab.refresh()
        self.cartridge_movement_tab.refresh()
        self.models_tab.refresh()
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
        self._update_connection_panel()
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
        if hasattr(self, "overview_tab"):
            self.overview_tab.refresh()
        if hasattr(self, "drafts_tab"):
            self.drafts_tab.refresh()
        if hasattr(self, "cartridges_tab"):
            self.cartridges_tab.refresh()
        if hasattr(self, "cartridge_movement_tab"):
            self.cartridge_movement_tab.refresh()

    def _on_values_changed(self) -> None:
        """Переименование в справочнике значений: обновляем разделы."""
        for tab in self.entity_tabs:
            tab.refresh()
        self.quality_tab.refresh()
        if hasattr(self, "overview_tab"):
            self.overview_tab.refresh()
        if hasattr(self, "cartridge_movement_tab"):
            self.cartridge_movement_tab.refresh()
        self.status.flash("Значения обновлены")

    def _on_statuses_changed(self) -> None:
        """Справочник статусов изменён: обновляем списки и подписи."""
        for tab in self.entity_tabs:
            tab.refresh()
        if hasattr(self, "overview_tab"):
            self.overview_tab.refresh()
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
        self._update_topbar_user()
        self.apply_roles()

    def open_twofa(self) -> None:
        """Включение, перевыпуск и выключение 2FA своей учётной записи."""
        TwoFactorDialog(self.services, self.services.user, self).exec_()

    def open_web_server(self) -> None:
        """Запуск и остановка веб-версии кнопкой (только администратор)."""
        if not self.services.can_admin:
            return
        WebServerDialog(self.services, self).exec_()
        self.apply_roles()

    def apply_roles(self) -> None:
        """Скрывает действия, недоступные текущей роли."""
        editable = bool(getattr(self.services, "can_edit", True))
        admin = bool(getattr(self.services, "can_admin", True))
        if hasattr(self, "web_action"):
            self.web_action.setVisible(admin)
        if hasattr(self, "web_button"):
            self.web_button.setVisible(admin)
        settings_role = getattr(self.settings_tab, "apply_role", None)
        if callable(settings_role):
            settings_role()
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
        overview_role = getattr(self.overview_tab, "apply_role", None)
        if callable(overview_role):
            overview_role()
        drafts_role = getattr(self.drafts_tab, "apply_role", None)
        if callable(drafts_role):
            drafts_role()
        movement_role = getattr(self.cartridge_movement_tab, "apply_role", None)
        if callable(movement_role):
            movement_role()
        if hasattr(self.overview_tab, "add_button"):
            self.overview_tab.add_button.setEnabled(editable)
        self._update_topbar_user()
        role_apply = getattr(self.models_tab, "apply_role", None)
        if callable(role_apply):
            role_apply()
        for widget in (
            self.models_tab,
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
        HelpDialog(self, self.services).exec_()

    def open_databases_doc(self) -> None:
        """Открывает docs/DATABASES.md: PostgreSQL, миграции, перенос."""
        path = app_dir() / "docs" / "DATABASES.md"
        if not path.exists():
            QMessageBox.information(
                self, "PostgreSQL и миграции",
                f"Файл не найден:\n{path}",
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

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
