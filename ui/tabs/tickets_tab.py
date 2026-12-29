"""Раздел «Заявки и изменения»: список тикетов и быстрые фильтры."""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from services import AppServices
from ui.design.widgets import FlowLayout
from services.itsm_service import (
    PRIORITY_LABELS, STATUS_LABELS, TICKET_TYPES,
)
from ui.dialogs.ticket_dialog import TicketDialog
from utils.timeutil import to_local_text


class TicketsTab(QWidget):
    """Список заявок, инцидентов и изменений с быстрыми фильтрами."""

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.items: list[dict] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        quick_container = QWidget(self)
        quick = FlowLayout(quick_container, margin=0, spacing=6)
        self.mine_button = QPushButton("Мои тикеты")
        self.mine_button.clicked.connect(self.refresh)
        self.group_button = QPushButton("Тикеты моих групп (неназначенные)")
        self.group_button.clicked.connect(self.refresh)
        self.overdue_button = QPushButton("Просроченные SLA")
        self.overdue_button.clicked.connect(self.refresh)
        self.create_button = QPushButton("Создать тикет")
        self.create_button.setObjectName("primary")
        self.create_button.clicked.connect(self._create)
        for button in (self.mine_button, self.group_button,
                       self.overdue_button):
            button.setCheckable(True)
        quick.addWidget(self.mine_button)
        quick.addWidget(self.group_button)
        quick.addWidget(self.overdue_button)
        quick.addWidget(self.create_button)
        root.addWidget(quick_container)

        filters = QHBoxLayout()
        self.type_combo = QComboBox()
        self.type_combo.addItem("Все типы", "")
        for code, info in TICKET_TYPES.items():
            self.type_combo.addItem(info[0], code)
        self.status_combo = QComboBox()
        self.status_combo.addItem("Все статусы", "")
        for code, label in STATUS_LABELS.items():
            self.status_combo.addItem(label, code)
        self.device_edit = QLineEdit()
        self.device_edit.setPlaceholderText("КЕ: инвентарный номер")
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск по номеру и названию")
        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.clicked.connect(self.refresh)
        self.type_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        self.status_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        self.search_edit.returnPressed.connect(self.refresh)
        self.device_edit.returnPressed.connect(self.refresh)
        filters.addWidget(self.type_combo)
        filters.addWidget(self.status_combo)
        filters.addWidget(self.device_edit, 1)
        filters.addWidget(self.search_edit, 1)
        filters.addWidget(self.refresh_button)
        root.addLayout(filters)

        self.table = QTableWidget(0, 8, self)
        self.table.setHorizontalHeaderLabels([
            "Номер", "Тип", "Название", "Статус", "Приоритет",
            "Группа", "Исполнитель", "SLA до",
        ])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.doubleClicked.connect(lambda _index: self.open_selected())
        root.addWidget(self.table, 1)

        self.hint = QPushButton("Открыть карточку")
        self.hint.clicked.connect(self.open_selected)
        bottom_container = QWidget(self)
        bottom = FlowLayout(bottom_container, margin=0, spacing=6)
        bottom.addWidget(self.hint)
        root.addWidget(bottom_container)

    def _read_only(self) -> bool:
        return not bool(getattr(self.services, "can_edit", True))

    def refresh(self) -> None:
        login = str(self.services.user or "")
        itsm = self.services.itsm
        self.items = itsm.list_tickets(
            ticket_type=str(self.type_combo.currentData() or ""),
            status=str(self.status_combo.currentData() or ""),
            mine_login=login if self.mine_button.isChecked() else "",
            my_groups_unassigned_login=(
                login if self.group_button.isChecked() else ""
            ),
            overdue=self.overdue_button.isChecked(),
            device=self.device_edit.text().strip(),
            search=self.search_edit.text().strip(),
        )
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            values = [
                item["ticket_number"],
                TICKET_TYPES.get(str(item["ticket_type"]), ("", "", ""))[0],
                item.get("title") or "",
                STATUS_LABELS.get(str(item.get("status")),
                                  str(item.get("status") or "")),
                PRIORITY_LABELS.get(str(item.get("priority")),
                                    str(item.get("priority") or "")),
                item.get("assignment_group_name") or "",
                item.get("assignee_login") or "",
                to_local_text(item.get("sla_due_at") or ""),
            ]
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(str(value)))
        self.create_button.setEnabled(not self._read_only())
        self.hint.setEnabled(bool(self.items))

    def open_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.items):
            return
        TicketDialog(
            self.services, str(self.items[row]["ticket_number"]), self
        ).exec_()
        self.refresh()

    def _create(self) -> None:
        if self._read_only():
            return
        from ui.dialogs.ticket_create_dialog import TicketCreateDialog
        dialog = TicketCreateDialog(self.services, self)
        if dialog.exec_() == dialog.Accepted and dialog.created_number:
            TicketDialog(self.services, dialog.created_number, self).exec_()
        self.refresh()
