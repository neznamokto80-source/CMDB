"""
Диалог «Обслуживание техники»: журнал работ и новая запись.

Поля: дата, вид работ, описание, исполнитель и стоимость. Записи не
переписываются: ошибочную строку можно удалить, остальные остаются.
"""
from __future__ import annotations

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from services.maintenance_service import KINDS
from utils.errors import CmdbError, ValidationError
from ui.tablefit import fit_columns


class MaintenanceDialog(QDialog):
    """Журнал обслуживания одного устройства."""

    def __init__(self, services, equipment_type: str, equipment_no: str,
                 title: str = "", parent=None):
        super().__init__(parent)
        self.services = services
        self.equipment_type = equipment_type
        self.equipment_no = equipment_no
        self.setWindowTitle(f"Обслуживание: {title or equipment_no}")
        self.resize(760, 520)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(
            ["Дата", "Вид работ", "Описание", "Исполнитель", "Стоимость", "Автор"]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table, 1)

        group = QGroupBox("Новая запись")
        form = QFormLayout(group)
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        self.date_edit.setDate(QDate.currentDate())
        form.addRow("Дата работ", self.date_edit)

        self.kind_combo = QComboBox()
        for value, label in KINDS:
            self.kind_combo.addItem(label, value)
        form.addRow("Вид работ", self.kind_combo)

        self.description_edit = QLineEdit()
        self.description_edit.setPlaceholderText("Что сделали")
        form.addRow("Описание", self.description_edit)

        self.performed_edit = QLineEdit()
        self.performed_edit.setPlaceholderText("Кто выполнил")
        form.addRow("Исполнитель", self.performed_edit)

        self.cost_edit = QLineEdit()
        self.cost_edit.setPlaceholderText("0,00")
        form.addRow("Стоимость, ₽", self.cost_edit)
        root.addWidget(group)

        buttons = QHBoxLayout()
        add_button = QPushButton("Добавить запись")
        add_button.setObjectName("primary")
        add_button.clicked.connect(self._add)
        remove_button = QPushButton("Удалить запись")
        remove_button.setObjectName("danger")
        remove_button.clicked.connect(self._remove)
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(add_button)
        buttons.addWidget(remove_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает журнал работ."""
        jobs = self.services.maintenance.jobs(self.equipment_type, self.equipment_no)
        self.table.setRowCount(len(jobs))
        for row, job in enumerate(jobs):
            values = (
                str(job.get("job_date") or ""),
                str(job.get("kind_label") or ""),
                str(job.get("description") or ""),
                str(job.get("performed_by") or ""),
                "" if job.get("cost") is None else f"{job['cost']:.2f}",
                str(job.get("created_by") or ""),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(0x0100, int(job["job_id"]))  # Qt.UserRole
                self.table.setItem(row, column, item)
        fit_columns(self.table)

    def _add(self) -> None:
        """Добавляет запись журнала."""
        try:
            self.services.maintenance.add(
                self.equipment_type,
                self.equipment_no,
                self.date_edit.date().toString("dd.MM.yyyy"),
                str(self.kind_combo.currentData()),
                self.description_edit.text(),
                self.cost_edit.text(),
                self.performed_edit.text(),
            )
        except ValidationError as exc:
            QMessageBox.warning(self, "Проверьте данные", exc.message)
            return
        except CmdbError as exc:
            QMessageBox.warning(self, "Обслуживание", str(exc))
            return
        self.description_edit.clear()
        self.cost_edit.clear()
        self.refresh()

    def _remove(self) -> None:
        """Удаляет выбранную запись журнала."""
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, "Обслуживание", "Выберите запись.")
            return
        item = self.table.item(rows[0].row(), 0)
        job_id = item.data(0x0100) if item is not None else None
        if job_id is None:
            return
        if QMessageBox.question(
            self, "Обслуживание", "Удалить запись из журнала работ?"
        ) != QMessageBox.Yes:
            return
        self.services.maintenance.remove(int(job_id))
        self.refresh()


__all__ = ["MaintenanceDialog"]
