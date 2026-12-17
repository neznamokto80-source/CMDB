"""
Раздел «Отчёты».

Готовые срезы: сводка, техника по кабинетам, РМ без техники, свободная
техника, гарантия, нагрузка по пользователям, модели и журнал обслуживания.
Любой отчёт можно выгрузить в Excel или напечатать страницей HTML.
"""
from __future__ import annotations

import html

from PyQt5.QtCore import QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.design.widgets import Card, EmptyState, PageHeader, make_button
from services.report_service import REPORTS
from utils.export import ExportUnavailable, default_name, export_csv, export_excel
from ui.design.qss import print_css
from ui.tablefit import fit_columns


class ReportsTab(QWidget):
    """Срезы данных с выгрузкой и печатью."""

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.report: dict = {"title": "", "columns": [], "rows": []}
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader("Отчёты", "Готовые срезы данных", self)
        root.addWidget(self.page_header)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("Отчёт:"))
        self.report_combo = QComboBox()
        for value, label in REPORTS:
            self.report_combo.addItem(label, value)
        self.report_combo.setMinimumWidth(280)
        self.report_combo.currentIndexChanged.connect(self.refresh)
        top.addWidget(self.report_combo)
        top.addWidget(QLabel("Гарантия, дней:"))
        self.days_spin = QSpinBox()
        self.days_spin.setRange(1, 365)
        self.days_spin.setValue(30)
        self.days_spin.valueChanged.connect(self.refresh)
        top.addWidget(self.days_spin)
        refresh = make_button("Обновить", "secondary", parent=self)
        refresh.clicked.connect(self.refresh)
        top.addWidget(refresh)
        top.addStretch(1)
        root.addLayout(top)

        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)

        self.table = QTableWidget(0, 0, self)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table_layout.addWidget(self.table, 1)

        self.empty_state = EmptyState("Нет данных для отчёта.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)

        root.addWidget(table_card, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        export = make_button("Экспорт в Excel", "primary", parent=self)
        export.clicked.connect(self.export_excel)
        csv_button = make_button("Экспорт в CSV", "secondary", parent=self)
        csv_button.clicked.connect(self.export_csv)
        print_button = make_button("Печать", "secondary", parent=self)
        print_button.clicked.connect(self.print_report)
        buttons.addWidget(export)
        buttons.addWidget(csv_button)
        buttons.addWidget(print_button)
        buttons.addStretch(1)
        root.addLayout(buttons)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def current_key(self) -> str:
        """Ключ выбранного отчёта."""
        return str(self.report_combo.currentData() or "summary")

    def refresh(self) -> None:
        """Строит выбранный отчёт."""
        key = self.current_key()
        try:
            self.report = self.services.reports.build(key, self.days_spin.value())
        except Exception as exc:  # noqa: BLE001 - отчёт не должен ронять окно
            self.report = {"title": "Ошибка", "columns": [], "rows": []}
            self.hint.setText(f"Не удалось построить отчёт: {exc}")
            self.table.setRowCount(0)
            self.table.setColumnCount(0)
            if hasattr(self, "empty_state"):
                self.empty_state.setVisible(True)
            return
        columns = self.report["columns"]
        rows = self.report["rows"]
        self.table.setColumnCount(len(columns))
        self.table.setHorizontalHeaderLabels([label for _name, label in columns])
        self.table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for column_index, (name, _label) in enumerate(columns):
                value = row.get(name)
                text = "" if value is None else str(value)
                self.table.setItem(row_index, column_index, QTableWidgetItem(text))
        fit_columns(self.table)
        self.hint.setText(
            f"{self.report['title']}: строк {len(rows)}. "
            "Отчёт только читает данные, правки не вносятся."
        )
        if hasattr(self, "empty_state"):
            self.empty_state.setVisible(len(rows) == 0)

    # ------------------------------------------------------------------ #
    #  Выгрузка и печать
    # ------------------------------------------------------------------ #
    def _folder(self):
        return self.config.export_dir if self.config is not None else None

    def export_excel(self) -> None:
        """Выгружает отчёт в Excel."""
        folder = self._folder()
        if folder is None:
            return
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Экспорт отчёта в Excel",
            str(folder / default_name(self.current_key(), "xlsx")),
            "Excel (*.xlsx)",
        )
        if not path:
            return
        try:
            count = export_excel(
                path,
                [(name, label) for name, label in self.report["columns"]],
                self.report["rows"],
                self.report["title"],
            )
        except ExportUnavailable as exc:
            QMessageBox.warning(self, "Excel недоступен", str(exc))
            return
        except OSError as exc:
            QMessageBox.warning(self, "Экспорт", f"Не удалось записать файл:\n{exc}")
            return
        QMessageBox.information(self, "Экспорт", f"Строк: {count}\n{path}")

    def export_csv(self) -> None:
        """Выгружает отчёт в CSV."""
        folder = self._folder()
        if folder is None:
            return
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Экспорт отчёта в CSV",
            str(folder / default_name(self.current_key(), "csv")),
            "CSV (*.csv)",
        )
        if not path:
            return
        delimiter = self.config.csv_delimiter if self.config is not None else ";"
        encoding = self.config.csv_encoding if self.config is not None else "utf-8-sig"
        try:
            count = export_csv(
                path, self.report["columns"], self.report["rows"], delimiter, encoding
            )
        except OSError as exc:
            QMessageBox.warning(self, "Экспорт", f"Не удалось записать файл:\n{exc}")
            return
        QMessageBox.information(self, "Экспорт", f"Строк: {count}\n{path}")

    def print_report(self) -> None:
        """Печатает отчёт страницей HTML."""
        folder = self._folder()
        if folder is None:
            return
        columns = self.report["columns"]
        head = "".join(f"<th>{html.escape(label)}</th>" for _name, label in columns)
        body = ""
        for row in self.report["rows"]:
            cells = "".join(
                f"<td>{html.escape('' if row.get(name) is None else str(row.get(name)))}</td>"
                for name, _label in columns
            )
            body += f"<tr>{cells}</tr>"
        page = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<title>{html.escape(self.report['title'])}</title>
<style>
{print_css()}</style></head><body>
<h1>{html.escape(self.report['title'])}</h1>
<table><tr>{head}</tr>{body}</table>
</body></html>
"""
        path = folder / f"report_{self.current_key()}.html"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(page, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Печать", f"Не удалось записать файл:\n{exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def refresh_theme(self) -> None:
        """Обновляет элементы после смены темы."""
        if hasattr(self, "page_header"):
            self.page_header.refresh_theme()


__all__ = ["ReportsTab"]
