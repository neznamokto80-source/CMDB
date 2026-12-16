"""
Раздел «Качество данных».

Показывает проблемы учёта списком: у техники нет серийного номера, нет
рабочего места, повторяется серийный номер, у РМ нет ответственного,
у пользователя нет техники, нет даты инвентаризации. Двойной клик открывает
карточку записи.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ui import style
from ui.design.theme import theme_manager
from ui.tablefit import fit_columns


class QualityTab(QWidget):
    """Список проблем в данных с переходом к записи."""

    #: Двойной клик: раздел и ключ записи.
    openRequested = pyqtSignal(str, str)

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.issues: list[dict] = []
        self._build_ui()
        theme_manager().themeChanged.connect(self.refresh_theme)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["Проблема", "Объект", "Ключ"])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.doubleClicked.connect(self._open_row)
        root.addWidget(self.table, 1)

        row = QHBoxLayout()
        refresh = QPushButton("Обновить")
        refresh.setObjectName("secondary")
        refresh.clicked.connect(self.refresh)
        row.addWidget(refresh)
        row.addStretch(1)
        root.addLayout(row)

    def refresh(self) -> None:
        """Перечитывает отчёт."""
        try:
            self.issues = self.services.quality.report()
        except Exception as exc:  # noqa: BLE001 - отчёт не должен падать
            self.issues = []
            self.hint.setText(f"Не удалось построить отчёт: {exc}")
            self.table.setRowCount(0)
            return

        self.table.setRowCount(len(self.issues))
        for row, issue in enumerate(self.issues):
            problem = QTableWidgetItem(str(issue["problem"]))
            problem.setForeground(style.error_color())
            problem.setData(Qt.UserRole, str(issue["entity"]))
            self.table.setItem(row, 0, problem)
            self.table.setItem(row, 1, QTableWidgetItem(str(issue["object"])))
            self.table.setItem(row, 2, QTableWidgetItem(str(issue["key"])))

        fit_columns(self.table)
        self.table.setColumnWidth(0, max(260, self.table.columnWidth(0)))
        total = len(self.issues)
        if total:
            self.hint.setText(
                f"Найдено проблем: {total}. Двойной клик открывает карточку. "
                "Список ограничен 200 строками на каждую проверку."
            )
        else:
            self.hint.setText(
                "Проблем нет: серийные номера, рабочие места, ответственные и "
                "даты инвентаризации заполнены."
            )

    def refresh_theme(self, *_args) -> None:
        """Обновляет цвет проблем после смены темы."""
        color = style.error_color()
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                item.setForeground(color)

    def _open_row(self, index) -> None:
        """Открывает карточку записи из строки отчёта."""
        row = index.row()
        problem = self.table.item(row, 0)
        key = self.table.item(row, 2)
        if problem is None or key is None:
            return
        entity = str(problem.data(Qt.UserRole) or "")
        if entity:
            self.openRequested.emit(entity, key.text())


__all__ = ["QualityTab"]
