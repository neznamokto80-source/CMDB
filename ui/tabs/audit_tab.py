"""Вкладка «Журнал изменений»: кто, когда и что изменил."""
from __future__ import annotations

from PyQt5.QtCore import QSortFilterProxyModel, Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableView,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from ui.design.widgets import Card, EmptyState, PageHeader, make_button
from ui.models.audit_model import AuditModel
from ui.widgets.search_widget import SearchLineEdit
from utils.export import default_name, export_csv
from utils.paths import app_dir
from ui.tablefit import fit_columns

# Таблицы, по которым можно фильтровать журнал.
AUDIT_TABLES = (
    ("", "Все объекты"),
    ("workplaces", "Рабочие места"),
    ("computers", "Компьютеры"),
    ("printers", "Принтеры"),
    ("monitors", "Мониторы"),
    ("workplace_equipment", "Связи"),
)


class AuditTab(QWidget):
    """Просмотр audit_log с фильтрами и выгрузкой."""

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.model = AuditModel(services.audit, services.table_limit)
        self.proxy = QSortFilterProxyModel(self)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader(
            "История изменений", "Кто, когда и что изменил", self
        )
        root.addWidget(self.page_header)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.table_combo = QComboBox(self)
        for value, label in AUDIT_TABLES:
            self.table_combo.addItem(label, value)
        self.table_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        row.addWidget(self.table_combo)

        self.search = SearchLineEdit("Фильтр по ключу (коду РМ или номеру)…")
        self.search.setMinimumWidth(280)
        self.search.searchTriggered.connect(lambda _text: self.refresh())
        row.addWidget(self.search, 1)

        refresh_button = make_button("Обновить", "secondary", parent=self)
        refresh_button.clicked.connect(self.refresh)
        row.addWidget(refresh_button)

        export_button = make_button("Экспорт CSV", "secondary", parent=self)
        export_button.clicked.connect(self.export_csv)
        row.addWidget(export_button)
        root.addLayout(row)

        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)

        self.view = QTableView(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseInsensitive)
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table_layout.addWidget(self.view, 1)

        self.empty_state = EmptyState("Записей в журнале нет.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)

        root.addWidget(table_card, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

    def refresh(self) -> None:
        """Перечитывает журнал с учётом фильтров."""
        self.model.refresh(
            str(self.table_combo.currentData() or ""), self.search.text().strip()
        )
        fit_columns(self.view)
        self.hint.setText(
            f"Записей в выборке: {self.model.rowCount()}. "
            "История значений хранится в версиях, журнал фиксирует действия."
        )
        if hasattr(self, "empty_state"):
            self.empty_state.setVisible(self.model.rowCount() == 0)

    def export_csv(self) -> None:
        """Выгрузка журнала в CSV."""
        rows = self.model.rows
        if not rows:
            QMessageBox.information(self, "Экспорт", "Нет данных для выгрузки.")
            return
        columns = [
            ("changed_at", "Когда"),
            ("table_name", "Объект"),
            ("business_key", "Ключ"),
            ("action", "Действие"),
            ("changed_by", "Кто"),
            ("summary", "Что изменилось"),
        ]
        folder = self.config.export_dir if self.config is not None else app_dir() / "exports"
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Экспорт журнала",
            str(folder / default_name("audit", "csv")),
            "CSV (*.csv)",
        )
        if not path:
            return
        delimiter = self.config.csv_delimiter if self.config is not None else ";"
        encoding = self.config.csv_encoding if self.config is not None else "utf-8-sig"
        try:
            count = export_csv(path, columns, rows, delimiter, encoding)
        except OSError as exc:
            QMessageBox.critical(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(
            self, "Экспорт завершён", f"Строк выгружено: {count}\n{path}"
        )

    def refresh_theme(self) -> None:
        """Обновляет элементы после смены темы."""
        if hasattr(self, "page_header"):
            self.page_header.refresh_theme()


__all__ = ["AuditTab"]
