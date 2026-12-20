"""Пакетное создание учётных записей из пользователей CMDB."""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from PyQt5.QtCore import Qt

from utils.errors import CmdbError


class CreateAccountsDialog(QDialog):
    """Предпросмотр и создание учётных записей requester."""

    def __init__(self, services, users, parent=None):
        super().__init__(parent)
        self.services = services
        self.users = list(users or [])
        self.plan = services.auth.plan_accounts_for_users(self.users)
        self.created: list[dict] = []
        self.setWindowTitle("Создание учётных записей")
        self.resize(760, 420)
        self._build_ui()
        self._show_preview()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.hint = QLabel(
            "Будут созданы учётные записи с ролью «запрашивающий». "
            "Логины берутся из карточки пользователя, при пустом логине — "
            "транслит ФИО. Временный пароль показывается один раз."
        )
        self.hint.setWordWrap(True)
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(
            ["Логин", "ФИО", "Подразделение", "Статус / пароль"]
        )
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.create_button = QPushButton("Создать")
        self.create_button.setObjectName("primary")
        self.create_button.clicked.connect(self._create)
        self.close_button = QPushButton("Закрыть")
        self.close_button.setObjectName("secondary")
        self.close_button.clicked.connect(self.accept)
        buttons.addStretch(1)
        buttons.addWidget(self.create_button)
        buttons.addWidget(self.close_button)
        root.addLayout(buttons)

    def _show_preview(self) -> None:
        self.table.setRowCount(len(self.plan))
        for row, entry in enumerate(self.plan):
            self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("login") or "")))
            self.table.setItem(row, 1, QTableWidgetItem(str(entry.get("full_name") or "")))
            self.table.setItem(row, 2, QTableWidgetItem(str(entry.get("department") or "")))
            status = "Создаётся"
            if entry.get("status") == "skip":
                status = f"Пропуск: {entry.get('reason') or 'уже есть'}"
            self.table.setItem(row, 3, QTableWidgetItem(status))

    def _create(self) -> None:
        self.create_button.setEnabled(False)
        try:
            result = self.services.auth.create_accounts_for_users(
                self.users, actor=getattr(self.services, "user", "") or "admin"
            )
        except CmdbError as exc:
            self.create_button.setEnabled(True)
            from PyQt5.QtWidgets import QMessageBox

            QMessageBox.warning(self, "Учётные записи", str(exc))
            return
        self.created = list(result.get("created") or [])
        skipped = list(result.get("skipped") or [])
        by_user = {
            int(item.get("user_id")): item for item in self.created
        }
        self.table.setRowCount(len(self.plan))
        for row, entry in enumerate(self.plan):
            uid = int(entry.get("user_id"))
            if uid in by_user:
                item = by_user[uid]
                password = str(item.get("password") or "")
                status = f"Создано: {password}"
            else:
                skip = next(
                    (x for x in skipped if int(x.get("user_id")) == uid), entry
                )
                status = f"Пропуск: {skip.get('reason') or 'уже есть'}"
            self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("login") or "")))
            self.table.setItem(row, 1, QTableWidgetItem(str(entry.get("full_name") or "")))
            self.table.setItem(row, 2, QTableWidgetItem(str(entry.get("department") or "")))
            self.table.setItem(row, 3, QTableWidgetItem(status))
        self.hint.setText(
            "Учётные записи созданы. Временные пароли показаны один раз и "
            "больше не будут доступны. Пользователь должен сменить пароль "
            "при первом входе."
        )
