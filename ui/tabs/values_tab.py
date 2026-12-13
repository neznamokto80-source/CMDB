"""
Раздел «Справочники → Значения».

Кабинеты, КЕ, модели и другие значения, которые подсказываются в формах.
Значение можно переименовать — сразу во всех записях, — или удалить, если
его никто не использует.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ui.tablefit import fit_columns




class ValuesTab(QWidget):
    """Справочник значений атрибутов."""

    recordsChanged = pyqtSignal()

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.items: list[dict] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Значения подсказываются в формах и фильтрах. Переименование "
            "меняет значение сразу во всех актуальных записях; история "
            "изменений сохраняется."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(
            ["Атрибут", "Значение", "Записей", "Применимо к"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        root.addWidget(self.table, 1)

        row = QHBoxLayout()
        refresh = QPushButton("Обновить")
        refresh.setObjectName("secondary")
        refresh.clicked.connect(self.refresh)
        rename = QPushButton("Переименовать")
        rename.setObjectName("primary")
        rename.clicked.connect(self.rename_value)
        delete = QPushButton("Удалить")
        delete.setObjectName("danger")
        delete.clicked.connect(self.delete_value)
        row.addWidget(refresh)
        row.addWidget(rename)
        row.addWidget(delete)
        row.addStretch(1)
        root.addLayout(row)

    def refresh(self) -> None:
        """Перечитывает справочник."""
        try:
            self.items = self.services.values_dict.items()
        except Exception as exc:  # noqa: BLE001 - раздел не должен падать
            self.items = []
            QMessageBox.warning(self, "Значения", f"Не удалось прочитать: {exc}")
            return
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            values = (
                str(item.get("title") or item.get("code") or ""),
                str(item["value"]),
                str(item["total"]),
                str(item.get("applies_text") or ""),
            )
            for column, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if column == 0:
                    cell.setData(Qt.UserRole, item)
                self.table.setItem(row, column, cell)
        fit_columns(self.table)
        self.table.setColumnWidth(2, max(180, self.table.columnWidth(2)))

    def _selected(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        return item.data(Qt.UserRole) if item is not None else None

    def rename_value(self) -> None:
        """Переименовывает значение во всех записях."""
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Значения", "Выберите строку.")
            return
        code = str(item["code"])
        old = str(item["value"])
        title = str(item.get("title") or code)
        text, ok = QInputDialog.getText(
            self,
            "Переименовать значение",
            f"{title}\nБыло: {old}\nНовое значение:",
            text=old,
        )
        if not ok:
            return
        new = str(text or "").strip()
        if not new or new == old:
            return
        try:
            updated = self.services.values_dict.rename_code(code, old, new)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Значения", f"Не удалось переименовать: {exc}")
            return
        self.refresh()
        self.recordsChanged.emit()
        QMessageBox.information(
            self,
            "Значения",
            f"Значение изменено. Записей обновлено: {updated}.",
        )

    def delete_value(self) -> None:
        """Удаляет неиспользуемое значение."""
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Значения", "Выберите строку.")
            return
        code = str(item["code"])
        value = str(item["value"])
        if QMessageBox.question(
            self,
            "Удалить значение",
            f"Удалить значение «{value}» из справочника?",
        ) != QMessageBox.Yes:
            return
        if not self.services.values_dict.delete_code(code, value):
            QMessageBox.warning(
                self,
                "Значения",
                "Значение использует хотя бы одна запись. Сначала переименуйте "
                "его или измените записи.",
            )
            return
        self.refresh()
        self.recordsChanged.emit()


__all__ = ["ValuesTab"]
