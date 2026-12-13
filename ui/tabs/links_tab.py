"""Вкладка «Связи»: привязка и отвязка оборудования."""
from __future__ import annotations

import sqlite3

from PyQt5.QtCore import QSortFilterProxyModel, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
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

from services import AppServices
from ui.dialogs.link_dialog import LinkDialog
from ui.models.base import Column, DictTableModel
from ui.models.links_model import LinksModel
from ui.widgets.search_widget import SearchLineEdit
from utils.errors import CmdbError
from utils.export import default_name, export_csv
from utils.fields import equipment_options
from utils.paths import app_dir
from utils.timeutil import to_local_text
from ui.tablefit import fit_columns


class LinkHistoryModel(DictTableModel):
    """История одной пары «РМ + тип оборудования»."""

    COLUMNS = (
        Column("workplace_code", "Код РМ", 110),
        Column("equipment_type", "Тип", 100, "equipment"),
        Column("equipment_no", "Инвентарный №", 150),
        Column("valid_from", "Действует с", 150, "datetime"),
        Column("valid_to", "Действует по", 150, "datetime"),
        Column("created_by", "Автор", 120),
        Column("comment", "Комментарий", 200),
    )


class LinksTab(QWidget):
    """Активные привязки техники к рабочим местам."""

    recordsChanged = pyqtSignal()

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.model = LinksModel(services.links, 2000)
        self.proxy = QSortFilterProxyModel(self)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        filter_row = QHBoxLayout()
        self.search = SearchLineEdit("Поиск по РМ, номеру или комментарию…")
        self.search.setMinimumWidth(280)
        self.search.searchTriggered.connect(lambda _text: self.refresh())
        filter_row.addWidget(self.search, 1)

        filter_row.addWidget(QLabel("Тип:"))
        self.type_combo = QComboBox(self)
        self.type_combo.addItem("Все типы", "")
        for value, label in equipment_options():
            self.type_combo.addItem(label, value)
        self.type_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        filter_row.addWidget(self.type_combo)

        refresh_button = QPushButton("Обновить")
        refresh_button.setObjectName("secondary")
        refresh_button.clicked.connect(self.refresh)
        filter_row.addWidget(refresh_button)
        root.addLayout(filter_row)

        actions = QHBoxLayout()
        self.attach_button = QPushButton("Привязать")
        self.attach_button.setObjectName("primary")
        self.attach_button.clicked.connect(self.open_attach)

        self.detach_button = QPushButton("Снять")
        self.detach_button.setObjectName("danger")
        self.detach_button.clicked.connect(self.detach_selected)

        self.history_button = QPushButton("История связи")
        self.history_button.setObjectName("secondary")
        self.history_button.clicked.connect(self.open_history)

        export_button = QPushButton("Экспорт")
        export_button.setObjectName("secondary")
        export_button.setMenu(self._build_export_menu())

        for button in (
            self.attach_button,
            self.detach_button,
            self.history_button,
            export_button,
        ):
            actions.addWidget(button)
        actions.addStretch(1)
        root.addLayout(actions)

        self.view = QTableView(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseInsensitive)
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.view.doubleClicked.connect(lambda _index: self.open_history())
        root.addWidget(self.view, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

    def _build_export_menu(self) -> QMenu:
        menu = QMenu(self)
        action = menu.addAction("CSV (Excel, «;»)…")
        action.triggered.connect(self.export_csv)
        return menu

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает активные связи."""
        self.model.refresh(
            self.search.text().strip(), str(self.type_combo.currentData() or "")
        )
        fit_columns(self.view)
        self.hint.setText(
            f"Активных связей: {self.model.rowCount()}. "
            "Связи версионные: отвязка не удаляет историю."
        )

    def selected_row(self) -> dict | None:
        """Выбранная связь."""
        indexes = self.view.selectionModel().selectedRows()
        if not indexes:
            return None
        source_index = self.proxy.mapToSource(indexes[0])
        return self.model.row_dict(source_index.row())

    def _require_row(self) -> dict | None:
        row = self.selected_row()
        if row is None:
            QMessageBox.information(
                self, "Выбор связи", "Выберите связь в таблице."
            )
        return row

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def open_attach(self) -> None:
        """Диалог привязки оборудования."""
        dialog = LinkDialog(self.services, "", self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()

    def detach_selected(self) -> None:
        """Отвязка выбранной связи."""
        row = self._require_row()
        if row is None:
            return
        answer = QMessageBox.question(
            self,
            "Снять оборудование",
            f"Снять {row['equipment_no']} с рабочего места {row['workplace_code']}?",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.services.links.detach_by_row(int(row["row_id"]), self.services.user)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось снять", str(exc))
            return
        self.refresh()
        self.recordsChanged.emit()

    def open_history(self) -> None:
        """История выбранной пары «РМ + тип»."""
        row = self._require_row()
        if row is None:
            return
        history = self.services.links.list_history(
            str(row["workplace_code"]), str(row["equipment_type"])
        )
        dialog = QDialog(self)
        dialog.setWindowTitle(
            f"История связи: {row['workplace_code']} / {row['equipment_type']}"
        )
        dialog.resize(860, 420)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 16, 16, 16)

        model = LinkHistoryModel(dialog)
        model.set_rows(history)
        view = QTableView(dialog)
        view.setModel(model)
        view.setAlternatingRowColors(True)
        view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        view.verticalHeader().setVisible(False)
        view.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(view, 1)

        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button, 0, Qt.AlignRight)
        dialog.exec_()

    def export_csv(self) -> None:
        """Выгрузка активных связей в CSV."""
        rows = self.model.rows
        if not rows:
            QMessageBox.information(self, "Экспорт", "Нет данных для выгрузки.")
            return
        prepared = []
        for row in rows:
            item = dict(row)
            item["valid_from"] = to_local_text(str(row.get("valid_from", "")))
            prepared.append(item)

        columns = [(column.attr, column.header) for column in LinksModel.COLUMNS]
        folder = self.config.export_dir if self.config is not None else app_dir() / "exports"
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Экспорт связей",
            str(folder / default_name("links", "csv")),
            "CSV (*.csv)",
        )
        if not path:
            return
        delimiter = self.config.csv_delimiter if self.config is not None else ";"
        encoding = self.config.csv_encoding if self.config is not None else "utf-8-sig"
        try:
            count = export_csv(path, columns, prepared, delimiter, encoding)
        except (OSError, sqlite3.Error) as exc:
            QMessageBox.critical(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(
            self, "Экспорт завершён", f"Строк выгружено: {count}\n{path}"
        )
