"""
Выбор базы данных и настройка подключения из интерфейса.

Можно выбрать SQLite (файл), PostgreSQL, MSSQL или Oracle. Для MSSQL вход
выполняется от пользователя компьютера (Windows), логин и пароль не нужны.
Настройки сохраняются в config.json; после подтверждения приложение
перезапускается с новой базой.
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
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from db.dialect import ENGINES, get_dialect, normalize_engine
from db.external import component_status, connect_external
from utils.config import DEFAULTS
from utils.testdb import (
    create_external_test_database,
    create_test_database,
    default_test_db_path,
    ensure_test_database,
)

ENGINE_LABELS = {
    "sqlite": "SQLite (файл)",
    "postgresql": "PostgreSQL",
    "mssql": "MSSQL (SQL Server)",
    "oracle": "Oracle",
}


class DatabaseDialog(QDialog):
    """Меню выбора БД и параметров подключения."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("База данных и подключение")
        self.resize(700, 520)
        self._build_ui()
        self._load_values()
        self._update_engine()

    # ------------------------------------------------------------------ #
    #  Разметка
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        current = QLabel(f"Текущая база: {self.config.db_target}")
        current.setWordWrap(True)
        current.setObjectName("hint")
        layout.addWidget(current)

        top = QFormLayout()
        self.engine_combo = QComboBox()
        for engine in ENGINES:
            self.engine_combo.addItem(ENGINE_LABELS.get(engine, engine), engine)
        self.engine_combo.currentIndexChanged.connect(self._update_engine)
        top.addRow("Тип базы", self.engine_combo)
        layout.addLayout(top)

        # --- SQLite ---------------------------------------------------- #
        self.sqlite_group = QGroupBox("Файл SQLite")
        sqlite_form = QFormLayout(self.sqlite_group)
        path_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Путь к файлу .db")
        browse_button = QPushButton("Обзор…")
        browse_button.setObjectName("secondary")
        browse_button.clicked.connect(self._browse)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse_button)
        sqlite_form.addRow("Файл БД", path_row)

        test_row = QHBoxLayout()
        open_test_button = QPushButton("Открыть тестовую БД")
        open_test_button.setObjectName("secondary")
        open_test_button.clicked.connect(self._open_test)
        recreate_button = QPushButton("Пересоздать тестовую БД")
        recreate_button.setObjectName("secondary")
        recreate_button.clicked.connect(self._recreate_test)
        test_row.addWidget(open_test_button)
        test_row.addWidget(recreate_button)
        test_row.addStretch(1)
        sqlite_form.addRow("Тестовая БД", test_row)
        layout.addWidget(self.sqlite_group)

        # --- внешняя СУБД --------------------------------------------- #
        self.external_group = QGroupBox("Подключение к серверу")
        form = QFormLayout(self.external_group)
        self.host_edit = QLineEdit()
        self.host_edit.setPlaceholderText("например, 127.0.0.1")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(0, 65535)
        self.port_spin.setSpecialValueText("по умолчанию")
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("имя базы (или служба Oracle)")
        self.user_edit = QLineEdit()
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.windows_check = QCheckBox(
            "Вход от пользователя Windows (текущий пользователь компьютера)"
        )
        self.windows_check.setChecked(True)
        self.driver_edit = QLineEdit()
        self.driver_edit.setPlaceholderText("необязательно; пусто — подобрать")
        self.dsn_edit = QLineEdit()
        self.dsn_edit.setPlaceholderText("необязательно; готовый DSN перекрывает поля")
        form.addRow("Сервер", self.host_edit)
        form.addRow("Порт", self.port_spin)
        form.addRow("База", self.name_edit)
        form.addRow("Пользователь", self.user_edit)
        form.addRow("Пароль", self.password_edit)
        form.addRow("", self.windows_check)
        form.addRow("Драйвер ODBC", self.driver_edit)
        form.addRow("DSN", self.dsn_edit)
        external_test_row = QHBoxLayout()
        self.external_test_button = QPushButton("Создать тестовую БД на сервере")
        self.external_test_button.setObjectName("secondary")
        self.external_test_button.setToolTip(
            "Удалить таблицы выбранной базы на сервере и заполнить её "
            "тестовыми данными, включая программы и лицензии"
        )
        self.external_test_button.clicked.connect(self._recreate_external_test)
        external_test_row.addWidget(self.external_test_button)
        external_test_row.addStretch(1)
        form.addRow("Тестовая БД", external_test_row)
        layout.addWidget(self.external_group)

        self.component_label = QLabel("")
        self.component_label.setWordWrap(True)
        self.component_label.setObjectName("hint")
        layout.addWidget(self.component_label)

        self.check_button = QPushButton("Проверить подключение")
        self.check_button.setObjectName("secondary")
        self.check_button.clicked.connect(self._check_connection)
        layout.addWidget(self.check_button)

        self.hint = QLabel(
            "Настройки сохраняются в config.json. После переключения "
            "приложение перезапустится с выбранной базой."
        )
        self.hint.setWordWrap(True)
        self.hint.setObjectName("hint")
        layout.addWidget(self.hint)
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Сохранить и перезапустить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------ #
    #  Значения
    # ------------------------------------------------------------------ #
    def _load_values(self) -> None:
        section = dict(DEFAULTS.get("database", {}))
        section.update(self.config.section("database"))
        engine = normalize_engine(section.get("engine", "sqlite"))
        index = self.engine_combo.findData(engine)
        if index >= 0:
            self.engine_combo.setCurrentIndex(index)
        self.path_edit.setText(str(self.config.value("database", "path", "") or ""))
        self.host_edit.setText(str(section.get("host") or "localhost"))
        try:
            self.port_spin.setValue(int(section.get("port") or 0))
        except (TypeError, ValueError):
            self.port_spin.setValue(0)
        self.name_edit.setText(str(section.get("name") or "cmdb"))
        self.user_edit.setText(str(section.get("user") or ""))
        self.password_edit.setText(str(section.get("password") or ""))
        self.driver_edit.setText(str(section.get("driver") or ""))
        self.dsn_edit.setText(str(section.get("dsn") or ""))
        self.windows_check.setChecked(True)

    def engine(self) -> str:
        return str(self.engine_combo.currentData() or "sqlite")

    def _update_engine(self) -> None:
        engine = self.engine()
        external = engine != "sqlite"
        self.sqlite_group.setVisible(not external)
        self.external_group.setVisible(external)
        self.check_button.setVisible(True)
        status = component_status(engine)
        if status.get("ok"):
            self.component_label.setText("")
            self.component_label.setVisible(False)
        else:
            self.component_label.setText(
                f"Не хватает компонента: {status['message']}\n"
                f"Что сделать: {status['hint']}"
            )
            self.component_label.setVisible(True)
        if engine == "mssql":
            # MSSQL: всегда вход от пользователя компьютера.
            self.windows_check.setVisible(True)
            self.windows_check.setChecked(True)
            self.windows_check.setEnabled(False)
            self.user_edit.setEnabled(False)
            self.password_edit.setEnabled(False)
            self.driver_edit.setEnabled(True)
        else:
            self.windows_check.setVisible(False)
            self.user_edit.setEnabled(True)
            self.password_edit.setEnabled(True)
            self.driver_edit.setEnabled(engine in ("mssql", "oracle"))
        if engine == "postgresql":
            self.port_spin.setValue(self.port_spin.value() or 5432)
            self.name_edit.setPlaceholderText("имя базы, например cmdb")
        elif engine == "mssql":
            self.port_spin.setValue(self.port_spin.value() or 1433)
            self.name_edit.setPlaceholderText("имя базы, например cmdb")
        elif engine == "oracle":
            self.port_spin.setValue(self.port_spin.value() or 1521)
            self.name_edit.setPlaceholderText("служба Oracle, например ORCL")
        else:
            self.name_edit.setPlaceholderText("имя базы")

    # ------------------------------------------------------------------ #
    #  SQLite
    # ------------------------------------------------------------------ #
    def _browse(self) -> None:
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
        try:
            path = ensure_test_database()
        except Exception as exc:  # noqa: BLE001 - показываем причину
            QMessageBox.critical(self, "Тестовая БД", f"Не удалось создать базу:\n{exc}")
            return
        self.path_edit.setText(str(path))
        self.hint.setText(f"Выбрана тестовая база:\n{path}")

    def _recreate_test(self) -> None:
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
    #  Проверка подключения
    # ------------------------------------------------------------------ #
    def _recreate_external_test(self) -> None:
        engine = self.engine()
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
                self, "Тестовая БД", "Укажите сервер и имя базы."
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
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Тестовая БД", f"Не удалось создать базу:\n{exc}")
            return
        self.hint.setText(
            f"Тестовая БД {engine} создана: {created}\n{target}"
        )

    def _connection_settings(self) -> dict:
        engine = self.engine()
        return {
            "host": self.host_edit.text().strip() or "localhost",
            "port": int(self.port_spin.value()),
            "name": self.name_edit.text().strip() or "cmdb",
            "user": "" if engine == "mssql" else self.user_edit.text().strip(),
            "password": "" if engine == "mssql" else self.password_edit.text(),
            "driver": self.driver_edit.text().strip(),
            "dsn": self.dsn_edit.text().strip(),
            "sslmode": str(self.config.value("database", "sslmode", "") or ""),
            "options": str(self.config.value("database", "options", "") or ""),
            "windows_auth": True if engine == "mssql" else
            bool(self.config.value("database", "windows_auth", True)),
        }

    def _check_connection(self) -> None:
        engine = self.engine()
        status = component_status(engine)
        if not status.get("ok"):
            QMessageBox.warning(
                self, "Не хватает компонента",
                f"{status['message']}\n\nЧто сделать: {status['hint']}",
            )
            return
        if engine == "sqlite":
            text = self.path_edit.text().strip()
            if not text:
                QMessageBox.information(self, "Подключение", "Укажите файл базы данных.")
                return
            target = Path(text)
            if target.is_dir():
                QMessageBox.information(self, "Подключение", "Укажите файл, а не каталог.")
                return
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                import sqlite3
                conn = sqlite3.connect(str(target), timeout=3)
                conn.execute("SELECT 1").fetchone()
                conn.close()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Подключение", f"SQLite недоступен:\n{exc}")
                return
            QMessageBox.information(self, "Подключение", f"Файл доступен:\n{target}")
            return
        if self.windows_check.isVisible() and not self.dsn_edit.text().strip():
            if not self.host_edit.text().strip():
                QMessageBox.information(self, "Подключение", "Укажите сервер.")
                return
        if not self.dsn_edit.text().strip() and not self.name_edit.text().strip():
            QMessageBox.information(self, "Подключение", "Укажите имя базы.")
            return
        try:
            conn = connect_external(engine, self._connection_settings(), timeout=5.0)
            try:
                conn.execute("SELECT 1").fetchone()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 - показываем причину
            QMessageBox.warning(
                self, "Подключение",
                f"{get_dialect(engine).title}: подключиться не удалось.\n{exc}",
            )
            return
        QMessageBox.information(
            self, "Подключение", f"{get_dialect(engine).title}: подключение работает."
        )

    # ------------------------------------------------------------------ #
    #  Подтверждение
    # ------------------------------------------------------------------ #
    def selected_path(self) -> Path:
        """Выбранный путь к базе SQLite."""
        return Path(self.path_edit.text().strip())

    def save_config(self) -> bool:
        """Проверяет поля и сохраняет настройки в config.json."""
        engine = self.engine()
        if engine == "sqlite":
            text = self.path_edit.text().strip()
            if not text:
                QMessageBox.information(self, "Смена базы", "Укажите файл базы данных.")
                return False
            target = Path(text)
            if target.is_dir():
                QMessageBox.information(
                    self, "Смена базы", "Укажите файл базы данных, а не каталог."
                )
                return False
            if target.suffix.lower() not in (".db", ".sqlite", ".sqlite3", ""):
                QMessageBox.information(
                    self, "Смена базы", "Файл базы должен иметь расширение .db."
                )
                return False
            self.config.set("database", "engine", "sqlite")
            self.config.set("database", "path", str(target))
        else:
            status = component_status(engine)
            if not status.get("ok"):
                QMessageBox.warning(
                    self, "Не хватает компонента",
                    f"{status['message']}\n\nЧто сделать: {status['hint']}\n\n"
                    "Настройки можно сохранить, но подключение заработает "
                    "только после установки компонента.",
                )
            dsn = self.dsn_edit.text().strip()
            settings = self._connection_settings()
            if not dsn:
                if not settings["host"]:
                    QMessageBox.information(self, "Смена базы", "Укажите сервер.")
                    return False
                if not settings["name"]:
                    QMessageBox.information(self, "Смена базы", "Укажите имя базы.")
                    return False
                if engine == "postgresql" and not settings["user"]:
                    QMessageBox.information(
                        self, "Смена базы", "Укажите пользователя PostgreSQL."
                    )
                    return False
            self.config.set("database", "engine", engine)
            for key in ("host", "port", "name", "user", "password",
                        "driver", "dsn", "windows_auth"):
                self.config.set("database", key, settings[key])
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(
                self, "Смена базы", f"Не удалось сохранить настройку:\n{exc}"
            )
            return False
        return True

    def _accept(self) -> None:
        if self.save_config():
            self.accept()


__all__ = ["DatabaseDialog", "ENGINE_LABELS"]
