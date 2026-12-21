"""Совместимые картриджи принтера: список моделей у выбранного принтера."""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from utils.errors import CmdbError
from ui.tablefit import fit_columns


class PrinterCartridgesDialog(QDialog):
    """Модели картриджей, совместимые с одним принтером."""

    def __init__(self, services, printer_no: str, parent=None):
        super().__init__(parent)
        self.services = services
        self.printer_no = str(printer_no or "").strip().upper()
        self.setWindowTitle(f"Совместимые картриджи: {self.printer_no}")
        # Окно по содержимому: длинный список моделей не прячется.
        self.setMinimumSize(520, 420)
        self.resize(620, 500)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Укажите модели картриджей, которые подходят к этому принтеру. "
            "При замене картриджа в обслуживании будут видны только они."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.table = QTableWidget(0, 1, self)
        self.table.setHorizontalHeaderLabels(["Модель картриджа"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setMinimumSectionSize(140)
        self.table.setMinimumHeight(220)
        root.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QComboBox.NoInsert)
        self.model_combo.lineEdit().setPlaceholderText(
            "Модель: выберите или введите новую"
        )
        for model in self.services.maintenance.cartridge_models():
            self.model_combo.addItem(model, model)
        self.model_combo.setEditText("")
        self.model_combo.setMinimumWidth(240)
        row.addWidget(self.model_combo, 1)
        add_button = QPushButton("Добавить")
        add_button.setObjectName("primary")
        add_button.clicked.connect(self._add)
        remove_button = QPushButton("Удалить")
        remove_button.setObjectName("danger")
        remove_button.clicked.connect(self._remove)
        close_button = QPushButton("Закрыть")
        close_button.setObjectName("secondary")
        close_button.clicked.connect(self.accept)
        row.addWidget(add_button)
        row.addWidget(remove_button)
        row.addWidget(close_button)
        root.addLayout(row)

    def models(self) -> list[str]:
        """Текущие совместимые модели принтера."""
        return list(
            self.services.maintenance.cartridge_models(
                "printer", self.printer_no
            )
        )

    def refresh(self) -> None:
        models = self.models()
        self.table.setRowCount(len(models))
        for index, model in enumerate(models):
            self.table.setItem(index, 0, QTableWidgetItem(model))
        self.table.resizeRowsToContents()
        fit_columns(self.table)

    def _select_model(self, model: str, fallback_row: int = -1) -> None:
        """Выделяет модель в таблице и прокручивает к ней список."""
        if not self.table.rowCount():
            self.table.clearSelection()
            return
        row = fallback_row
        for index in range(self.table.rowCount()):
            item = self.table.item(index, 0)
            if item is not None and item.text() == model:
                row = index
                break
        if row < 0:
            row = self.table.rowCount() - 1
        row = max(0, min(row, self.table.rowCount() - 1))
        self.table.selectRow(row)
        item = self.table.item(row, 0)
        if item is not None:
            self.table.scrollToItem(item, QAbstractItemView.PositionAtCenter)

    def _save(self, models: list[str]) -> bool:
        try:
            self.services.maintenance.set_printer_cartridges(
                self.printer_no, models, user=self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Совместимые картриджи", str(exc))
            return False
        self.refresh()
        return True

    def _add(self) -> None:
        model = self.model_combo.currentText().strip()
        if not model:
            QMessageBox.information(
                self, "Совместимые картриджи", "Укажите модель картриджа."
            )
            return
        models = self.models()
        if model in models:
            QMessageBox.information(
                self, "Совместимые картриджи",
                "Эта модель уже есть в списке принтера.",
            )
            return
        if self._save(models + [model]):
            # Новая модель сразу видна и выделена в списке.
            self._select_model(model)
            self.model_combo.setEditText("")

    def _remove(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(
                self, "Совместимые картриджи", "Выберите модель."
            )
            return
        removed_row = rows[0].row()
        item = self.table.item(removed_row, 0)
        model = item.text() if item is not None else ""
        models = [value for value in self.models() if value != model]
        if self._save(models):
            self._select_model("", fallback_row=removed_row)


__all__ = ["PrinterCartridgesDialog"]
