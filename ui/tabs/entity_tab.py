"""
Универсальная вкладка сущности.

Один каркас на четыре таблицы: поиск, фильтр статуса, кнопки действий,
QTableView с прокси-моделью для сортировки, экспорт CSV/Excel. Наследник
задаёт только ENTITY, модель и класс диалога — так поведение всех вкладок
одинаково и правится в одном месте.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)
from PyQt5.QtCore import QSortFilterProxyModel

from services import AppServices
from ui.dialogs.card_dialog import CardDialog
from ui.dialogs.history_dialog import HistoryDialog
from ui.dialogs.import_dialog import ImportDialog
from ui.dialogs.state_at_date_dialog import StateAtDateDialog
from ui.models.base import DictTableModel
from ui.widgets.filter_panel import FilterPanel
from utils.errors import CmdbError
from utils.export import (
    ExportUnavailable,
    default_name,
    export_csv,
    export_excel,
)
from utils.fields import (
    ENTITY_KEYS,
    ENTITY_LABELS,
    ENTITY_LABELS_PLURAL,
    FIELDS,
    entity_status_scope,
    status_options,
)
from utils.paths import app_dir
from utils.timeutil import to_local_text
from utils.validators import STATUS_LABELS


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
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def create_model(self) -> DictTableModel:
        """Модель таблицы — задаётся наследником."""
        raise NotImplementedError

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # Поиск по полям: своё выпадающее поле на каждое поле раздела.
        self.filters = FilterPanel(self.fields, self._filter_options)
        self.filters.filtersChanged.connect(self.refresh)
        root.addWidget(self.filters)

        refresh_button = QPushButton("Обновить")
        refresh_button.setObjectName("secondary")
        refresh_button.clicked.connect(self.refresh)
        hint_row = QHBoxLayout()
        hint_row.addStretch(1)
        hint_row.addWidget(refresh_button)
        root.addLayout(hint_row)

        # Кнопки действий.
        actions = QHBoxLayout()
        self.add_button = QPushButton("Добавить")
        self.add_button.setObjectName("primary")
        self.add_button.clicked.connect(self.open_create)

        self.import_button = QPushButton("Импорт")
        self.import_button.setObjectName("secondary")
        self.import_button.setToolTip("Загрузить записи из CSV или Excel")
        self.import_button.clicked.connect(self.open_import)

        self.card_button = QPushButton("Карточка")
        self.card_button.setObjectName("primary")
        self.card_button.clicked.connect(self.open_card)

        self.edit_button = QPushButton("Изменить")
        self.edit_button.setObjectName("secondary")
        self.edit_button.clicked.connect(self.open_edit)

        self.delete_button = QPushButton("Удалить")
        self.delete_button.setObjectName("danger")
        self.delete_button.clicked.connect(self.open_delete)

        self.history_button = QPushButton("История")
        self.history_button.setObjectName("secondary")
        self.history_button.clicked.connect(self.open_history)

        self.date_button = QPushButton("Состояние на дату")
        self.date_button.setObjectName("secondary")
        self.date_button.clicked.connect(self.open_at_date)

        self.export_button = QPushButton("Экспорт")
        self.export_button.setObjectName("secondary")
        self.export_button.setMenu(self._build_export_menu())

        for button in (
            self.add_button,
            self.import_button,
            self.card_button,
            self.edit_button,
            self.delete_button,
            self.history_button,
            self.date_button,
            self.export_button,
        ):
            actions.addWidget(button)
        actions.addStretch(1)
        root.addLayout(actions)

        # Таблица с сортировкой через прокси.
        self.view = QTableView(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.view.doubleClicked.connect(self._on_double_click)
        root.addWidget(self.view, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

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
            items = repo.known_values(field.name, 500, others)
        except Exception:  # noqa: BLE001 - поиск не должен ломать раздел
            return []
        options = [(item["value"], item["value"]) for item in items]
        if not options and field.kind == "reference":
            return list(self.services.users.choices())
        return options

    def focus_search(self) -> None:
        """Ctrl+F: фокус на первом поле фильтра."""
        self.filters.focus_first()

    def refresh(self) -> None:
        """Перечитывает таблицу с учётом фильтра по полям."""
        filters = self.filters.values()
        self.filters.reload_values()
        self.model.refresh("", "", filters)
        self.view.resizeColumnsToContents()
        for index, column in enumerate(self.model.COLUMNS):
            self.view.setColumnWidth(index, max(column.width, self.view.columnWidth(index)))
        self._update_hint()

    def _update_hint(self) -> None:
        total = self.service.count_current()
        shown = self.model.rowCount()
        conditions = len(self.filters.values())
        prefix = f"Условий в поиске: {conditions}. " if conditions else ""
        self.hint.setText(
            f"{prefix}Показано {shown} из {total} актуальных записей. "
            "Архивные версии доступны в «Истории» выбранной записи."
        )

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
    def open_create(self) -> None:
        """Создание новой записи."""
        if self.dialog_class is None:
            return
        dialog = self.dialog_class(self.services, None, self)
        if dialog.exec_() == QDialog.Accepted:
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
            "", "", None, filters=self.filters.values()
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
