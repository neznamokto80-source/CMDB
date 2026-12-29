"""Диалог настроек портала заявителя и ITSM.

Настройки хранятся в config.json, секция portal. Диалог не делает сетевых
вызовов: проверка базы ITSM читает только локальный файл SQLite.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class PortalSettingsDialog(QDialog):
    """Настройки портала заявителя и ITSM."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Настройки портала заявителя")
        self.setMinimumWidth(620)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Портал заявителя работает в веб-версии. Здесь задаются "
            "параметры портала и ITSM. После смены настроек перезапустите "
            "веб-службу."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        root.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(8)
        root.addLayout(form)

        section = config.section("portal") if hasattr(config, "section") else {}
        if not isinstance(section, dict):
            section = {}

        # Включение портала.
        self.enabled_box = QCheckBox("Портал заявителя включён")
        self.enabled_box.setChecked(
            bool(section.get("enabled", True))
        )
        form.addRow("Портал", self.enabled_box)

        # База ITSM.
        db_row = QHBoxLayout()
        self.itsm_db_edit = QLineEdit()
        self.itsm_db_edit.setObjectName("itsm_db_edit")
        self.itsm_db_edit.setPlaceholderText("data/itsm.db")
        db_value = section.get("db")
        if db_value:
            self.itsm_db_edit.setText(str(db_value))
        else:
            try:
                self.itsm_db_edit.setText(str(config.itsm_db_path))
            except Exception:  # noqa: BLE001
                self.itsm_db_edit.setText("")
        self.portal_db_edit = self.itsm_db_edit
        self.db_edit = self.itsm_db_edit
        self.database_edit = self.itsm_db_edit
        db_row.addWidget(self.itsm_db_edit, 1)
        browse = QPushButton("Обзор…")
        browse.clicked.connect(self._browse_db)
        db_row.addWidget(browse)
        db_widget = QWidget()
        db_widget.setLayout(db_row)
        form.addRow("База ITSM", db_widget)

        # Адрес и порт веб-сервера портала.
        self.host_edit = QLineEdit(str(section.get("host", "127.0.0.1")))
        self.host_edit.setObjectName("host_edit")
        self.host_edit.setPlaceholderText("127.0.0.1")
        form.addRow("Адрес сервера", self.host_edit)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(0, 65535)
        try:
            self.port_spin.setValue(int(section.get("port", 8000)))
        except (TypeError, ValueError):
            self.port_spin.setValue(8000)
        self.port_spin.setObjectName("port_spin")
        form.addRow("Порт сервера", self.port_spin)

        # Срок действия сессии.
        self.session_spin = QSpinBox()
        self.session_spin.setRange(1, 10080)
        try:
            self.session_spin.setValue(int(section.get("session_minutes", 480)))
        except (TypeError, ValueError):
            self.session_spin.setValue(480)
        self.session_spin.setObjectName("session_spin")
        form.addRow("Сессия, минут", self.session_spin)

        # Разрешённые типы заявок.
        types = section.get("ticket_types", ["interaction", "incident", "change"])
        if not isinstance(types, list):
            types = ["interaction", "incident", "change"]
        types_set = set(str(x) for x in types)
        types_row = QHBoxLayout()
        self.type_interaction_box = QCheckBox("Взаимодействие (HD)")
        self.type_interaction_box.setChecked("interaction" in types_set)
        self.type_interaction_box.setObjectName("type_interaction_box")
        self.ticket_type_interaction_box = self.type_interaction_box
        types_row.addWidget(self.type_interaction_box)

        self.type_incident_box = QCheckBox("Инцидент (INC)")
        self.type_incident_box.setChecked("incident" in types_set)
        self.type_incident_box.setObjectName("type_incident_box")
        self.ticket_type_incident_box = self.type_incident_box
        types_row.addWidget(self.type_incident_box)

        self.type_change_box = QCheckBox("Изменение (CHG)")
        self.type_change_box.setChecked("change" in types_set)
        self.type_change_box.setObjectName("type_change_box")
        self.ticket_type_change_box = self.type_change_box
        types_row.addWidget(self.type_change_box)
        types_widget = QWidget()
        types_widget.setLayout(types_row)
        form.addRow("Типы заявок", types_widget)

        # Папка вложений.
        self.attachments_dir_edit = QLineEdit(
            str(section.get("attachments_dir", "data/attachments"))
        )
        self.attachments_dir_edit.setObjectName("attachments_dir_edit")
        self.attachments_edit = self.attachments_dir_edit
        form.addRow("Папка вложений", self.attachments_dir_edit)

        # Автонумерация заявок.
        self.ticket_prefix_edit = QLineEdit(
            str(section.get("ticket_prefix", "HD-"))
        )
        self.ticket_prefix_edit.setObjectName("ticket_prefix_edit")
        self.prefix_edit = self.ticket_prefix_edit
        form.addRow("Префикс номера", self.ticket_prefix_edit)

        self.ticket_counter_spin = QSpinBox()
        self.ticket_counter_spin.setRange(0, 10_000_000)
        try:
            self.ticket_counter_spin.setValue(
                int(section.get("ticket_counter", 1))
            )
        except (TypeError, ValueError):
            self.ticket_counter_spin.setValue(1)
        self.ticket_counter_spin.setObjectName("ticket_counter_spin")
        self.counter_spin = self.ticket_counter_spin
        form.addRow("Счётчик номера", self.ticket_counter_spin)

        # Проверка подключения к базе ITSM.
        test_row = QHBoxLayout()
        self.test_connection_button = QPushButton("Проверить подключение")
        self.test_connection_button.setObjectName("test_connection_button")
        self.test_db_button = self.test_connection_button
        self.test_connection_button.clicked.connect(self._test_connection)
        test_row.addWidget(self.test_connection_button)
        self.connection_status = QLabel("Не проверено")
        self.connection_status.setObjectName("connection_status")
        self.status_label = self.connection_status
        test_row.addWidget(self.connection_status, 1)
        test_widget = QWidget()
        test_widget.setLayout(test_row)
        form.addRow("База ITSM", test_widget)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Сохранить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _browse_db(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "База ITSM", "", "База SQLite (*.db);;Все файлы (*)"
        )
        if path:
            self.itsm_db_edit.setText(path)

    def _test_connection(self) -> None:
        """Проверяет локальный файл базы ITSM без сетевых вызовов."""
        raw = self.itsm_db_edit.text().strip()
        if raw:
            path = Path(raw)
        else:
            try:
                path = self.config.itsm_db_path
            except Exception:  # noqa: BLE001
                path = None
        if path is None:
            self.connection_status.setText("Путь не задан")
            return
        if not path.exists():
            self.connection_status.setText("Файл не найден")
            return
        try:
            conn = sqlite3.connect(str(path))
            try:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                count = 0
                if "tickets_data" in tables:
                    count = int(
                        conn.execute("SELECT COUNT(*) FROM tickets_data").fetchone()[0]
                    )
                self.connection_status.setText(
                    f"OK: база доступна, заявок: {count}"
                )
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            self.connection_status.setText(f"Ошибка: {exc}")

    def _save(self) -> None:
        try:
            self.config.set("portal", "enabled", bool(self.enabled_box.isChecked()))
            db_text = self.itsm_db_edit.text().strip()
            self.config.set("portal", "db", db_text or None)
            self.config.set("portal", "host", self.host_edit.text().strip())
            self.config.set("portal", "port", int(self.port_spin.value()))
            self.config.set(
                "portal", "session_minutes", int(self.session_spin.value())
            )
            types = []
            if self.type_interaction_box.isChecked():
                types.append("interaction")
            if self.type_incident_box.isChecked():
                types.append("incident")
            if self.type_change_box.isChecked():
                types.append("change")
            self.config.set("portal", "ticket_types", types)
            self.config.set(
                "portal", "attachments_dir", self.attachments_dir_edit.text().strip()
            )
            self.config.set(
                "portal", "ticket_prefix", self.ticket_prefix_edit.text().strip()
            )
            self.config.set(
                "portal", "ticket_counter", int(self.ticket_counter_spin.value())
            )
            self.config.save()
        except OSError:
            pass
        self.accept()

    def exec_(self):  # noqa: D401
        return super().exec_()


__all__ = ["PortalSettingsDialog"]
