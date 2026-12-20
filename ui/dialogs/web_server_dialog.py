"""
Веб-сервер: запуск и остановка кнопкой.

Окно открывает администратор: «Файл → Веб-сервер…». Три вкладки:
  * вкладка «На этом компьютере» — программа запускает сервер отдельным
    процессом, показывает адрес и умеет открыть его в браузере, а также
    показывает QR-код и ссылку для проверки с телефона;
  * вкладка «Через службу на этом компьютере» — установка, запуск и
    остановка службы Windows с автозапуском;
  * вкладка «На другом компьютере» — проверка адреса, остановка по ключу
    управления и запуск через Windows (WMI) или своей командой (SSH).

Веб-версия работает с той же базой, что и программа: учёт один.
"""
from __future__ import annotations

import os

from PyQt5.QtCore import Qt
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from utils.config import load_config
from utils.qr import qr_pixmap, web_url
from web.security import is_local_host
from web.windows_service import (
    component_status as service_component_status,
    install_service,
    remove_service,
    save_service_settings,
    service_status,
    start_service,
    stop_service,
)
from web.server import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    NETWORK_HOST,
    WebServerController,
    normalize_url,
)


class WebServerDialog(QDialog):
    """Кнопки запуска и остановки веб-версии."""

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.controller = WebServerController(db_path=services.database.path)
        self._web_section = self._load_web_section()
        # Кэш состояния службы: опрос службы Windows — отдельный процесс
        # и занимает заметное время, поэтому не повторяем его на каждой
        # вкладке и не чаще раза в минуту.
        self._service_cache: dict | None = None
        self._service_cache_at = 0.0
        self.setWindowTitle("Веб-сервер")
        self.resize(680, 680)
        self._build_ui()
        self.refresh_state()

    def _load_web_section(self) -> dict:
        """Раздел web из config.json: адрес, порт, HTTPS, public_url."""
        try:
            return dict(load_config().section("web") or {})
        except Exception:  # noqa: BLE001 - без конфига работают значения по умолчанию
            return {}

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
        self.host_edit = QLineEdit(
            str(self._web_section.get("host") or DEFAULT_HOST)
        )
        self.host_edit.setToolTip("127.0.0.1 — только этот компьютер, "
                                  "0.0.0.0 — вся локальная сеть")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        try:
            configured_port = int(self._web_section.get("port") or DEFAULT_PORT)
        except (TypeError, ValueError):
            configured_port = DEFAULT_PORT
        self.port_spin.setValue(configured_port)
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
        self.local_diag = QLabel("")
        self.local_diag.setWordWrap(True)
        self.local_diag.setObjectName("hint")
        local_form.addRow("Проверка", self.local_diag)
        # --- с телефона ------------------------------------------------ #
        phone = QGroupBox("С телефона")
        phone_layout = QHBoxLayout(phone)
        self.qr_label = QLabel()
        self.qr_label.setFixedSize(180, 180)
        self.qr_label.setAlignment(Qt.AlignCenter)
        phone_layout.addWidget(self.qr_label)
        phone_text = QVBoxLayout()
        self.phone_caption = QLabel("Откройте с телефона")
        self.phone_caption.setStyleSheet("font-weight: 600;")
        phone_text.addWidget(self.phone_caption)
        self.phone_url_edit = QLineEdit()
        self.phone_url_edit.setReadOnly(True)
        self.phone_url_edit.setCursorPosition(0)
        self.phone_url_edit.setToolTip("Ссылка на веб-версию для телефона")
        phone_text.addWidget(self.phone_url_edit)
        self.phone_status = QLabel("Состояние: сервер выключен")
        self.phone_status.setWordWrap(True)
        phone_text.addWidget(self.phone_status)
        phone_hint = QLabel(
            "Телефон и компьютер должны быть в одной сети. Ссылка берётся из "
            "web.public_url, иначе — из адреса компьютера, порта и HTTPS."
        )
        phone_hint.setWordWrap(True)
        phone_hint.setObjectName("hint")
        phone_text.addWidget(phone_hint)
        phone_text.addStretch(1)
        phone_layout.addLayout(phone_text, 1)

        local_page = QWidget()
        local_page_layout = QVBoxLayout(local_page)
        local_page_layout.setContentsMargins(0, 0, 0, 0)
        local_page_layout.addWidget(local)
        local_page_layout.addWidget(phone)
        local_page_layout.addStretch(1)

        self.tabs = QTabWidget()
        self.tabs.addTab(local_page, "На этом компьютере")

        # --- служба Windows ------------------------------------------- #
        service_box = QGroupBox("Служба Windows (автозапуск)")
        service_layout = QVBoxLayout(service_box)
        service_hint = QLabel(
            "Служба запускает веб-сервер после входа в Windows без окна "
            "и командной строки. Адрес, порт и сертификат берутся со вкладки "
            "«На этом компьютере». Установка требует прав администратора: "
            "запустите программу от имени администратора."
        )
        service_hint.setWordWrap(True)
        service_hint.setObjectName("hint")
        service_layout.addWidget(service_hint)
        service_buttons = QHBoxLayout()
        self.service_install_button = QPushButton("Установить службу")
        self.service_install_button.setObjectName("secondary")
        self.service_install_button.clicked.connect(self.install_service)
        self.service_start_button = QPushButton("Запустить службу")
        self.service_start_button.setObjectName("secondary")
        self.service_start_button.clicked.connect(self.start_service)
        self.service_stop_button = QPushButton("Остановить службу")
        self.service_stop_button.setObjectName("secondary")
        self.service_stop_button.clicked.connect(self.stop_service)
        self.service_remove_button = QPushButton("Удалить службу")
        self.service_remove_button.setObjectName("secondary")
        self.service_remove_button.clicked.connect(self.remove_service)
        for button in (self.service_install_button, self.service_start_button,
                       self.service_stop_button, self.service_remove_button):
            service_buttons.addWidget(button)
        service_buttons.addStretch(1)
        service_layout.addLayout(service_buttons)
        self.service_status = QLabel("Служба: проверяю…")
        self.service_status.setWordWrap(True)
        service_layout.addWidget(self.service_status)
        self.tabs.addTab(service_box, "Через службу на этом компьютере")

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
        self.remote_user = QLineEdit(os.environ.get("USERNAME", ""))
        self.remote_user.setToolTip(
            "Пользователь Windows на другом компьютере (права администратора)"
        )
        self.remote_password = QLineEdit()
        self.remote_password.setEchoMode(QLineEdit.Password)
        self.remote_password.setToolTip(
            "Пароль пользователя Windows на другом компьютере"
        )
        self.remote_folder = QLineEdit(r"C:\CMDB")
        self.remote_folder.setToolTip(
            "Папка с программой CMDB на другом компьютере"
        )
        self.remote_command = QLineEdit()
        self.remote_command.setPlaceholderText(
            "необязательно: своя команда SSH или PsExec"
        )
        self.remote_command.setToolTip(
            "Если поле пустое — запуск через Windows (WMI): нужны пользователь "
            "и пароль Windows на другом ПК. Своя команда выполняется на этом ПК."
        )
        remote_form.addRow("Адрес", self.remote_address)
        remote_form.addRow("Ключ управления", self.remote_token)
        remote_form.addRow("Пользователь Windows", self.remote_user)
        remote_form.addRow("Пароль Windows", self.remote_password)
        remote_form.addRow("Папка на другом ПК", self.remote_folder)
        remote_form.addRow("Команда запуска", self.remote_command)
        remote_hint = QLabel(
            "Если поле «Команда запуска» пустое, программа запустит сервер "
            "через Windows (WMI) в указанной папке. Нужна учётная запись "
            "администратора другого компьютера и доступ по сети. "
            "Для SSH или PsExec введите свою команду."
        )
        remote_hint.setWordWrap(True)
        remote_hint.setObjectName("hint")
        remote_form.addRow(remote_hint)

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
        self.tabs.addTab(remote, "На другом компьютере")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        layout.addWidget(self.tabs)

        layout.addStretch(1)
        refresh_row = QHBoxLayout()
        self.refresh_button = QPushButton("Обновить состояние")
        self.refresh_button.setObjectName("secondary")
        self.refresh_button.clicked.connect(lambda: self.refresh_state(force=True))
        refresh_row.addWidget(self.refresh_button)
        refresh_row.addStretch(1)
        layout.addLayout(refresh_row)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Close).setText("Закрыть")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        self.host_edit.textChanged.connect(self._update_phone_qr)
        self.port_spin.valueChanged.connect(self._update_phone_qr)
        self._update_phone_qr()

    # ------------------------------------------------------------------ #
    #  Ссылка и QR-код для телефона
    # ------------------------------------------------------------------ #
    def phone_url(self) -> str:
        """Ссылка на веб-версию по настройкам и полям окна."""
        return web_url(
            self._web_section,
            host=self.host_edit.text().strip() or DEFAULT_HOST,
            port=int(self.port_spin.value()),
        )

    def _update_phone_qr(self) -> None:
        """Показывает ссылку и QR-код; без библиотеки — только ссылку."""
        if not hasattr(self, "qr_label"):
            return
        url = self.phone_url()
        self.phone_url_edit.setText(url)
        self.phone_url_edit.setCursorPosition(0)
        pixmap = qr_pixmap(url, size=180)
        if pixmap.isNull():
            self.qr_label.clear()
            self.qr_label.setText(
                "QR-код недоступен: нет библиотеки segno.\n"
                "Скопируйте ссылку вручную."
            )
            self.qr_label.setWordWrap(True)
        else:
            self.qr_label.setText("")
            self.qr_label.setPixmap(pixmap)

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def _show_result(self, result: dict) -> None:
        text = str(result.get("message") or "")
        if result.get("ok"):
            self.local_status.setText(f"Состояние: {text}")
        else:
            QMessageBox.warning(self, "Веб-сервер", text)

    def _on_tab_changed(self, index: int) -> None:
        """Переключение вкладки обновляет только её данные (без тормозов)."""
        if index == 0:
            # Эта вкладка локальная: быстрая проверка порта и QR.
            self._update_local_status()
            self._update_phone_qr()
        elif index == 1:
            self._update_service_status()
        # Вкладка «На другом компьютере» проверяется только по кнопке.

    def _update_local_status(self) -> None:
        """Короткая проверка сервера на этом компьютере."""
        status = self.controller.local_status()
        detail = (f"{status['url']} ({status['detail']})"
                  if status["running"] else status["detail"])
        self.local_status.setText(
            f"Состояние: {'работает' if status['running'] else 'не отвечает'} — {detail}"
        )
        self.stop_button.setEnabled(status["running"])
        self.open_button.setEnabled(status["running"])
        if status["running"]:
            self.phone_status.setText(
                "Состояние: сервер работает — откройте ссылку с телефона"
            )
        else:
            self.phone_status.setText(
                "Состояние: сервер выключен — QR-код показан по настройкам"
            )

    def refresh_state(self, force: bool = False) -> None:
        """Показывает полное состояние сервера (по кнопке или после действия)."""
        if force:
            self._service_cache = None
        status = self.controller.local_status()
        detail = (f"{status['url']} ({status['detail']})"
                  if status["running"] else status["detail"])
        self.local_status.setText(
            f"Состояние: {'работает' if status['running'] else 'не отвечает'} — {detail}"
        )
        self.stop_button.setEnabled(status["running"])
        self.open_button.setEnabled(status["running"])
        if status["running"]:
            self.phone_status.setText(
                "Состояние: сервер работает — откройте ссылку с телефона"
            )
        else:
            self.phone_status.setText(
                "Состояние: сервер выключен — QR-код показан по настройкам"
            )
        self._update_phone_qr()
        self._update_diagnostics()
        self._update_service_status()

    def _update_diagnostics(self) -> None:
        """Короткая проверка: адрес в сети, порт, сертификат и журнал."""
        host = self.host_edit.text().strip() or NETWORK_HOST
        port = int(self.port_spin.value())
        parts = []
        if not is_local_host(host):
            from web.server import primary_local_ip
            ip = primary_local_ip() or host
            scheme = "https" if self.controller.https_enabled() else "http"
            parts.append(f"Адрес в сети: {scheme}://{ip}:{port}")
        busy = not self.controller.port_available(host, port)
        parts.append(f"Порт {port}: {'занят' if busy else 'свободен'}")
        cert = self.controller.certificate_info()
        parts.append("Сертификат: " + (
            cert["message"] if cert.get("ok")
            else str(cert.get("message") or "нет")
        ))
        tail = self.controller.log_tail(2)
        if tail and not busy:
            parts.append("Журнал: " + tail.replace("\n", " | "))
        self.local_diag.setText("\n".join(parts))

    def _update_service_status(self) -> None:
        """Показывает состояние службы Windows и доступность кнопок."""
        import time as _time
        now = _time.monotonic()
        if self._service_cache is None or now - self._service_cache_at > 60.0:
            self._service_cache = service_status()
            self._service_cache_at = now
        status = self._service_cache
        text = str(status.get("message") or "")
        hint = str(status.get("hint") or "")
        if hint:
            text += " " + hint
        self.service_status.setText(f"Служба: {text}")
        installed = bool(status.get("installed"))
        running = status.get("state") == "running"
        available = bool(service_component_status().get("ok"))
        self.service_install_button.setEnabled(available and not installed)
        self.service_start_button.setEnabled(available and installed and not running)
        self.service_stop_button.setEnabled(available and running)
        self.service_remove_button.setEnabled(available and installed)

    def _service_result(self, result: dict) -> None:
        if not result.get("ok"):
            QMessageBox.warning(
                self, "Служба Windows", str(result.get("message") or "Ошибка")
            )
        else:
            QMessageBox.information(
                self, "Служба Windows", str(result.get("message") or "Готово")
            )
        # После действия состояние службы изменилось: сбрасываем кэш.
        self._service_cache = None
        self._update_service_status()

    def install_service(self) -> None:
        host = self.host_edit.text().strip() or NETWORK_HOST
        if not is_local_host(host) and not self.controller.https_enabled():
            created = self.controller.ensure_https(host)
            if not created.get("ok"):
                QMessageBox.warning(self, "Служба Windows",
                                    str(created.get("message") or "Нет HTTPS"))
                return
        cert = self.controller.cert_file() if not is_local_host(host) else ""
        key = self.controller.key_file() if not is_local_host(host) else ""
        self._service_result(install_service(
            self.host_edit.text().strip() or NETWORK_HOST,
            int(self.port_spin.value()), cert, key,
        ))

    def start_service(self) -> None:
        host = self.host_edit.text().strip() or NETWORK_HOST
        if not is_local_host(host) and not self.controller.https_enabled():
            created = self.controller.ensure_https(host)
            if not created.get("ok"):
                QMessageBox.warning(self, "Служба Windows",
                                    str(created.get("message") or "Нет HTTPS"))
                return
        cert = self.controller.cert_file() if not is_local_host(host) else ""
        key = self.controller.key_file() if not is_local_host(host) else ""
        try:
            save_service_settings(host, int(self.port_spin.value()), cert, key)
        except OSError as exc:
            QMessageBox.warning(self, "Служба Windows",
                                f"Не удалось сохранить настройки: {exc}")
            return
        self._service_result(start_service())
        self.refresh_state()

    def stop_service(self) -> None:
        self._service_result(stop_service())

    def remove_service(self) -> None:
        if QMessageBox.question(
            self, "Удалить службу",
            "Удалить службу Windows веб-сервера CMDB?",
        ) != QMessageBox.Yes:
            return
        self._service_result(remove_service())

    def start_local(self) -> None:
        host = self.host_edit.text().strip() or NETWORK_HOST
        if not is_local_host(host):
            category = self.controller.network_category()
            if category.lower() == "public" or category == "Общедоступная":
                if QMessageBox.question(
                    self, "Сеть общедоступная",
                    "Компьютер в общедоступной сети. Сервер будет доступен "
                    "другим устройствам сети только по HTTPS с паролем. "
                    "Продолжить запуск?",
                ) != QMessageBox.Yes:
                    return
        if not is_local_host(host) and not self.controller.https_enabled():
            created = self.controller.ensure_https(host)
            if not created.get("ok"):
                QMessageBox.warning(
                    self, "Веб-сервер",
                    str(created.get("message") or "Не удалось включить HTTPS"),
                )
                return
        result = self.controller.start_local(
            host, int(self.port_spin.value())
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
        self._web_section = self._load_web_section()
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
        command = self.remote_command.text().strip()
        if command:
            result = self.controller.remote_start(command)
        else:
            result = self.controller.remote_start_windows(
                self.remote_address.text(),
                self.remote_user.text(),
                self.remote_password.text(),
                self.remote_folder.text(),
                self.remote_token.text(),
            )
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
