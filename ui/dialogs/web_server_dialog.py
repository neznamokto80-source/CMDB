"""
Веб-сервер: запуск и остановка кнопкой.

Окно открывает администратор: «Файл → Веб-сервер…». Два блока:
  * «На этом компьютере» — программа запускает сервер отдельным процессом,
    показывает адрес и умеет открыть его в браузере;
  * «На другом компьютере» — проверка адреса, остановка по ключу управления
    и запуск готовой командой (например, по SSH).

Веб-версия работает с той же базой, что и программа: учёт один.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from web.server import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    WebServerController,
    normalize_url,
)


class WebServerDialog(QDialog):
    """Кнопки запуска и остановки веб-версии."""

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.controller = WebServerController(db_path=services.database.path)
        self.setWindowTitle("Веб-сервер")
        self.resize(640, 520)
        self._build_ui()
        self.refresh_state()

    # ------------------------------------------------------------------ #
    #  Разметка
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        hint = QLabel(
            "Веб-версия и программа работают с одной базой: техника, "
            "пользователи и история общие. Не правьте одну запись сразу в "
            "двух местах — обе стороны проверяют версию."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)

        # --- этот компьютер ------------------------------------------- #
        local = QGroupBox("На этом компьютере")
        local_form = QFormLayout(local)
        self.host_edit = QLineEdit(DEFAULT_HOST)
        self.host_edit.setToolTip("127.0.0.1 — только этот компьютер, "
                                  "0.0.0.0 — вся локальная сеть")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(DEFAULT_PORT)
        local_form.addRow("Адрес", self.host_edit)
        local_form.addRow("Порт", self.port_spin)

        local_buttons = QHBoxLayout()
        self.start_button = QPushButton("Запустить")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start_local)
        self.stop_button = QPushButton("Остановить")
        self.stop_button.clicked.connect(self.stop_local)
        self.open_button = QPushButton("Открыть в браузере")
        self.open_button.clicked.connect(self.open_browser)
        self.https_button = QPushButton("Включить HTTPS")
        self.https_button.setObjectName("secondary")
        self.https_button.setToolTip(
            "Создать самоподписанный сертификат для входа с телефона "
            "и другого компьютера"
        )
        self.https_button.clicked.connect(self.enable_https)
        local_buttons.addWidget(self.start_button)
        local_buttons.addWidget(self.stop_button)
        local_buttons.addWidget(self.open_button)
        local_buttons.addWidget(self.https_button)
        local_buttons.addStretch(1)
        local_form.addRow(local_buttons)
        self.local_status = QLabel("Состояние: проверяю…")
        self.local_status.setWordWrap(True)
        local_form.addRow("Состояние", self.local_status)
        layout.addWidget(local)

        # --- другой компьютер ----------------------------------------- #
        remote = QGroupBox("На другом компьютере")
        remote_form = QFormLayout(remote)
        self.remote_address = QLineEdit("http://192.168.0.10:8000")
        self.remote_address.setToolTip("Адрес веб-версии на другом компьютере")
        self.remote_token = QLineEdit()
        self.remote_token.setEchoMode(QLineEdit.Password)
        self.remote_token.setToolTip(
            "Ключ управления: переменная CMDB_WEB_ADMIN_TOKEN у сервера. "
            "Без ключа удалённая остановка недоступна."
        )
        self.remote_command = QLineEdit(
            'ssh cmdb-server "cd /opt/cmdb && nohup python -m uvicorn '
            'web.main:app --host 0.0.0.0 --port 8000 &"'
        )
        self.remote_command.setToolTip(
            "Команда запуска на другом компьютере: SSH, PsExec или другое. "
            "Выполняется на этом компьютере."
        )
        remote_form.addRow("Адрес", self.remote_address)
        remote_form.addRow("Ключ управления", self.remote_token)
        remote_form.addRow("Команда запуска", self.remote_command)

        remote_buttons = QHBoxLayout()
        self.check_remote_button = QPushButton("Проверить")
        self.check_remote_button.clicked.connect(self.check_remote)
        self.start_remote_button = QPushButton("Запустить удалённо")
        self.start_remote_button.clicked.connect(self.start_remote)
        self.stop_remote_button = QPushButton("Остановить удалённо")
        self.stop_remote_button.clicked.connect(self.stop_remote)
        remote_buttons.addWidget(self.check_remote_button)
        remote_buttons.addWidget(self.start_remote_button)
        remote_buttons.addWidget(self.stop_remote_button)
        remote_buttons.addStretch(1)
        remote_form.addRow(remote_buttons)
        self.remote_status = QLabel("Состояние: не проверено")
        self.remote_status.setWordWrap(True)
        remote_form.addRow("Состояние", self.remote_status)
        layout.addWidget(remote)

        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Close).setText("Закрыть")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def _show_result(self, result: dict) -> None:
        text = str(result.get("message") or "")
        if result.get("ok"):
            self.local_status.setText(f"Состояние: {text}")
        else:
            QMessageBox.warning(self, "Веб-сервер", text)

    def refresh_state(self) -> None:
        """Показывает, работает ли сервер на этом компьютере."""
        status = self.controller.local_status()
        self.local_status.setText(
            f"Состояние: {'работает — ' if status['running'] else 'не отвечает — '}"
            f"{status['detail']}"
        )
        self.stop_button.setEnabled(status["running"])
        self.open_button.setEnabled(status["running"])

    def start_local(self) -> None:
        result = self.controller.start_local(
            self.host_edit.text().strip() or DEFAULT_HOST,
            int(self.port_spin.value()),
        )
        self._show_result(result)
        self.refresh_state()

    def stop_local(self) -> None:
        if QMessageBox.question(
            self, "Остановить сервер",
            "Остановить веб-версию на этом компьютере? Открытые страницы "
            "перестанут отвечать.",
        ) != QMessageBox.Yes:
            return
        result = self.controller.stop_local()
        self._show_result(result)
        self.refresh_state()

    def open_browser(self) -> None:
        url = self.controller.open_in_browser()
        self.local_status.setText(f"Состояние: открыт браузер — {url}")

    def enable_https(self) -> None:
        """Создаёт сертификат и включает HTTPS в config.json."""
        result = self.controller.ensure_https(self.host_edit.text().strip())
        if result.get("ok"):
            QMessageBox.information(self, "Веб-сервер", str(result["message"]))
        else:
            QMessageBox.warning(self, "Веб-сервер", str(result["message"]))
        self.refresh_state()

    def check_remote(self) -> None:
        status = self.controller.remote_status(
            self.remote_address.text(), self.remote_token.text()
        )
        self.remote_status.setText(
            f"Состояние: {'работает — ' if status['running'] else 'не отвечает — '}"
            f"{status['detail']}"
        )

    def start_remote(self) -> None:
        result = self.controller.remote_start(self.remote_command.text())
        if result.get("ok"):
            QMessageBox.information(self, "Веб-сервер", str(result["message"]))
            self.check_remote()
        else:
            QMessageBox.warning(self, "Веб-сервер", str(result["message"]))

    def stop_remote(self) -> None:
        if QMessageBox.question(
            self, "Остановить удалённый сервер",
            f"Остановить веб-версию по адресу "
            f"{normalize_url(self.remote_address.text())}?",
        ) != QMessageBox.Yes:
            return
        result = self.controller.remote_stop(
            self.remote_address.text(), self.remote_token.text()
        )
        QMessageBox.information(self, "Веб-сервер", str(result.get("message")))
        self.check_remote()


__all__ = ["WebServerDialog"]
