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
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from ui import style
from ui.design import icons as design_icons
from ui.design.widgets import Card, EmptyState, PageHeader, make_button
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
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader(
            "Черновики", "Неполные записи всех разделов", self
        )
        root.addWidget(self.page_header)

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
        self.open_button = make_button("Открыть", "primary", parent=self)
        self.open_button.clicked.connect(self.open_selected)
        self.delete_button = make_button("Удалить", "danger", parent=self)
        self.delete_button.clicked.connect(self.delete_selected)
        self.refresh_button = make_button("Обновить", "secondary", parent=self)
        self.refresh_button.clicked.connect(self.refresh)
        actions.addWidget(self.open_button)
        actions.addWidget(self.delete_button)
        actions.addWidget(self.refresh_button)
        actions.addStretch(1)
        root.addLayout(actions)

        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)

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
        table_layout.addWidget(self.table, 1)

        self.empty_state = EmptyState("Черновиков нет.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)

        root.addWidget(table_card, 1)

        # Совместимость со старым интерфейсом: метка пустого состояния.
        self.empty_label = QLabel("Черновиков нет.")
        self.empty_label.setObjectName("hint")
        self.empty_label.setVisible(False)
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
        empty = not self._rows
        self.empty_state.setVisible(empty)
        self.empty_label.setVisible(False)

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

    def refresh_theme(self) -> None:
        """Обновляет иконки после смены темы."""
        for button in (self.open_button, self.delete_button, self.refresh_button):
            if hasattr(button, "refresh_theme"):
                button.refresh_theme()
        if hasattr(self, "page_header"):
            self.page_header.refresh_theme()


__all__ = ["DraftsTab"]
