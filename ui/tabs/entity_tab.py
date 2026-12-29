"""
Универсальная вкладка сущности.

Один каркас на четыре таблицы: поиск, фильтр статуса, кнопки действий,
QTableView с прокси-моделью для сортировки, экспорт CSV/Excel. Наследник
задаёт только ENTITY, модель и класс диалога — так поведение всех вкладок
одинаково и правится в одном месте.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)
from PyQt5.QtCore import QSortFilterProxyModel

from services import AppServices
from ui.dialogs.bulk_action_dialog import BulkActionDialog
from ui.dialogs.bulk_edit_dialog import BulkEditDialog
from ui.dialogs.card_dialog import CardDialog
from ui.dialogs.column_settings_dialog import ColumnSettingsDialog
from ui.dialogs.history_dialog import HistoryDialog
from ui.dialogs.import_dialog import ImportDialog
from ui.dialogs.state_at_date_dialog import StateAtDateDialog
from ui.dialogs.transfer_dialog import TransferDialog
from ui.models.base import DictTableModel
from ui.widgets.field_options import field_values
from ui.widgets.filter_panel import FilterPanel
from ui.widgets.search_widget import SearchLineEdit
from ui.design.widgets import (
    Card,
    EmptyState,
    FlowLayout,
    PageHeader,
    make_button,
)
from ui.widgets.status_delegate import StatusChipDelegate
from utils.column_settings import (
    apply_column_settings,
    load_column_settings,
    reset_column_settings as reset_columns_setting,
    save_column_settings,
)
from utils.documents import build_record_document, write_document
from utils.errors import CmdbError
from utils.export import (
    ExportUnavailable,
    default_name,
    export_csv,
    export_excel,
)
from utils.fields import (
    ENTITY_EQUIPMENT_TYPE,
    ENTITY_KEYS,
    ENTITY_LABELS,
    ENTITY_LABELS_PLURAL,
    FIELDS,
    entity_status_scope,
    status_options,
)
from utils.labels import label_url, write_labels
from utils.paths import app_dir
from utils.timeutil import to_local_text
from utils.validators import STATUS_LABELS
from ui.tablefit import fit_columns


class EntityTab(QWidget):
    """Список актуальных записей сущности с полным набором действий."""

    ENTITY = ""
    #: Класс диалога формы (задаётся наследником).
    dialog_class = None

    #: Сигнал «данные изменились» — главное окно обновляет счётчики.
    recordsChanged = pyqtSignal()

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.service = services.entity_service(self.ENTITY)
        self.fields = FIELDS[self.ENTITY]
        self.key_field = ENTITY_KEYS[self.ENTITY]
        self.model: DictTableModel = self.create_model()
        self.proxy = QSortFilterProxyModel(self)
        # Своя настройка видимости и порядка столбцов у каждой вкладки.
        self._columns = [
            (column.attr, column.header) for column in self.model.COLUMNS
        ]
        self.column_settings = load_column_settings(
            self.config, self.ENTITY, self._columns
        )
        self._build_ui()
        # Условия прошлого поиска по этому разделу: они хранятся в базе.
        self._restore_filters()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def create_model(self) -> DictTableModel:
        """Модель таблицы — задаётся наследником."""
        raise NotImplementedError

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Заголовок раздела в едином стиле дизайн-системы.
        title = ENTITY_LABELS_PLURAL.get(self.ENTITY, self.ENTITY)
        self.page_header = PageHeader(title, "Актуальные записи раздела", self)
        root.addWidget(self.page_header)

        # Поиск и фильтры.
        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search = SearchLineEdit("Поиск по записям раздела…", parent=self)
        self.search.setMinimumWidth(280)
        self.search.searchTriggered.connect(lambda _text: self.refresh())
        search_row.addWidget(self.search, 1)
        root.addLayout(search_row)

        # Поиск по полям: своё выпадающее поле на каждое поле раздела.
        self.filters = FilterPanel(self.fields, self._filter_options)
        self.filters.filtersChanged.connect(self.refresh)
        self.filters.filtersChanged.connect(self._remember_filters)
        root.addWidget(self.filters)

        # Кнопки условий — в самом блоке фильтров, рядом с «Сбросить».
        self.save_filter_button = make_button("Сохранить условия", "secondary", parent=self)
        self.save_filter_button.clicked.connect(self.save_filter)
        self.filters_button = make_button("Мои условия", "secondary", parent=self)
        self.filters_button.setMenu(self._build_filters_menu())
        self.filters.add_action_button(self.save_filter_button)
        self.filters.add_action_button(self.filters_button)

        # Кнопки действий: переносятся по ширине текста.
        actions_container = QWidget(self)
        actions = FlowLayout(actions_container, margin=0, spacing=6)
        self.add_button = make_button("Добавить", "primary", parent=self)
        self.add_button.clicked.connect(self.open_create)

        self.import_button = make_button("Импорт", "secondary", parent=self)
        self.import_button.setToolTip("Загрузить записи из CSV или Excel")
        self.import_button.clicked.connect(self.open_import)

        self.card_button = make_button("Карточка", "primary", parent=self)
        self.card_button.clicked.connect(self.open_card)

        self.edit_button = make_button("Изменить", "secondary", parent=self)
        self.edit_button.clicked.connect(self.open_edit)

        self.delete_button = make_button("Удалить", "danger", parent=self)
        self.delete_button.clicked.connect(self.open_delete)

        self.history_button = make_button("История", "secondary", parent=self)
        self.history_button.clicked.connect(self.open_history)

        self.date_button = make_button("Состояние на дату", "secondary", parent=self)
        self.date_button.clicked.connect(self.open_at_date)

        # Заполнение пустых характеристик уже созданных устройств по
        # справочнику моделей.
        self.fill_models_button = None
        if self.ENTITY in ENTITY_EQUIPMENT_TYPE:
            self.fill_models_button = make_button(
                "Заполнить по моделям", "secondary", parent=self
            )
            self.fill_models_button.setToolTip(
                "Заполнить пустые диагональ, процессор, диск, дату производства "
                "и гарантию по справочнику моделей"
            )
            self.fill_models_button.clicked.connect(self.open_fill_models)

        # Массовые действия — одно меню вместо двух кнопок.
        self.bulk_button = make_button("Массовые", "secondary", parent=self)
        self.bulk_button.setToolTip("Действия сразу для нескольких записей")
        bulk_menu = QMenu(self.bulk_button)
        edit_many = bulk_menu.addAction("Изменить выбранные")
        edit_many.triggered.connect(self.open_bulk_edit)
        bulk_many = bulk_menu.addAction("Групповые операции")
        bulk_many.triggered.connect(self.open_bulk_action)
        self.bulk_button.setMenu(bulk_menu)
        self.bulk_action_button = self.bulk_button

        # Кнопка массового изменения появляется при выделении 2 и более записей.
        self.mass_edit_button = make_button("Массовое изменение", "primary", parent=self)
        self.mass_edit_button.setToolTip("Изменить одно поле у всех выделенных записей")
        self.mass_edit_button.clicked.connect(self.open_bulk_edit)
        self.mass_edit_button.setVisible(False)

        # Кнопка формирования акта по выделенным устройствам.
        self.act_button = make_button("Сформировать акт", "secondary", parent=self)
        self.act_button.setToolTip("Акт приёма-передачи для выделенных устройств")
        self.act_button.clicked.connect(self.open_act)
        self.act_button.setVisible(False)

        # Печать — одно меню вместо двух кнопок.
        self.doc_button = make_button("Печать", "secondary", parent=self)
        self.doc_button.setToolTip("Документ или наклейки")
        print_menu = QMenu(self.doc_button)
        doc_action = print_menu.addAction("Документ")
        doc_action.triggered.connect(self.print_record_document)
        labels_action = print_menu.addAction("Наклейки")
        labels_action.triggered.connect(self.print_labels)
        self.doc_button.setMenu(print_menu)
        self.labels_button = self.doc_button

        self.transfer_button = make_button("Передать дела", "secondary", parent=self)
        self.transfer_button.setToolTip(
            "Увольнение или перевод: техника, рабочие места и статус"
        )
        self.transfer_button.clicked.connect(self.open_transfer)
        self.transfer_button.setVisible(self.ENTITY == "users")

        self.create_accounts_button = make_button(
            "Создать учётные записи", "secondary", parent=self
        )
        self.create_accounts_button.setToolTip(
            "Создать учётные записи для выбранных пользователей CMDB"
        )
        self.create_accounts_button.clicked.connect(self.open_create_accounts)
        self.create_accounts_button.setVisible(self.ENTITY == "users")

        self.columns_button = make_button("Столбцы", "secondary", parent=self)
        self.columns_button.setToolTip(
            "Показать, скрыть и изменить порядок столбцов"
        )
        self.columns_button.clicked.connect(self.open_column_settings)

        self.export_button = make_button("Экспорт", "secondary", parent=self)
        self.export_button.setMenu(self._build_export_menu())

        # Один ряд: запись → история → массовые → печать и выгрузка.
        for button in (
            self.add_button,
            self.card_button,
            self.edit_button,
            self.delete_button,
            self.history_button,
            self.date_button,
            self.bulk_button,
            self.mass_edit_button,
            self.act_button,
            self.act_button,
            self.import_button,
            self.fill_models_button,
            self.doc_button,
            self.transfer_button,
            self.create_accounts_button,
            self.columns_button,
            self.export_button,
        ):
            if button is not None:
                actions.addWidget(button)
        root.addWidget(actions_container)

        # Таблица с сортировкой через прокси.
        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)
        self.view = QTableView(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.view.horizontalHeader().setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.horizontalHeader().customContextMenuRequested.connect(
            self._show_columns_menu
        )
        self.view.doubleClicked.connect(self._on_double_click)
        if self.view.selectionModel() is not None:
            self.view.selectionModel().selectionChanged.connect(self._update_mass_edit_button)
        # Статусы — цветными компактными метками.
        self.status_delegate = StatusChipDelegate(self.view)
        for column_index, column in enumerate(self.model.COLUMNS):
            if column.kind == "status":
                self.view.setItemDelegateForColumn(
                    column_index, self.status_delegate
                )
        table_layout.addWidget(self.view, 1)
        self.empty_state = EmptyState("Записей пока нет", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)
        root.addWidget(table_card, 1)

        hint_row = QHBoxLayout()
        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.more_button = make_button("Показать ещё", "secondary", parent=self)
        self.more_button.setToolTip(
            "Подгрузить следующую часть списка: лимит строк задан в настройках"
        )
        self.more_button.clicked.connect(self._load_more)
        self.more_button.setVisible(False)
        hint_row.addWidget(self.hint, 1)
        hint_row.addWidget(self.more_button)
        root.addLayout(hint_row)

    def _build_export_menu(self) -> QMenu:
        menu = QMenu(self)
        csv_action = menu.addAction("CSV (Excel, «;»)…")
        csv_action.triggered.connect(self.export_csv)
        excel_action = menu.addAction("Excel (.xlsx)…")
        excel_action.triggered.connect(self.export_excel)
        return menu

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def _filter_options(self, field, others: dict) -> list[tuple[str, str]]:
        """Значения поля с учётом выбранного в других полях.

        Список строится по записям, которые подходят под остальные условия:
        выбрали модель — в процессорах остаются только её процессоры.
        """
        repo = self.service.repo
        try:
            if field.kind == "combo":
                items = repo.distinct_values("status", 200, others)
                options = [
                    (item["value"], STATUS_LABELS.get(item["value"], item["value"]))
                    for item in items
                ]
                # Нет подходящих записей — показываем весь справочник статусов,
                # иначе из пустого списка нельзя вернуться назад.
                return options or status_options(entity_status_scope(self.ENTITY))
            if field.source:
                return [
                    (value, value)
                    for value in field_values(self.services, self.ENTITY, field)
                ]
            items = repo.known_values(field.name, 500, others)
        except Exception:  # noqa: BLE001 - поиск не должен ломать раздел
            return []
        options = [(item["value"], item["value"]) for item in items]
        if not options and field.kind == "reference":
            return list(self.services.users.choices())
        return options

    def focus_search(self) -> None:
        """Ctrl+F: фокус на строке поиска."""
        self.search.setFocus()
        self.search.selectAll()

    def _restore_filters(self) -> None:
        """Возвращает условия прошлого поиска по этому разделу.

        Условия лежат в таблице filter_state: раздел плюс логин. Поэтому их
        видят и программа, и веб-версия.
        """
        try:
            values = self.services.filter_state.get(
                self.ENTITY, self.services.user
            )
        except Exception:  # noqa: BLE001 - память фильтров не ломает раздел
            return
        if values:
            self.filters.set_values(values)

    def _remember_filters(self) -> None:
        """Запоминает условия поиска в базе."""
        try:
            self.services.filter_state.save(
                self.ENTITY, self.services.user, self.filters.values()
            )
        except Exception:  # noqa: BLE001 - поиск работает и без памяти
            pass

    def refresh(self) -> None:
        """Перечитывает таблицу с учётом поиска и фильтра по полям."""
        filters = self.filters.values()
        self.filters.reload_values()
        self.model.refresh(self.search.text().strip(), "", filters)
        fit_columns(self.view)
        for index, column in enumerate(self.model.COLUMNS):
            self.view.setColumnWidth(index, max(column.width, self.view.columnWidth(index)))
        # Скрытие и порядок применяются и после перечитывания таблицы.
        self._apply_column_settings()
        self._update_hint()

    # ------------------------------------------------------------------ #
    #  Настройка столбцов
    # ------------------------------------------------------------------ #
    def _apply_column_settings(self) -> None:
        """Применяет к таблице скрытие и порядок столбцов."""
        self.column_settings = apply_column_settings(
            self.view, self._columns, self.column_settings
        )

    def set_column_settings(self, settings: dict, save: bool = True) -> dict:
        """Задаёт настройку столбцов, при необходимости сохраняет её."""
        if save:
            self.column_settings = save_column_settings(
                self.config, self.ENTITY, self._columns, settings
            )
        else:
            self.column_settings = apply_column_settings(
                self.view, self._columns, settings
            )
            return self.column_settings
        self._apply_column_settings()
        return self.column_settings

    def reset_column_settings(self) -> dict:
        """Сбрасывает настройку столбцов вкладки к умолчанию."""
        self.column_settings = reset_columns_setting(
            self.config, self.ENTITY, self._columns
        )
        self._apply_column_settings()
        return self.column_settings

    def open_column_settings(self) -> None:
        """Открывает окно настройки столбцов."""
        dialog = ColumnSettingsDialog(
            self._columns, self.column_settings, self
        )
        if dialog.exec_() == QDialog.Accepted:
            self.set_column_settings(dialog.result_settings())

    def _show_columns_menu(self, pos) -> None:
        """Контекстное меню по заголовку таблицы."""
        menu = QMenu(self)
        setup = menu.addAction("Настройка столбцов…")
        setup.triggered.connect(self.open_column_settings)
        reset = menu.addAction("Сбросить настройку столбцов")
        reset.triggered.connect(self.reset_column_settings)
        menu.exec_(self.view.horizontalHeader().mapToGlobal(pos))

    def _update_hint(self) -> None:
        total = self.service.count_current()
        shown = self.model.rowCount()
        conditions = len(self.filters.values()) + (
            1 if self.search.text().strip() else 0
        )
        prefix = f"Условий в поиске: {conditions}. " if conditions else ""
        self.hint.setText(
            f"{prefix}Показано {shown} из {total} актуальных записей. "
            "Архивные версии доступны в «Истории» выбранной записи."
        )
        # Больше строк, чем в лимите — предлагаем догрузить.
        limited = getattr(self.model, "limit", None)
        self.more_button.setVisible(
            bool(limited) and shown >= int(limited) and shown < total
        )
        if hasattr(self, "empty_state"):
            self.empty_state.setVisible(shown == 0)

    def _load_more(self) -> None:
        """Подгружает следующую часть списка."""
        step = max(100, int(getattr(self.services, "table_limit", 500)))
        limit = int(getattr(self.model, "limit", step) or step)
        if hasattr(self.model, "limit"):
            self.model.limit = limit + step
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Массовая правка, условия, наклейки
    # ------------------------------------------------------------------ #
    def _update_mass_edit_button(self) -> None:
        keys = self.selected_keys()
        self.mass_edit_button.setVisible(len(keys) >= 2)
        from utils.fields import ENTITY_EQUIPMENT_TYPE
        is_equipment = self.ENTITY in ENTITY_EQUIPMENT_TYPE
        self.act_button.setVisible(is_equipment and len(keys) >= 1)

    def selected_keys(self) -> list[str]:
        """Ключи всех выбранных строк."""
        keys: list[str] = []
        for index in self.view.selectionModel().selectedRows():
            row = self.model.row_dict(self.proxy.mapToSource(index).row())
            if row:
                key = str(row.get(self.key_field, ""))
                if key:
                    keys.append(key)
        return keys

    def open_act(self) -> None:
        from PyQt5.QtWidgets import QInputDialog
        from utils.documents import create_act_document_multi

        keys = self.selected_keys()
        if not keys:
            QMessageBox.information(self, "Акт", "Выберите устройства в таблице.")
            return
        if not getattr(self.services, "can_edit", True):
            QMessageBox.warning(self, "Акт", "Недостаточно прав для формирования акта.")
            return
        info = []
        for key in keys:
            device = self.service.get_current(key) or {}
            users = device.get("users") or []
            login = str(users[0].get("user_login") or "") if users else ""
            name = "—"
            if login:
                card = self.services.users.get_current(login) or {}
                name = str(card.get("fio") or login)
            info.append((key, name))
        names = {item[1] for item in info}
        if len(names) > 1:
            lines = "\n".join(f"{k}: {n}" for k, n in info)
            QMessageBox.warning(
                self, "Акт",
                "У выделенных устройств разные ответственные. "
                "Акт не сформирован.\n\n" + lines,
            )
            return

        choice, ok = QInputDialog.getItem(
            self, "Тип акта", "Тип акта:", ["Выдача", "Возврат"], 0, False
        )
        if not ok:
            return
        act_type = "issue" if choice == "Выдача" else "return"

        folder = self._export_folder() if hasattr(self, "_export_folder") else None
        if folder is None:
            from pathlib import Path
            folder = Path(".")
        try:
            path = create_act_document_multi(
                self.services, self.ENTITY, keys, act_type, folder
            )
        except Exception as exc:
            QMessageBox.warning(self, "Акт", "Не удалось подготовить акт:\n" + str(exc))
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def open_bulk_edit(self) -> None:
        """Ставит одно значение всем выбранным записям."""
        keys = self.selected_keys()
        if not keys:
            QMessageBox.information(
                self,
                "Массовая правка",
                f"Выберите {ENTITY_LABELS[self.ENTITY].lower()} в таблице. "
                "Можно выделить несколько строк: Ctrl или Shift.",
            )
            return
        if not getattr(self.services, "can_edit", True):
            QMessageBox.warning(
                self, "Массовая правка", "Недостаточно прав для изменения."
            )
            return
        # Отфильтровать записи, которые менять нельзя.
        allowed: list[str] = []
        blocked = 0
        for key in keys:
            item = self.service.get_current(key)
            status = str((item or {}).get("status") or "")
            if status in ("written_off", "deleted"):
                blocked += 1
            else:
                allowed.append(key)
        if blocked:
            answer = QMessageBox.question(
                self,
                "Массовая правка",
                f"В выделении {blocked} записей, которые менять нельзя. "
                f"Изменить только допустимые ({len(allowed)})?",
            )
            if answer != QMessageBox.Yes:
                return
        if not allowed:
            QMessageBox.information(self, "Массовая правка", "Нет записей для изменения.")
            return
        keys = allowed
        dialog = BulkEditDialog(self.ENTITY, self.fields, self.services, len(keys), self)
        if dialog.exec_() != QDialog.Accepted:
            return
        result = dialog.result_value()
        if result is None:
            QMessageBox.information(self, "Массовая правка", "Введите значение.")
            return
        field_name, value = result
        try:
            results = self.service.mass_update(keys, {field_name: value}, self.services.user)
        except Exception as exc:  # noqa: BLE001
            self.refresh()
            QMessageBox.warning(self, "Массовая правка", str(exc))
            return
        changed = sum(1 for _k, ok in results if ok)
        self.refresh()
        self.recordsChanged.emit()
        self.view.clearSelection()
        text = f"Изменений: {changed} из {len(keys)} устройств."
        QMessageBox.information(self, "Массовая правка", text)

    def print_record_document(self) -> None:
        """Печатает документ выбранной записи."""
        key = self._require_key()
        if key is None:
            return
        folder = self._export_folder()
        try:
            name, page = build_record_document(self.services, self.ENTITY, key)
            path = write_document(folder / name, page)
        except (OSError, ValueError, CmdbError) as exc:
            QMessageBox.warning(self, "Документ", f"Не удалось подготовить:\n{exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def open_bulk_action(self) -> None:
        """Групповая операция: РМ, выдача или статус для нескольких записей."""
        keys = self.selected_keys()
        if not keys:
            QMessageBox.information(
                self,
                "Групповые операции",
                f"Выберите {ENTITY_LABELS[self.ENTITY].lower()} в таблице. "
                "Можно выделить несколько строк: Ctrl или Shift.",
            )
            return
        dialog = BulkActionDialog(self.ENTITY, self.services, len(keys), self)
        if dialog.exec_() != QDialog.Accepted:
            return
        action, value = dialog.result_value()
        done, errors = self.services.bulk.apply(self.ENTITY, keys, action, value)
        self.refresh()
        self.recordsChanged.emit()
        if errors:
            QMessageBox.warning(
                self,
                "Групповые операции",
                f"Выполнено: {done}.\nНе удалось:\n" + "\n".join(errors[:15]),
            )
        else:
            QMessageBox.information(
                self, "Групповые операции", f"Выполнено записей: {done}."
            )

    def open_create_accounts(self) -> None:
        """Пакетно создаёт учётные записи для пользователей CMDB."""
        from ui.dialogs.create_accounts_dialog import CreateAccountsDialog

        indexes = self.view.selectionModel().selectedRows()
        keys = []
        for index in indexes:
            source_index = self.proxy.mapToSource(index)
            row = self.model.row_dict(source_index.row())
            if row:
                value = row.get(self.key_field)
                if value is not None:
                    keys.append(str(value))
        if keys:
            users = []
            for key in keys:
                item = self.service.get_current(key)
                if item is not None:
                    users.append(item)
        else:
            users = self.service.list_current(limit=self.services.table_limit)
        if not users:
            from PyQt5.QtWidgets import QMessageBox

            QMessageBox.information(self, "Учётные записи",
                                   "Нет пользователей для создания учётных записей.")
            return
        dialog = CreateAccountsDialog(self.services, users, self)
        dialog.exec_()
        self.refresh()

    def open_transfer(self) -> None:
        """Увольнение или перевод выбранного сотрудника."""
        key = self._require_key()
        if key is None:
            return
        dialog = TransferDialog(self.services, key, self)
        dialog.exec_()
        self.refresh()
        self.recordsChanged.emit()

    def apply_role(self) -> None:
        """Скрывает действия, недоступные текущей роли."""
        editable = bool(getattr(self.services, "can_edit", True))
        for button in (
            self.add_button,
            self.import_button,
            self.edit_button,
            self.delete_button,
            self.bulk_button,
            self.bulk_action_button,
            self.mass_edit_button,
            self.transfer_button,
            self.create_accounts_button,
        ):
            button.setEnabled(editable)
        if self.fill_models_button is not None:
            self.fill_models_button.setEnabled(editable)
        if not editable:
            self.add_button.setToolTip("Роль «Просмотр»: действия недоступны")

    def refresh_theme(self) -> None:
        """Обновляет иконки кнопок и заголовок после смены темы."""
        if hasattr(self, "page_header"):
            self.page_header.refresh_theme()
        for button in (
            getattr(self, name, None)
            for name in (
                "add_button", "import_button", "card_button", "edit_button",
                "delete_button", "history_button", "date_button", "bulk_button",
                "bulk_action_button", "doc_button", "transfer_button",
                "labels_button", "export_button", "more_button",
                "fill_models_button", "columns_button",
                "save_filter_button", "filters_button",
            )
        ):
            if button is not None and hasattr(button, "refresh_theme"):
                button.refresh_theme()

    def _saved_filters(self) -> list[dict]:
        """Сохранённые условия этого раздела текущего пользователя."""
        try:
            return self.services.saved_filters.list(
                self.ENTITY, self.services.user
            )
        except Exception:  # noqa: BLE001 - сохранённые условия не ломают раздел
            return []

    def _build_filters_menu(self) -> QMenu:
        """Меню сохранённых условий."""
        menu = QMenu(self)
        menu.aboutToShow.connect(lambda: self._fill_filters_menu(menu))
        return menu

    def _fill_filters_menu(self, menu: QMenu) -> None:
        """Перестраивает меню при открытии."""
        menu.clear()
        items = self._saved_filters()
        if not items:
            action = menu.addAction("Сохранённых условий нет")
            action.setEnabled(False)
            return
        for item in items:
            name = str(item["name"])
            values = dict(item.get("values") or {})
            action = menu.addAction(name)
            action.triggered.connect(
                lambda _checked=False, data=values: self._apply_saved_filter(data)
            )
        menu.addSeparator()
        remove = menu.addAction("Удалить сохранённые условия…")
        remove.setMenu(self._build_delete_filters_menu(menu))
        clear = menu.addAction("Сбросить условия")
        clear.triggered.connect(self.filters.reset)

    def _build_delete_filters_menu(self, parent: QMenu) -> QMenu:
        """Подменю удаления сохранённых наборов."""
        menu = QMenu("Удалить сохранённые условия…", parent)
        menu.aboutToShow.connect(lambda: self._fill_delete_filters_menu(menu))
        return menu

    def _fill_delete_filters_menu(self, menu: QMenu) -> None:
        menu.clear()
        items = self._saved_filters()
        if not items:
            action = menu.addAction("Сохранённых условий нет")
            action.setEnabled(False)
            return
        for item in items:
            name = str(item["name"])
            action = menu.addAction(name)
            action.triggered.connect(
                lambda _checked=False, title=name: self._delete_saved_filter(title)
            )

    def _delete_saved_filter(self, name: str) -> None:
        """Удаляет сохранённый набор условий текущего пользователя."""
        try:
            self.services.saved_filters.delete(
                self.ENTITY, self.services.user, name
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Условия", f"Не удалось удалить:\n{exc}")

    def save_filter(self) -> None:
        """Сохраняет текущие условия под именем для текущего пользователя."""
        values = self.filters.values()
        if not values:
            QMessageBox.information(
                self, "Условия", "Сначала задайте хотя бы одно условие."
            )
            return
        name, ok = QInputDialog.getText(
            self, "Сохранить условия", "Название условий:"
        )
        name = str(name or "").strip()
        if not ok or not name:
            return
        try:
            self.services.saved_filters.save(
                self.ENTITY, self.services.user, name, values
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Условия", f"Не удалось сохранить:\n{exc}")
            return
        QMessageBox.information(self, "Условия", f"Условия «{name}» сохранены.")

    def _apply_saved_filter(self, values: dict) -> None:
        """Ставит сохранённые условия."""
        self.filters.set_values(values)

    def print_labels(self) -> None:
        """Пишет HTML-страницу наклеек и открывает её в браузере."""
        keys = set(self.selected_keys())
        rows = [row for row in self.model.rows
                if not keys or str(row.get(self.key_field, "")) in keys]
        if not rows:
            QMessageBox.information(self, "Наклейки", "Нет строк для печати.")
            return
        public_url = (
            self.config.value("web", "public_url", "")
            if self.config is not None else ""
        )
        prepared = [
            {
                "number": str(row.get(self.key_field, "")),
                "url": label_url(public_url, str(row.get(self.key_field, ""))),
                "title": str(row.get("name") or row.get("model") or ""),
                "serial": f"S/N {row.get('serial_no')}" if row.get("serial_no") else "",
            }
            for row in rows
        ]
        folder = self._export_folder()
        path = folder / f"labels_{self.ENTITY}.html"
        try:
            write_labels(path, prepared, ENTITY_LABELS_PLURAL[self.ENTITY])
        except OSError as exc:
            QMessageBox.warning(self, "Наклейки", f"Не удалось записать файл:\n{exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def selected_key(self) -> str | None:
        """Бизнес-ключ выбранной строки."""
        indexes = self.view.selectionModel().selectedRows()
        if not indexes:
            return None
        source_index = self.proxy.mapToSource(indexes[0])
        row = self.model.row_dict(source_index.row())
        if not row:
            return None
        return str(row.get(self.key_field, "")) or None

    def _require_key(self) -> str | None:
        """Ключ выбранной строки или подсказка «выберите запись»."""
        key = self.selected_key()
        if key is None:
            QMessageBox.information(
                self,
                "Выбор записи",
                f"Выберите {ENTITY_LABELS[self.ENTITY].lower()} в таблице.",
            )
        return key

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def select_key(self, key: str) -> bool:
        """Выделяет запись по ключу в таблице и прокручивает к ней список."""
        wanted = str(key or "").strip()
        if not wanted or not hasattr(self, "proxy"):
            return False
        self.view.clearSelection()
        for row in range(self.proxy.rowCount()):
            source = self.proxy.mapToSource(self.proxy.index(row, 0))
            data = self.model.row_dict(source.row())
            if data is None:
                continue
            if str(data.get(self.key_field) or "") == wanted:
                index = self.proxy.index(row, 0)
                self.view.selectRow(row)
                self.view.scrollTo(index, QAbstractItemView.PositionAtCenter)
                return True
        return False

    def select_record(self, key: str = "") -> bool:
        """Выбор записи после сохранения; при поиске сбрасывает фильтр."""
        if self.select_key(key):
            return True
        if key and self.search.text().strip():
            self.search.blockSignals(True)
            self.search.setText("")
            self.search.blockSignals(False)
            self.refresh()
            return self.select_key(key)
        return False

    def open_create(self) -> None:
        """Создание новой записи."""
        if self.dialog_class is None:
            return
        dialog = self.dialog_class(self.services, None, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()
            self.select_record(str(getattr(dialog, "saved_key", "") or ""))

    def open_fill_models(self) -> None:
        """Заполняет пустые характеристики устройств по справочнику моделей."""
        try:
            report = self.services.models.fill_devices_from_models(
                [self.ENTITY], user=self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Заполнить по моделям", str(exc))
            return
        field_labels = {
            "diagonal": "диагональ",
            "cpu": "процессор",
            "disk_gb": "диск",
            "manufacture_date": "дата производства",
            "warranty_until": "дата гарантии",
        }
        lines = [
            f"Проверено устройств с моделью: {report['checked']}",
            f"Обновлено устройств: {report['updated']}",
        ]
        if report["fields"]:
            parts = [
                f"{field_labels.get(name, name)} — {count}"
                for name, count in report["fields"].items()
            ]
            lines.append("Заполнены поля: " + ", ".join(parts))
        else:
            lines.append("Пустых полей для заполнения нет.")
        if report.get("errors"):
            lines.append("Ошибки: " + "; ".join(report["errors"]))
        QMessageBox.information(
            self, "Заполнить по моделям", "\n".join(lines)
        )
        if report["updated"]:
            self.refresh()
            self.recordsChanged.emit()

    def open_import(self) -> None:
        """Импорт записей из CSV или Excel для этого раздела."""
        dialog = ImportDialog(
            self.services, self.config, entity=self.ENTITY, parent=self
        )
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()

    def open_edit(self) -> None:
        """Изменение выбранной записи (новая версия)."""
        key = self._require_key()
        if key is None or self.dialog_class is None:
            return
        dialog = self.dialog_class(self.services, key, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()
            self.select_record(
                str(getattr(dialog, "saved_key", "") or key or "")
            )

    def open_card(self, key: str | None = None) -> bool:
        """Открывает карточку записи (для кнопки, двойного клика и поиска)."""
        key = key or self._require_key()
        if key is None:
            return False
        dialog = CardDialog(self.services, self.ENTITY, key, self)
        if dialog.missing:
            return False
        dialog.exec_()
        self.refresh()
        self.recordsChanged.emit()
        return True

    def open_edit_for(self, key: str) -> None:
        """Изменение конкретной записи по ключу."""
        if self.dialog_class is None:
            return
        dialog = self.dialog_class(self.services, key, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()
            self.select_record(
                str(getattr(dialog, "saved_key", "") or key or "")
            )

    def _on_double_click(self, index) -> None:
        """Двойной клик открывает карточку выбранной строки."""
        source_index = self.proxy.mapToSource(index)
        row = self.model.row_dict(source_index.row())
        if row:
            self.open_card(str(row.get(self.key_field, "")))

    def open_delete(self) -> None:
        """Soft-delete: закрывает актуальную версию."""
        key = self._require_key()
        if key is None:
            return
        label = ENTITY_LABELS[self.ENTITY].lower()
        answer = QMessageBox.question(
            self,
            "Удаление",
            f"Удалить {label} «{key}»?\n\n"
            "Запись исчезнет из актуальных, но останется в истории.",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.service.soft_delete(key, self.services.user)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось удалить", str(exc))
            return
        self.refresh()
        self.recordsChanged.emit()

    def open_history(self) -> None:
        """История версий выбранной записи."""
        key = self._require_key()
        if key is None:
            return
        HistoryDialog(self.service, self.ENTITY, key, self).exec_()

    def open_at_date(self) -> None:
        """Состояние записи на выбранную дату."""
        key = self._require_key()
        if key is None:
            return
        StateAtDateDialog(self.service, self.ENTITY, key, self.fields, self).exec_()

    # ------------------------------------------------------------------ #
    #  Экспорт
    # ------------------------------------------------------------------ #
    def _export_columns(self) -> list[tuple[str, str]]:
        """Колонки выгрузки: поля сущности плюс служебные."""
        columns = [(field.name, field.label) for field in self.fields]
        columns += [
            ("valid_from", "Действует с"),
            ("valid_to", "Действует по"),
            ("created_by", "Автор версии"),
        ]
        return columns

    def _export_rows(self) -> list[dict]:
        """Полный список с учётом фильтров (не только видимые строки)."""
        rows = self.service.list_current(
            self.search.text().strip(), "", None,
            filters=self.filters.values(),
        )
        prepared = []
        for row in rows:
            item = dict(row)
            item["valid_from"] = to_local_text(str(row.get("valid_from", "")))
            item["valid_to"] = to_local_text(str(row.get("valid_to", "") or ""))
            item["status"] = STATUS_LABELS.get(str(row.get("status", "")), row.get("status"))
            prepared.append(item)
        return prepared

    def _export_folder(self):
        return self.config.export_dir if self.config is not None else app_dir() / "exports"

    def export_csv(self) -> None:
        """Выгрузка в CSV (utf-8-sig, разделитель из конфига)."""
        rows = self._export_rows()
        if not rows:
            QMessageBox.information(self, "Экспорт", "Нет данных для выгрузки.")
            return
        default_path = self._export_folder() / default_name(self.ENTITY, "csv")
        path, _filter = QFileDialog.getSaveFileName(
            self, "Экспорт в CSV", str(default_path), "CSV (*.csv)"
        )
        if not path:
            return
        delimiter = self.config.csv_delimiter if self.config is not None else ";"
        encoding = self.config.csv_encoding if self.config is not None else "utf-8-sig"
        try:
            count = export_csv(path, self._export_columns(), rows, delimiter, encoding)
        except OSError as exc:
            QMessageBox.critical(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(
            self, "Экспорт завершён", f"Строк выгружено: {count}\n{path}"
        )

    def export_excel(self) -> None:
        """Выгрузка в Excel (только если установлен openpyxl)."""
        rows = self._export_rows()
        if not rows:
            QMessageBox.information(self, "Экспорт", "Нет данных для выгрузки.")
            return
        default_path = self._export_folder() / default_name(self.ENTITY, "xlsx")
        path, _filter = QFileDialog.getSaveFileName(
            self, "Экспорт в Excel", str(default_path), "Excel (*.xlsx)"
        )
        if not path:
            return
        try:
            count = export_excel(
                path,
                self._export_columns(),
                rows,
                ENTITY_LABELS_PLURAL[self.ENTITY],
            )
        except ExportUnavailable as exc:
            QMessageBox.warning(self, "Excel недоступен", str(exc))
            return
        except OSError as exc:
            QMessageBox.critical(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(
            self, "Экспорт завершён", f"Строк выгружено: {count}\n{path}"
        )
