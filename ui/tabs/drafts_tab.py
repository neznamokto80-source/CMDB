"""
Раздел «Черновики»: неполные записи, сохранённые отдельно.

Черновик не показывается в своём разделе, пока не заполнен. Из этого списка
его открывают, дополняют и сохраняют обычной кнопкой «Сохранить» — тогда
признак черновика снимается, и запись уходит в свой раздел.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from ui import style
from ui.design import icons as design_icons
from utils.errors import CmdbError
from utils.timeutil import to_local_text
from utils.validators import STATUS_LABELS

#: Колонки списка черновиков.
COLUMNS = ("Раздел", "Номер", "Название", "Статус", "Изменено")
#: Высота строки таблицы.
ROW_HEIGHT = 34


class DraftsTab(QWidget):
    """Список черновиков всех разделов с открытием и удалением."""

    #: Запрос открыть карточку черновика (сущность, ключ).
    openRequested = pyqtSignal(str, str)
    #: Данные изменились: обновить счётчики и журнал.
    recordsChanged = pyqtSignal()

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self._rows: list[dict] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        hint = QLabel(
            "Неполные записи хранятся отдельно и не попадают в свои разделы. "
            "Откройте черновик, заполните поля и нажмите «Сохранить» — "
            "запись перейдёт в свой раздел."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.open_button = QPushButton("Открыть")
        self.open_button.setObjectName("primary")
        self.open_button.clicked.connect(self.open_selected)
        self.delete_button = QPushButton("Удалить")
        self.delete_button.setObjectName("danger")
        self.delete_button.clicked.connect(self.delete_selected)
        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.setObjectName("secondary")
        self.refresh_button.clicked.connect(self.refresh)
        actions.addWidget(self.open_button)
        actions.addWidget(self.delete_button)
        actions.addWidget(self.refresh_button)
        actions.addStretch(1)
        root.addLayout(actions)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("overview_table")
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.doubleClicked.connect(lambda _index: self.open_selected())
        root.addWidget(self.table, 1)

        self.empty_label = QLabel("Черновиков нет.")
        self.empty_label.setObjectName("hint")
        root.addWidget(self.empty_label)
        self.apply_role()

    def apply_role(self) -> None:
        """Кнопка удаления доступна только ролям с правом правки."""
        editable = bool(getattr(self.services, "can_edit", True))
        self.delete_button.setEnabled(editable)

    def refresh(self) -> None:
        """Перечитывает список черновиков из базы."""
        try:
            self._rows = self.services.drafts.list_drafts()
        except Exception:  # noqa: BLE001 - раздел не должен ронять окно
            self._rows = []
        self.table.setRowCount(len(self._rows))
        for row_index, row in enumerate(self._rows):
            status = str(row.get("status") or "")
            values = (
                str(row.get("section") or ""),
                str(row.get("key") or ""),
                str(row.get("title") or "—"),
                STATUS_LABELS.get(status, status),
                to_local_text(str(row.get("changed_at") or ""))
                if row.get("changed_at") else "",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setIcon(design_icons.get_icon("file-text"))
                if column == 3:
                    item.setData(Qt.UserRole, status)
                item.setToolTip(value)
                self.table.setItem(row_index, column, item)
        self.empty_label.setVisible(not self._rows)

    def _selected(self) -> dict | None:
        index = self.table.currentRow()
        if 0 <= index < len(self._rows):
            return self._rows[index]
        return None

    def open_selected(self) -> bool:
        """Открывает карточку выбранного черновика."""
        row = self._selected()
        if row is None:
            QMessageBox.information(self, "Черновики", "Выберите черновик.")
            return False
        self.openRequested.emit(str(row.get("entity")), str(row.get("key")))
        return True

    def delete_selected(self) -> bool:
        """Удаляет выбранный черновик после подтверждения."""
        if not getattr(self.services, "can_edit", True):
            QMessageBox.information(self, "Доступ", "Роль не даёт права на правку.")
            return False
        row = self._selected()
        if row is None:
            QMessageBox.information(self, "Черновики", "Выберите черновик.")
            return False
        answer = QMessageBox.question(
            self,
            "Удалить черновик",
            f"Удалить черновик «{row.get('key')}» из раздела "
            f"«{row.get('section')}»?",
        )
        if answer != QMessageBox.Yes:
            return False
        try:
            self.services.entity_service(str(row.get("entity"))).soft_delete(
                str(row.get("key")), self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось удалить", str(exc))
            return False
        self.refresh()
        self.recordsChanged.emit()
        return True

    def showEvent(self, event) -> None:  # noqa: N802 - имя из Qt
        super().showEvent(event)
        self.refresh()


__all__ = ["DraftsTab"]
