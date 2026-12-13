"""
Вкладка «Выдача»: техника у пользователей.

Показывает активные связи «пользователь — техника». Одно устройство может
быть у нескольких пользователей, у пользователя — несколько устройств.
"""
from __future__ import annotations

from PyQt5.QtCore import QSortFilterProxyModel, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from ui.dialogs.assignment_dialog import AssignmentDialog
from ui.models.assignments_model import AssignmentsModel
from ui.widgets.search_widget import SearchLineEdit
from utils.errors import CmdbError
from utils.export import default_name, export_csv
from utils.fields import equipment_options
from utils.paths import app_dir
from utils.timeutil import to_local_text
from ui.tablefit import fit_columns


class AssignmentsTab(QWidget):
    """Активные выдачи техники пользователям."""

    recordsChanged = pyqtSignal()

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.model = AssignmentsModel(services.assignments, 2000)
        self.proxy = QSortFilterProxyModel(self)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        filter_row = QHBoxLayout()
        self.search = SearchLineEdit("Поиск по логину, ФИО или инвентарному номеру…")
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
        self.attach_button = QPushButton("Выдать")
        self.attach_button.setObjectName("primary")
        self.attach_button.clicked.connect(self.open_attach)

        self.detach_button = QPushButton("Отозвать")
        self.detach_button.setObjectName("danger")
        self.detach_button.clicked.connect(self.detach_selected)

        history_button = QPushButton("История выдач")
        history_button.setObjectName("secondary")
        history_button.clicked.connect(self.open_history)

        export_button = QPushButton("Экспорт CSV")
        export_button.setObjectName("secondary")
        export_button.clicked.connect(self.export_csv)

        for button in (
            self.attach_button,
            self.detach_button,
            history_button,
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
        root.addWidget(self.view, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает активные выдачи."""
        self.model.refresh(
            self.search.text().strip(), str(self.type_combo.currentData() or "")
        )
        fit_columns(self.view)
        self.hint.setText(
            f"Активных выдач: {self.model.rowCount()}. "
            "Одно устройство может быть выдано нескольким пользователям."
        )

    def selected_row(self) -> dict | None:
        indexes = self.view.selectionModel().selectedRows()
        if not indexes:
            return None
        source_index = self.proxy.mapToSource(indexes[0])
        return self.model.row_dict(source_index.row())

    def _require_row(self) -> dict | None:
        row = self.selected_row()
        if row is None:
            QMessageBox.information(self, "Выбор выдачи", "Выберите строку в таблице.")
        return row

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def open_attach(self) -> None:
        """Диалог выдачи техники пользователю."""
        dialog = AssignmentDialog(self.services, parent=self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()

    def detach_selected(self) -> None:
        """Отзыв выбранной выдачи."""
        row = self._require_row()
        if row is None:
            return
        question = (
            f"Отозвать {row['equipment_no']} у пользователя "
            f"{row['user_login']}?\nИстория сохранится."
        )
        if QMessageBox.question(self, "Отзыв техники", question) != QMessageBox.Yes:
            return
        try:
            self.services.assignments.detach_by_row(
                int(row["row_id"]), self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось отозвать", str(exc))
            return
        self.refresh()
        self.recordsChanged.emit()

    def open_history(self) -> None:
        """История выдач выбранного пользователя."""
        row = self._require_row()
        if row is None:
            return
        history = self.services.assignments.list_history(user_login=str(row["user_login"]))
        if not history:
            QMessageBox.information(self, "История", "Записей нет.")
            return
        lines = []
        for item in history:
            ended = to_local_text(str(item.get("valid_to") or "")) or "действует"
            lines.append(
                f"{to_local_text(str(item['valid_from']))} — {ended}: "
                f"{item['equipment_type']} {item['equipment_no']}"
            )
        box = QMessageBox(self)
        box.setWindowTitle(f"История выдач: {row['user_login']}")
        box.setText(f"Пользователь {row['user_login']}")
        box.setDetailedText("\n".join(lines))
        box.exec_()

    def export_csv(self) -> None:
        """Выгрузка активных выдач в CSV."""
        rows = self.model.rows
        if not rows:
            QMessageBox.information(self, "Экспорт", "Нет данных для выгрузки.")
            return
        prepared = []
        for row in rows:
            item = dict(row)
            item["valid_from"] = to_local_text(str(row.get("valid_from", "")))
            if item.get("valid_to"):
                item["valid_to"] = to_local_text(str(item["valid_to"]))
            prepared.append(item)

        columns = [(column.attr, column.header) for column in AssignmentsModel.COLUMNS]
        folder = (
            self.config.export_dir if self.config is not None else app_dir() / "exports"
        )
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Экспорт выдачи",
            str(folder / default_name("assignments", "csv")),
            "CSV (*.csv)",
        )
        if not path:
            return
        delimiter = self.config.csv_delimiter if self.config is not None else ";"
        encoding = self.config.csv_encoding if self.config is not None else "utf-8-sig"
        try:
            count = export_csv(path, columns, prepared, delimiter, encoding)
        except OSError as exc:
            QMessageBox.critical(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(
            self, "Экспорт завершён", f"Строк выгружено: {count}\n{path}"
        )
