"""
Смена базы данных из интерфейса.

Две вкладки:
  * «SQLite» — выбрать любой файл БД, открыть тестовую базу с демо-данными
    или пересоздать её;
  * «Внешняя СУБД» — PostgreSQL, MSSQL или Oracle: движок, хост, порт, имя
    базы, пользователь, пароль, DSN, sslmode и дополнительные параметры.

Пароль в config.json открытым текстом не пишется: он уходит в защищённое
хранилище (`utils/secrets_store.py`), в настройках остаётся только ссылка
`password_ref`. После сохранения приложение перезапускается с новой базой.
"""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from db.dialect import get_dialect
from db.external import component_status, connect_external, driver_hint
from utils import secrets_store
from utils.db_warning import warning_for_engine
from utils.testdb import (
    create_external_test_database,
    create_test_database,
    default_test_db_path,
    ensure_test_database,
)

ENGINES = (
    ("sqlite", "SQLite"),
    ("postgresql", "PostgreSQL"),
    ("mssql", "MSSQL"),
    ("oracle", "Oracle"),
)


class DatabaseDialog(QDialog):
    """Диалог выбора файла базы данных или параметров внешней СУБД."""

    def __init__(self, config, parent=None, services=None):
        super().__init__(parent)
        self.config = config
        self.services = services
        if services is None and parent is not None and hasattr(parent, "services"):
            services = parent.services
            self.services = services
        self._admin = True
        if services is not None:
            self._admin = bool(getattr(services, "can_admin", True))
        self.changed_fields: list[str] = []
        self.setWindowTitle("Смена базы данных")
        self.resize(700, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self.current_label = QLabel(f"Текущая база: {config.db_target}")
        self.current_label.setWordWrap(True)
        self.current_label.setObjectName("hint")
        layout.addWidget(self.current_label)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_sqlite_tab(), "SQLite")
        self.tabs.addTab(self._build_external_tab(), "Внешняя СУБД")
        layout.addWidget(self.tabs, 1)

        # Предупреждение о внешней СУБД: показывается для PostgreSQL,
        # MSSQL и Oracle, работу не блокирует.
        self.engine_warning = QLabel("")
        self.engine_warning.setWordWrap(True)
        self.engine_warning.setObjectName("hint")
        layout.addWidget(self.engine_warning)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Применить и перезапустить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if not self._admin:
            if hasattr(self, "current_label"):
                self.current_label.setVisible(False)
            if hasattr(self, "path_edit"):
                self.path_edit.setVisible(False)
            if hasattr(self, "browse_button"):
                self.browse_button.setVisible(False)
            if hasattr(self, "open_test_button"):
                self.open_test_button.setVisible(False)
            if hasattr(self, "recreate_button"):
                self.recreate_button.setVisible(False)
            if hasattr(self, "hint"):
                self.hint.setVisible(False)

        self._load_values()
        self._on_engine_changed()
        self.show_engine_warning(self.selected_engine())

    # ------------------------------------------------------------------ #
    #  Вкладки
    # ------------------------------------------------------------------ #
    def _build_sqlite_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        group = QGroupBox("Файл базы SQLite")
        form = QFormLayout(group)
        form.setContentsMargins(16, 12, 16, 12)
        form.setSpacing(8)

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit(str(self.config.db_path))
        self.path_edit.setPlaceholderText("Путь к файлу .db")
        self.browse_button = QPushButton("Обзор…")
        self.browse_button.setObjectName("secondary")
        self.browse_button.clicked.connect(self._browse)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.browse_button)
        form.addRow("Файл БД", path_row)

        test_row = QHBoxLayout()
        self.open_test_button = QPushButton("Открыть тестовую БД")
        self.open_test_button.setObjectName("secondary")
        self.open_test_button.clicked.connect(self._open_test)
        self.recreate_button = QPushButton("Пересоздать тестовую БД")
        self.recreate_button.setObjectName("secondary")
        self.recreate_button.clicked.connect(self._recreate_test)
        test_row.addWidget(self.open_test_button)
        test_row.addWidget(self.recreate_button)
        test_row.addStretch(1)
        form.addRow("Тестовая БД", test_row)
        layout.addWidget(group)

        self.hint = QLabel(
            f"Тестовая база: {default_test_db_path()}\n"
            "После переключения приложение перезапустится с выбранной базой."
        )
        self.hint.setWordWrap(True)
        self.hint.setObjectName("hint")
        layout.addWidget(self.hint)
        layout.addStretch(1)
        return tab

    def _build_external_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        group = QGroupBox("Подключение к внешней СУБД")
        form = QFormLayout(group)
        form.setContentsMargins(16, 12, 16, 12)
        form.setSpacing(8)

        self.engine_combo = QComboBox()
        self.engine_combo.setObjectName("database_engine")
        for value, label in ENGINES:
            self.engine_combo.addItem(label, value)
        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        form.addRow("Движок", self.engine_combo)

        self.host_edit = QLineEdit()
        self.host_edit.setObjectName("database_host")
        self.host_edit.setPlaceholderText("localhost или имя сервера")
        form.addRow("Хост", self.host_edit)

        self.port_edit = QLineEdit()
        self.port_edit.setObjectName("database_port")
        self.port_edit.setPlaceholderText("0 — порт по умолчанию")
        form.addRow("Порт", self.port_edit)

        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("database_name")
        self.name_edit.setPlaceholderText("cmdb или имя службы Oracle")
        form.addRow("Имя базы", self.name_edit)

        self.user_edit = QLineEdit()
        self.user_edit.setObjectName("database_user")
        form.addRow("Пользователь", self.user_edit)

        self.password_edit = QLineEdit()
        self.password_edit.setObjectName("database_password")
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.setPlaceholderText("Не меняется, если оставить пустым")
        form.addRow("Пароль", self.password_edit)

        self.windows_check = QCheckBox(
            "Вход от пользователя Windows (текущий пользователь компьютера)"
        )
        self.windows_check.setChecked(True)
        self.windows_check.toggled.connect(self._on_engine_changed)
        form.addRow("", self.windows_check)

        self.dsn_edit = QLineEdit()
        self.dsn_edit.setObjectName("database_dsn")
        self.dsn_edit.setPlaceholderText(
            "Готовая строка подключения; перекрывает хост и имя базы"
        )
        form.addRow("DSN", self.dsn_edit)

        self.sslmode_edit = QLineEdit()
        self.sslmode_edit.setObjectName("database_sslmode")
        self.sslmode_edit.setPlaceholderText("PostgreSQL: disable, require, verify-full…")
        form.addRow("sslmode", self.sslmode_edit)

        self.options_edit = QLineEdit()
        self.options_edit.setObjectName("database_options")
        self.options_edit.setPlaceholderText("Дополнительные параметры MSSQL")
        form.addRow("options", self.options_edit)

        self.driver_edit = QLineEdit()
        self.driver_edit.setObjectName("database_driver")
        self.driver_edit.setPlaceholderText(
            "ODBC-драйвер MSSQL; пусто — подобрать автоматически"
        )
        form.addRow("Драйвер MSSQL", self.driver_edit)

        layout.addWidget(group)

        external_buttons = QHBoxLayout()
        self.external_test_button = QPushButton("Создать тестовую БД на сервере")
        self.external_test_button.setObjectName("secondary")
        self.external_test_button.setToolTip(
            "Удалить таблицы выбранной базы на сервере и заполнить её "
            "тестовыми данными, включая программы и лицензии"
        )
        self.external_test_button.clicked.connect(self._recreate_external_test)
        self.check_button = QPushButton("Проверить подключение")
        self.check_button.setObjectName("secondary")
        self.check_button.clicked.connect(self._check_connection)
        external_buttons.addWidget(self.external_test_button)
        external_buttons.addWidget(self.check_button)
        external_buttons.addStretch(1)
        layout.addLayout(external_buttons)

        self.driver_hint_label = QLabel("")
        self.driver_hint_label.setWordWrap(True)
        self.driver_hint_label.setObjectName("hint")
        layout.addWidget(self.driver_hint_label)

        self.password_hint_label = QLabel("")
        self.password_hint_label.setWordWrap(True)
        self.password_hint_label.setObjectName("hint")
        layout.addWidget(self.password_hint_label)

        hint = QLabel(
            "Пароль хранится в защищённом хранилище (Windows DPAPI, файл с "
            "правами 600 на Linux) или берётся из переменной CMDB_DB_PASSWORD. "
            "В config.json остаётся только ссылка password_ref."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)
        layout.addStretch(1)
        return tab

    def _load_values(self) -> None:
        section = self.config.section("database")
        engine = str(section.get("engine") or "sqlite").strip().lower()
        aliases = {"postgres": "postgresql", "pg": "postgresql",
                   "sqlserver": "mssql", "sql server": "mssql",
                   "oracledb": "oracle"}
        engine = aliases.get(engine, engine)
        index = self.engine_combo.findData(engine)
        self.engine_combo.setCurrentIndex(index if index >= 0 else 0)
        self.host_edit.setText(str(section.get("host") or "localhost"))
        try:
            port = int(section.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        self.port_edit.setText("" if port == 0 else str(port))
        self.name_edit.setText(str(section.get("name") or "cmdb"))
        self.user_edit.setText(str(section.get("user") or ""))
        self.password_edit.clear()
        self.dsn_edit.setText(str(section.get("dsn") or ""))
        self.sslmode_edit.setText(str(section.get("sslmode") or ""))
        self.options_edit.setText(str(section.get("options") or ""))
        self.driver_edit.setText(str(section.get("driver") or ""))
        self.windows_check.setChecked(bool(section.get("windows_auth", True)))
        if secrets_store.has_plaintext(section):
            self.password_hint_label.setText(
                "В config.json есть пароль открытым текстом. "
                "Задайте новый пароль здесь или перенесите его при запуске."
            )
        elif section.get("password_ref"):
            self.password_hint_label.setText(
                "Пароль уже сохранён в защищённом хранилище. "
                "Пустое поле оставит его без изменений."
            )
        else:
            self.password_hint_label.setText("Пароль ещё не задан.")

    def _on_engine_changed(self, *_args) -> None:
        engine = self.selected_engine()
        if hasattr(self, "engine_warning"):
            self.show_engine_warning(engine)
        external = engine != "sqlite"
        for widget in (
            self.host_edit, self.port_edit, self.name_edit, self.user_edit,
            self.password_edit, self.dsn_edit, self.sslmode_edit,
            self.options_edit, self.driver_edit,
        ):
            widget.setEnabled(external)
        mssql = engine == "mssql"
        self.windows_check.setVisible(mssql)
        windows_auth = mssql and self.windows_check.isChecked()
        if external:
            self.user_edit.setEnabled(not windows_auth)
            self.password_edit.setEnabled(not windows_auth)
            self.external_test_button.setEnabled(True)
            self.check_button.setEnabled(True)
        if not external:
            self.windows_check.setVisible(False)
            self.external_test_button.setEnabled(False)
            self.check_button.setEnabled(False)
            self.driver_hint_label.setText(
                "SQLite — файл на диске, драйвер не нужен."
            )
            return
        hint = driver_hint(engine)
        if hint:
            self.driver_hint_label.setText(
                "Драйвер не установлен. " + hint
            )
        else:
            self.driver_hint_label.setText("Драйвер выбранного движка установлен.")

    def show_engine_warning(self, engine) -> str:
        """Показывает предупреждение для внешнего движка."""
        text = warning_for_engine(engine)
        self.engine_warning.setText(text)
        self.engine_warning.setVisible(bool(text))
        return text

    # ------------------------------------------------------------------ #
    #  Выбор пути SQLite
    # ------------------------------------------------------------------ #
    def _browse(self) -> None:
        """Выбор файла БД или нового пути для неё."""
        start = self.path_edit.text().strip() or str(default_test_db_path())
        chosen, _filter = QFileDialog.getSaveFileName(
            self,
            "Выберите файл базы данных",
            start,
            "База SQLite (*.db *.sqlite *.sqlite3);;Все файлы (*)",
        )
        if chosen:
            self.path_edit.setText(chosen)

    def _open_test(self) -> None:
        """Открывает тестовую БД; если её нет — создаёт с данными."""
        try:
            path = ensure_test_database()
        except Exception as exc:  # noqa: BLE001 - показываем причину
            QMessageBox.critical(self, "Тестовая БД", f"Не удалось создать базу:\n{exc}")
            return
        self.path_edit.setText(str(path))
        self.hint.setText(f"Выбрана тестовая база:\n{path}")

    def _recreate_test(self) -> None:
        """Пересоздаёт тестовую БД с новыми демо-данными."""
        answer = QMessageBox.question(
            self,
            "Пересоздать тестовую БД",
            "Файл тестовой базы будет заменён новыми демонстрационными данными.\n"
            "Продолжить?",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            path = default_test_db_path()
            create_test_database(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Тестовая БД", f"Не удалось создать базу:\n{exc}")
            return
        self.path_edit.setText(str(path))
        self.hint.setText(f"Тестовая база пересоздана:\n{path}")

    # ------------------------------------------------------------------ #
    #  Тестовая БД и проверка подключения
    # ------------------------------------------------------------------ #
    def _connection_settings(self) -> dict:
        """Параметры подключения из полей окна."""
        engine = self.selected_engine()
        windows_auth = engine == "mssql" and self.windows_check.isChecked()
        user = "" if windows_auth else self.user_edit.text().strip()
        password = "" if windows_auth else self.password_edit.text()
        if windows_auth or not user:
            user = ""
        if engine == "mssql" and not windows_auth:
            password = self._stored_password()
        return {
            "host": self.host_edit.text().strip() or "localhost",
            "port": self.port_edit.text().strip() or 0,
            "name": self.name_edit.text().strip() or "cmdb",
            "user": user,
            "password": password,
            "driver": self.driver_edit.text().strip(),
            "dsn": self.dsn_edit.text().strip(),
            "sslmode": self.sslmode_edit.text().strip(),
            "options": self.options_edit.text().strip(),
            "windows_auth": windows_auth,
        }

    def _stored_password(self) -> str:
        """Пароль из защищённого хранилища или переменной окружения."""
        try:
            return str(self.config.db_settings.get("password") or "")
        except Exception:  # noqa: BLE001 - показываем причину при подключении
            return ""

    def _recreate_external_test(self) -> None:
        """Пересоздаёт тестовую БД на сервере выбранной СУБД."""
        engine = self.selected_engine()
        status = component_status(engine)
        if not status.get("ok"):
            QMessageBox.warning(
                self, "Не хватает компонента",
                f"{status['message']}\n\nЧто сделать: {status['hint']}",
            )
            return
        settings = self._connection_settings()
        if not settings["dsn"] and (not settings["host"] or not settings["name"]):
            QMessageBox.information(
                self, "Тестовая БД", "Укажите хост и имя базы."
            )
            return
        target = settings["dsn"] or (
            f"{settings['host']}:{settings['port']}/{settings['name']}"
        )
        answer = QMessageBox.question(
            self,
            "Пересоздать тестовую БД",
            "Все таблицы и данные выбранной базы на сервере будут удалены "
            f"и заменены тестовыми:\n{target}\n\nПродолжить?",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            created = create_external_test_database(engine, settings)
        except Exception as exc:  # noqa: BLE001 - показываем причину
            QMessageBox.critical(
                self, "Тестовая БД", f"Не удалось создать базу:\n{exc}"
            )
            return
        QMessageBox.information(
            self, "Тестовая БД", f"Тестовая БД {engine} создана: {created}\n{target}"
        )

    def _check_connection(self) -> None:
        """Проверяет подключение с параметрами из полей окна."""
        engine = self.selected_engine()
        if engine == "sqlite":
            target = self.path_edit.text().strip()
            if not target:
                QMessageBox.information(
                    self, "Подключение", "Укажите файл базы данных."
                )
                return
            path = Path(target)
            if path.is_dir():
                QMessageBox.information(
                    self, "Подключение", "Укажите файл, а не каталог."
                )
                return
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                import sqlite3
                conn = sqlite3.connect(str(path), timeout=3)
                conn.execute("SELECT 1").fetchone()
                conn.close()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(
                    self, "Подключение", f"SQLite недоступен:\n{exc}"
                )
                return
            QMessageBox.information(
                self, "Подключение", f"Файл доступен:\n{path}"
            )
            return
        status = component_status(engine)
        if not status.get("ok"):
            QMessageBox.warning(
                self, "Не хватает компонента",
                f"{status['message']}\n\nЧто сделать: {status['hint']}",
            )
            return
        settings = self._connection_settings()
        if not settings["dsn"] and not settings["host"]:
            QMessageBox.information(self, "Подключение", "Укажите хост.")
            return
        try:
            conn = connect_external(engine, settings, timeout=5.0)
            try:
                conn.execute("SELECT 1").fetchone()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 - показываем причину
            QMessageBox.warning(
                self, "Подключение",
                f"Не удалось подключиться:\n{secrets_store.sanitize(str(exc))}",
            )
            return
        QMessageBox.information(
            self, "Подключение",
            f"{get_dialect(engine).title}: подключение работает.",
        )

    # ------------------------------------------------------------------ #
    #  Подтверждение
    # ------------------------------------------------------------------ #
    def selected_engine(self) -> str:
        """Выбранный движок: sqlite, postgresql, mssql или oracle."""
        return str(self.engine_combo.currentData() or "sqlite")

    def selected_path(self) -> Path:
        """Выбранный путь к базе данных SQLite."""
        return Path(self.path_edit.text().strip())

    def _accept(self) -> None:
        """Проверяет настройки, сохраняет их в config.json и закрывает окно."""
        engine = self.selected_engine()
        if engine == "sqlite":
            self._accept_sqlite()
            return
        self._accept_external(engine)

    def _accept_sqlite(self) -> None:
        text = self.path_edit.text().strip()
        if not text:
            QMessageBox.information(self, "Смена базы", "Укажите файл базы данных.")
            return
        target = Path(text)
        if target.is_dir():
            QMessageBox.information(
                self, "Смена базы", "Укажите файл базы данных, а не каталог."
            )
            return
        if target.suffix.lower() not in (".db", ".sqlite", ".sqlite3", ""):
            QMessageBox.information(
                self, "Смена базы", "Файл базы должен иметь расширение .db."
            )
            return
        self.changed_fields = ["engine", "path"]
        self.config.set("database", "engine", "sqlite")
        self.config.set("database", "path", str(target))
        if not self._save_config():
            return
        self.accept()

    def _accept_external(self, engine: str) -> None:
        port_text = self.port_edit.text().strip()
        try:
            port = int(port_text) if port_text else 0
        except ValueError:
            QMessageBox.information(self, "Внешняя СУБД", "Порт должен быть числом.")
            return
        if port < 0 or port > 65535:
            QMessageBox.information(
                self, "Внешняя СУБД", "Порт должен быть от 0 до 65535."
            )
            return
        dsn = self.dsn_edit.text().strip()
        host = self.host_edit.text().strip() or "localhost"
        name = self.name_edit.text().strip() or "cmdb"
        if not dsn and not host:
            QMessageBox.information(
                self, "Внешняя СУБД", "Укажите хост или строку DSN."
            )
            return
        password = self.password_edit.text()
        ref = ""
        if password:
            try:
                ref = secrets_store.store_password(password)
            except Exception as exc:  # noqa: BLE001 - показать без пароля
                text = secrets_store.sanitize(str(exc), [password])
                QMessageBox.warning(
                    self, "Внешняя СУБД",
                    f"Не удалось сохранить пароль:\n{text}",
                )
                return
        windows_auth = engine == "mssql" and self.windows_check.isChecked()
        values = (
            ("engine", engine),
            ("host", host),
            ("port", port),
            ("name", name),
            ("user", "" if windows_auth else self.user_edit.text().strip()),
            ("driver", self.driver_edit.text().strip()),
            ("dsn", dsn),
            ("sslmode", self.sslmode_edit.text().strip()),
            ("options", self.options_edit.text().strip()),
            ("windows_auth", windows_auth),
        )
        changed = [key for key, _value in values]
        for key, value in values:
            self.config.set("database", key, value)
        if ref:
            self.config.set("database", "password_ref", ref)
            self.config.set("database", "password", "")
            changed.append("password")
        self.changed_fields = changed
        if not self._save_config():
            return
        self.accept()

    def _save_config(self) -> bool:
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(
                self, "Смена базы",
                f"Не удалось сохранить настройку:\n{exc}",
            )
            return False
        return True
