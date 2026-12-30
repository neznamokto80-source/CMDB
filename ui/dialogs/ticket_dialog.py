"""Карточка тикета: реквизиты, КЕ, ход работ, вложения, история и цепочка."""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from services import AppServices
from services.itsm_service import (
    ACTIVITY_LABELS, ALLOWED_TRANSITIONS, PRIORITY_LABELS,
    STATUS_LABELS, TICKET_TYPES,
)
from utils.errors import CmdbError
from utils.timeutil import to_local_text


def _table(headers: list[str], parent=None) -> QTableWidget:
    view = QTableWidget(0, len(headers), parent)
    view.setHorizontalHeaderLabels(headers)
    view.setEditTriggers(QAbstractItemView.NoEditTriggers)
    view.setSelectionBehavior(QAbstractItemView.SelectRows)
    view.setSelectionMode(QAbstractItemView.SingleSelection)
    view.verticalHeader().setVisible(False)
    view.horizontalHeader().setStretchLastSection(True)
    return view


class TicketDialog(QDialog):
    """Карточка заявки, инцидента или изменения."""

    def __init__(self, services: AppServices, ticket_number: str,
                 parent=None):
        super().__init__(parent)
        self.services = services
        self.ticket_number = str(ticket_number or "").strip()
        self.ticket: dict | None = None
        self.setWindowTitle(f"Тикет {self.ticket_number}")
        self.resize(940, 680)
        self._build_ui()
        self.reload()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        self.title = QLabel("")
        self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.title)
        self.tabs = QTabWidget(self)
        root.addWidget(self.tabs, 1)

        # Реквизиты
        self.details = QWidget(self)
        layout = QVBoxLayout(self.details)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.info)
        form = QFormLayout()
        self.group_combo = QComboBox()
        self.assignee_combo = QComboBox()
        form.addRow("Рабочая группа", self.group_combo)
        form.addRow("Исполнитель", self.assignee_combo)
        self.priority_combo = QComboBox()
        for code, label in PRIORITY_LABELS.items():
            self.priority_combo.addItem(label, code)
        form.addRow("Приоритет", self.priority_combo)
        layout.addLayout(form)
        row = QHBoxLayout()
        self.take_button = QPushButton("Взять в работу")
        self.take_button.clicked.connect(self._take)
        self.assign_button = QPushButton("Назначить")
        self.assign_button.clicked.connect(self._assign)
        row.addWidget(self.take_button)
        row.addWidget(self.assign_button)
        layout.addLayout(row)
        self.status_combo = QComboBox()
        self.status_button = QPushButton("Сменить статус")
        self.status_button.clicked.connect(self._change_status)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Новый статус:"))
        row2.addWidget(self.status_combo, 1)
        row2.addWidget(self.status_button)
        layout.addLayout(row2)
        row3 = QHBoxLayout()
        self.escalate_button = QPushButton("Эскалировать в инцидент")
        self.escalate_button.clicked.connect(self._escalate)
        self.change_button = QPushButton("Создать изменение")
        self.change_button.clicked.connect(self._create_change)
        row3.addWidget(self.escalate_button)
        row3.addWidget(self.change_button)
        layout.addLayout(row3)
        layout.addStretch(1)
        self.tabs.addTab(self.details, "Реквизиты")

        # Связанные КЕ
        self.devices = QWidget(self)
        dev_layout = QVBoxLayout(self.devices)
        self.devices_table = _table(["Тип", "Инв. №", "Название"], self)
        dev_layout.addWidget(self.devices_table, 1)
        dev_row = QHBoxLayout()
        self.device_edit = QLineEdit()
        self.device_edit.setPlaceholderText("Инвентарный номер КЕ")
        add_dev = QPushButton("Добавить КЕ")
        add_dev.clicked.connect(self._add_device)
        remove_dev = QPushButton("Убрать КЕ")
        remove_dev.clicked.connect(self._remove_device)
        dev_row.addWidget(self.device_edit, 1)
        dev_row.addWidget(add_dev)
        dev_row.addWidget(remove_dev)
        dev_layout.addLayout(dev_row)
        self.tabs.addTab(self.devices, "Связанные КЕ")

        # Ход работ
        self.activities_page = QWidget(self)
        act_layout = QVBoxLayout(self.activities_page)
        self.activities_table = _table(
            ["Дата", "Автор", "Тип", "Сообщение", "Публично"], self
        )
        act_layout.addWidget(self.activities_table, 1)
        self.comment_edit = QTextEdit()
        self.comment_edit.setMaximumHeight(70)
        act_layout.addWidget(self.comment_edit)
        act_row = QHBoxLayout()
        self.public_check = QCheckBox("Видно заявителю")
        self.comment_button = QPushButton("Добавить запись")
        self.comment_button.clicked.connect(self._add_comment)
        act_row.addWidget(self.public_check)
        act_row.addStretch(1)
        act_row.addWidget(self.comment_button)
        act_layout.addLayout(act_row)
        self.tabs.addTab(self.activities_page, "Ход работ")

        # Вложения
        self.attach_page = QWidget(self)
        att_layout = QVBoxLayout(self.attach_page)
        self.attach_list = QListWidget()
        att_layout.addWidget(self.attach_list, 1)
        att_row = QHBoxLayout()
        self.caption_edit = QLineEdit()
        self.caption_edit.setPlaceholderText("Подпись к файлу")
        add_file = QPushButton("Приложить файл")
        add_file.clicked.connect(self._attach)
        att_row.addWidget(self.caption_edit, 1)
        att_row.addWidget(add_file)
        att_layout.addLayout(att_row)
        self.tabs.addTab(self.attach_page, "Вложения")

        # История версий
        self.history_page = QWidget(self)
        hist_layout = QVBoxLayout(self.history_page)
        self.history_table = _table(
            ["Действует с", "Действует по", "Статус", "Приоритет", "Автор"],
            self,
        )
        hist_layout.addWidget(self.history_table, 1)
        self.tabs.addTab(self.history_page, "История версий")

        # Цепочка связей
        self.chain_page = QWidget(self)
        chain_layout = QVBoxLayout(self.chain_page)
        self.chain_label = QLabel("")
        self.chain_label.setWordWrap(True)
        chain_layout.addWidget(self.chain_label)
        self.chain_list = QListWidget()
        self.chain_list.itemDoubleClicked.connect(self._open_chain_item)
        chain_layout.addWidget(self.chain_list, 1)
        self.tabs.addTab(self.chain_page, "Цепочка связей")

        close = QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close)
        root.addLayout(bottom)

    # ------------------------------------------------------------------ #
    #  Загрузка
    # ------------------------------------------------------------------ #
    def reload(self) -> None:
        itsm = self.services.itsm
        ticket = itsm.get_ticket(self.ticket_number)
        if ticket is None:
            QMessageBox.warning(self, "Тикет", "Тикет не найден.")
            return
        self.ticket = ticket
        editable = bool(getattr(self.services, "can_edit", True))
        self.title.setText(f"<h2 style='margin:0'>{ticket['ticket_number']} — "
                           f"{ticket.get('title') or ''}</h2>")
        status_label = STATUS_LABELS.get(str(ticket["status"]), str(ticket["status"]))
        type_label = TICKET_TYPES.get(str(ticket["ticket_type"]), ("", "", ""))[0]
        lines = [
            f"<b>Тип:</b> {type_label} · <b>Статус:</b> {status_label}",
            f"<b>Заявитель:</b> {ticket.get('requester_fio') or ticket.get('requester_login') or '—'}",
            f"<b>SLA до:</b> {ticket.get('sla_due_at') or '—'}"
            + (" · <b>ПРОСРОЧЕН</b>" if itsm.is_overdue(ticket) else ""),
        ]
        if str(ticket.get("status")) == "waiting":
            lines.append("<b>Заявка заморожена:</b> SLA на паузе")
        if ticket["ticket_type"] == "change":
            lines.append(f"<b>Риск:</b> {ticket.get('change_risk') or '—'}")
            lines.append(f"<b>План отката:</b> {ticket.get('rollback_plan') or '—'}")
        if ticket.get("resolution_summary"):
            lines.append(f"<b>Решение:</b> {ticket['resolution_summary']}")
        lines.append(f"<b>Описание:</b> {ticket.get('description') or '—'}")
        self.info.setText("<br>".join(lines))

        groups = itsm.list_groups()
        self.group_combo.clear()
        self.group_combo.addItem("—", None)
        for group in groups:
            self.group_combo.addItem(group["name"], int(group["group_id"]))
        self._select_data(self.group_combo, ticket.get("assignment_group_id"))
        assignees = itsm.group_assignees(ticket.get("assignment_group_id"))
        self.assignee_combo.clear()
        self.assignee_combo.addItem("—", "")
        for user in assignees:
            self.assignee_combo.addItem(
                user.get("full_name") or user["login"], user["login"]
            )
        self._select_data(self.assignee_combo, ticket.get("assignee_login") or "")
        self._select_data(self.priority_combo, ticket.get("priority"))

        self.status_combo.clear()
        for target in ALLOWED_TRANSITIONS.get(str(ticket["status"]), ()):
            self.status_combo.addItem(STATUS_LABELS.get(target, target), target)
        self.take_button.setEnabled(editable)
        self.assign_button.setEnabled(editable)
        self.status_button.setEnabled(editable and self.status_combo.count() > 0)
        self.priority_combo.setEnabled(editable)
        self.escalate_button.setVisible(
            editable and ticket["ticket_type"] == "interaction"
            and ticket["status"] != "escalated"
        )
        self.change_button.setVisible(
            editable and ticket["ticket_type"] == "incident"
        )

        # КЕ
        devices = itsm.list_devices(self.ticket_number)
        self.devices_table.setRowCount(len(devices))
        for index, item in enumerate(devices):
            values = [item.get("device_type") or "", item.get("inventory_no") or "",
                      item.get("name") or ""]
            for col, value in enumerate(values):
                self.devices_table.setItem(index, col, QTableWidgetItem(str(value)))
        self.device_edit.setEnabled(editable)

        # Ход работ
        acts = itsm.list_activities(self.ticket_number)
        self.activities_table.setRowCount(len(acts))
        for index, item in enumerate(acts):
            values = [
                to_local_text(item.get("created_at") or ""),
                item.get("author_login") or "",
                ACTIVITY_LABELS.get(str(item.get("activity_type")),
                                    str(item.get("activity_type"))),
                item.get("message") or "",
                "да" if int(item.get("is_public") or 0) else "нет",
            ]
            for col, value in enumerate(values):
                self.activities_table.setItem(index, col, QTableWidgetItem(str(value)))
        self.comment_edit.setEnabled(editable)
        self.public_check.setEnabled(editable)
        self.comment_button.setEnabled(editable)

        # Вложения
        self.attach_list.clear()
        for item in self.services.attachments.list("tickets", self.ticket_number):
            self.attach_list.addItem(
                f"{item['file_name']} — {item.get('caption') or ''}"
            )

        # История
        versions = itsm.ticket_history(self.ticket_number)
        self.history_table.setRowCount(len(versions))
        for index, item in enumerate(versions):
            values = [
                to_local_text(item.get("valid_from") or ""),
                to_local_text(item.get("valid_to") or "") or "—",
                STATUS_LABELS.get(str(item.get("status")),
                                  str(item.get("status") or "")),
                PRIORITY_LABELS.get(str(item.get("priority")),
                                    str(item.get("priority") or "")),
                item.get("created_by") or "",
            ]
            for col, value in enumerate(values):
                self.history_table.setItem(index, col, QTableWidgetItem(str(value)))

        # Цепочка
        chain = itsm.chain(self.ticket_number)
        self.chain_list.clear()
        path = chain.get("path") or []
        self.chain_label.setText(
            " → ".join(
                f"{item['ticket_number']} "
                f"({STATUS_LABELS.get(str(item['status']), str(item['status']))})"
                for item in path
            ) or self.ticket_number
        )
        for item in path:
            self._add_chain_item(item, 0)
        for child in chain.get("children") or []:
            self._add_chain_child(child, 0)

    @staticmethod
    def _select_data(combo: QComboBox, value) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _add_chain_item(self, item: dict, level: int) -> None:
        text = ("  " * level + f"{item['ticket_number']} — "
                f"{STATUS_LABELS.get(str(item['status']), str(item['status']))} "
                f"({item.get('title') or ''})")
        row = self.chain_list.count()
        self.chain_list.addItem(text)
        self.chain_list.item(row).setData(Qt.UserRole, item["ticket_number"])

    def _add_chain_child(self, item: dict, level: int) -> None:
        self._add_chain_item(item, level + 1)
        for child in item.get("children") or []:
            self._add_chain_child(child, level + 1)

    def _open_chain_item(self, widget) -> None:
        number = widget.data(Qt.UserRole)
        if not number or number == self.ticket_number:
            return
        TicketDialog(self.services, str(number), self).exec_()

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def _run(self, action) -> None:
        try:
            action()
        except CmdbError as exc:
            QMessageBox.warning(self, "Тикет", str(exc))
            return
        self.reload()

    def _take(self) -> None:
        self._run(lambda: self.services.itsm.take(
            self.ticket_number, self.services.user
        ))

    def _assign(self) -> None:
        group = self.group_combo.currentData()
        login = self.assignee_combo.currentData() or ""

        def action() -> None:
            self.services.itsm.assign(
                self.ticket_number, group_id=group, assignee_login=str(login)
            )
            changes: dict = {"priority": self.priority_combo.currentData()}
            if self.ticket and self.ticket.get("priority") != changes["priority"]:
                self.services.itsm.update_ticket(self.ticket_number, changes)

        self._run(action)

    def _change_status(self) -> None:
        target = self.status_combo.currentData()
        if not target:
            return
        self._run(lambda: self.services.itsm.change_status(
            self.ticket_number, str(target), user=self.services.user
        ))

    def _escalate(self) -> None:
        try:
            created = self.services.itsm.escalate_to_incident(
                self.ticket_number, user=self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Тикет", str(exc))
            return
        self.reload()
        TicketDialog(self.services, str(created["ticket_number"]), self).exec_()

    def _create_change(self) -> None:
        try:
            created = self.services.itsm.create_change(
                self.ticket_number, user=self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Тикет", str(exc))
            return
        self.reload()
        TicketDialog(self.services, str(created["ticket_number"]), self).exec_()

    def _add_comment(self) -> None:
        text = self.comment_edit.toPlainText().strip()
        if not text:
            return

        def action() -> None:
            self.services.itsm.add_activity(
                self.ticket_number, text, is_public=self.public_check.isChecked()
            )
            self.comment_edit.clear()

        self._run(action)

    def _add_device(self) -> None:
        value = self.device_edit.text().strip()
        if not value:
            return
        self._run(lambda: self.services.itsm.add_device(
            self.ticket_number, value
        ))
        self.device_edit.clear()

    def _remove_device(self) -> None:
        row = self.devices_table.currentRow()
        if row < 0:
            return
        item = self.devices_table.item(row, 1)
        if item is None:
            return
        self._run(lambda: self.services.itsm.remove_device(
            self.ticket_number, item.text()
        ))

    def _attach(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "Приложить файл", "",
            "Все файлы (*.*)",
        )
        if not path:
            return
        try:
            self.services.attachments.add(
                "tickets", self.ticket_number, Path(path),
                self.caption_edit.text().strip(), self.services.user,
                file_name=Path(path).name,
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Вложение", str(exc))
            return
        self.caption_edit.clear()
        self.reload()
