"""
Раздел «Настройки».

Правит настройки, которые нужны до начала работы: файл базы данных по
умолчанию и префиксы номеров новых записей. Путь к БД применяется после
перезапуска: приложение закрывается и открывается с выбранным файлом.
Префиксы действуют сразу: их читает каждая новая форма записи.
"""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from utils.access import ROLES, normalize_role
from utils.fields import ENTITY_LABELS
from utils.numbering import (
    NUMBERING_ENTITIES,
    normalize_prefix,
    number_prefix,
    prefix_is_valid,
)
from utils.testdb import default_test_db_path


class SettingsTab(QWidget):
    """Настройки приложения: база данных и номера записей."""

    #: Пользователь подтвердил смену файла БД (путь).
    databaseChangeRequested = pyqtSignal(str)

    def __init__(self, services, config, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self._prefix_edits: dict[str, QLineEdit] = {}
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        intro = QLabel(
            "Настройки сохраняются в config.json рядом с программой. "
            "Путь к базе применяется после перезапуска."
        )
        intro.setObjectName("hint")
        intro.setWordWrap(True)
        root.addWidget(intro)

        root.addWidget(self._build_database_group())
        root.addWidget(self._build_numbering_group())
        root.addWidget(self._build_access_group())
        root.addWidget(self._build_backup_group())
        root.addWidget(self._build_import_export_group())
        root.addStretch(1)

    def _build_database_group(self) -> QGroupBox:
        """Файл базы данных, с которым приложение запускается."""
        group = QGroupBox("База данных")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)

        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Путь к файлу .db")
        browse = QPushButton("Обзор…")
        browse.setObjectName("secondary")
        browse.clicked.connect(self._browse_database)
        test = QPushButton("Тестовая БД")
        test.setObjectName("secondary")
        test.setToolTip("Подставить путь к тестовой базе data/cmdb_test.db")
        test.clicked.connect(self._use_test_database)
        row.addWidget(self.path_edit, 1)
        row.addWidget(browse)
        row.addWidget(test)
        layout.addLayout(row)

        self.database_hint = QLabel("")
        self.database_hint.setObjectName("hint")
        self.database_hint.setWordWrap(True)
        layout.addWidget(self.database_hint)

        actions = QHBoxLayout()
        apply_button = QPushButton("Применить и перезапустить")
        apply_button.setObjectName("primary")
        apply_button.clicked.connect(self._apply_database)
        actions.addWidget(apply_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        return group

    def _build_numbering_group(self) -> QGroupBox:
        """Префиксы номеров новых записей по разделам."""
        group = QGroupBox("Префиксы номеров")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(8)
        for entity in NUMBERING_ENTITIES:
            edit = QLineEdit()
            edit.setPlaceholderText("например: PC-")
            edit.setMaxLength(16)
            edit.setToolTip(
                "Префикс подставляется в номер новой записи. Номер после "
                "него система выдаёт сама — следующий свободный."
            )
            self._prefix_edits[entity] = edit
            form.addRow(ENTITY_LABELS[entity], edit)
        layout.addLayout(form)

        hint = QLabel(
            "Пример: префикс «PC-» даёт номер PC-0001, затем PC-0002. "
            "Номер выдаётся автоматически: в поле записи его не вводят."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        actions = QHBoxLayout()
        save_button = QPushButton("Сохранить префиксы")
        save_button.setObjectName("primary")
        save_button.clicked.connect(self.save_prefixes)
        actions.addWidget(save_button)
        self.numbering_hint = QLabel("")
        self.numbering_hint.setObjectName("hint")
        actions.addWidget(self.numbering_hint, 1)
        layout.addLayout(actions)
        return group

    def _build_access_group(self) -> QGroupBox:
        """Пользователь, роль и кто сейчас работает с базой."""
        group = QGroupBox("Доступ и активные пользователи")
        layout = QFormLayout(group)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)

        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("Имя для истории и журнала")
        layout.addRow("Пользователь", self.user_edit)

        self.role_combo = QComboBox()
        for value, label in ROLES:
            self.role_combo.addItem(label, value)
        layout.addRow("Роль", self.role_combo)

        self.network_hint = QLabel("")
        self.network_hint.setObjectName("hint")
        self.network_hint.setWordWrap(True)
        layout.addRow("База", self.network_hint)

        row = QHBoxLayout()
        save = QPushButton("Сохранить доступ")
        save.setObjectName("primary")
        save.clicked.connect(self.save_access)
        show = QPushButton("Кто работает")
        show.setObjectName("secondary")
        show.clicked.connect(self.show_active_users)
        row.addWidget(save)
        row.addWidget(show)
        self.access_hint = QLabel("")
        self.access_hint.setObjectName("hint")
        row.addWidget(self.access_hint, 1)
        layout.addRow("", row)
        return group

    def save_access(self) -> bool:
        """Сохраняет имя пользователя и роль."""
        user = self.user_edit.text().strip()
        role = str(self.role_combo.currentData() or "viewer")
        self.config.set("user", "current_user", user)
        self.config.set("access", "role", role)
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(self, "Настройки", f"Не удалось сохранить:\n{exc}")
            return False
        self.access_hint.setText(
            "Сохранено. Роль применится после перезапуска программы."
        )
        return True

    def show_active_users(self) -> None:
        """Показывает, кто ещё работает с этой базой."""
        try:
            active = self.services.sessions.active()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Активные пользователи", str(exc))
            return
        if not active:
            QMessageBox.information(self, "Активные пользователи", "Список пуст.")
            return
        lines = [
            f"{item['user_login']} · {item.get('host_name') or '—'} · с {item['started_at']}"
            for item in active
        ]
        QMessageBox.information(
            self, "Активные пользователи", "\n".join(lines)
        )

    def _build_backup_group(self) -> QGroupBox:
        """Резервные копии: каталог, число копий, создание сейчас."""
        group = QGroupBox("Резервные копии")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(QLabel("Каталог копий:"))
        self.backup_dir_edit = QLineEdit()
        self.backup_dir_edit.setPlaceholderText("data/backup")
        row.addWidget(self.backup_dir_edit, 1)
        browse = QPushButton("Обзор…")
        browse.setObjectName("secondary")
        browse.clicked.connect(self._browse_backup_dir)
        row.addWidget(browse)
        layout.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Хранить копий:"))
        self.backup_keep_edit = QLineEdit()
        self.backup_keep_edit.setMaximumWidth(80)
        row2.addWidget(self.backup_keep_edit)
        self.backup_on_start_box = QCheckBox("Копия при запуске")
        row2.addWidget(self.backup_on_start_box)
        row2.addStretch(1)
        layout.addLayout(row2)
        actions = QHBoxLayout()
        create = QPushButton("Создать копию сейчас")
        create.setObjectName("primary")
        create.clicked.connect(self._create_backup)
        save = QPushButton("Сохранить")
        save.setObjectName("secondary")
        save.clicked.connect(self.save_backup_settings)
        actions.addWidget(create)
        actions.addWidget(save)
        self.backup_hint = QLabel("")
        self.backup_hint.setObjectName("hint")
        actions.addWidget(self.backup_hint, 1)
        layout.addLayout(actions)
        return group

    def _build_import_export_group(self) -> QGroupBox:
        """Импорт и экспорт: разделитель CSV, строгая проверка кодов."""
        group = QGroupBox("Импорт и экспорт")
        layout = QFormLayout(group)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        self.delimiter_edit = QLineEdit()
        self.delimiter_edit.setMaximumWidth(80)
        self.delimiter_edit.setToolTip("Один символ: ; или ,")
        layout.addRow("Разделитель CSV", self.delimiter_edit)
        self.lenient_box = QCheckBox("Мягкая проверка кодов и номеров")
        self.lenient_box.setToolTip(
            "Если выключено — строгая проверка: только буквы, цифры, точка, слэш и дефис."
        )
        layout.addRow("Строгая проверка кодов", self.lenient_box)
        row = QHBoxLayout()
        save = QPushButton("Сохранить")
        save.setObjectName("primary")
        save.clicked.connect(self.save_import_export)
        row.addWidget(save)
        self.import_export_hint = QLabel("")
        self.import_export_hint.setObjectName("hint")
        row.addWidget(self.import_export_hint, 1)
        layout.addRow("", row)
        return group

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Показывает сохранённые значения."""
        self.path_edit.setText(str(self.config.db_path))
        self.database_hint.setText(f"Сейчас открыта база: {self.services.database.path}")
        for entity, edit in self._prefix_edits.items():
            edit.setText(number_prefix(self.config, entity))
        self.backup_dir_edit.setText(str(self.config.value("database", "backup_dir", "data/backup")))
        self.backup_keep_edit.setText(str(self.config.backup_keep))
        self.backup_on_start_box.setChecked(bool(self.config.backup_on_start))
        self.delimiter_edit.setText(self.config.csv_delimiter[:1] or ";")
        self.lenient_box.setChecked(bool(self.config.lenient_codes))
        self.user_edit.setText(str(self.config.value("user", "current_user", "") or ""))
        role = normalize_role(getattr(self.config, "role", "admin"))
        index = self.role_combo.findData(role)
        if index >= 0:
            self.role_combo.setCurrentIndex(index)
        mode = "сетевая" if getattr(self.config, "db_is_network", False) else "локальная"
        writes = "по очереди (замок)" if getattr(self.config, "serialize_writes", False) else "обычная"
        self.network_hint.setText(f"База {mode}; запись: {writes}.")
        self.access_hint.setText("")
        self.backup_hint.setText("")
        self.import_export_hint.setText("")

    def save_prefixes(self) -> bool:
        """Проверяет и сохраняет префиксы. False — есть ошибка."""
        for entity, edit in self._prefix_edits.items():
            text = normalize_prefix(edit.text())
            if not prefix_is_valid(text):
                QMessageBox.warning(
                    self,
                    "Проверьте настройки",
                    f"{ENTITY_LABELS[entity]}: в префиксе допустимы буквы, "
                    "цифры, точка, косая черта и дефис (до 16 символов).",
                )
                edit.setFocus()
                return False
        for entity, edit in self._prefix_edits.items():
            self.config.set("numbering", entity, normalize_prefix(edit.text()))
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(
                self, "Настройки", f"Не удалось сохранить настройку:\n{exc}"
            )
            return False
        self.numbering_hint.setText("Префиксы сохранены.")
        return True

    def save_backup_settings(self) -> bool:
        """Сохраняет настройки резервных копий."""
        keep_text = self.backup_keep_edit.text().strip()
        try:
            keep = max(1, int(keep_text)) if keep_text else 7
        except ValueError:
            QMessageBox.warning(self, "Настройки", "Число копий должно быть числом.")
            self.backup_keep_edit.setFocus()
            return False
        self.config.set("database", "backup_dir", self.backup_dir_edit.text().strip() or "data/backup")
        self.config.set("database", "backup_keep", keep)
        self.config.set("database", "backup_on_start", bool(self.backup_on_start_box.isChecked()))
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(self, "Настройки", f"Не удалось сохранить:\n{exc}")
            return False
        self.backup_hint.setText("Настройки копий сохранены.")
        return True

    def save_import_export(self) -> bool:
        """Сохраняет разделитель CSV и строгость проверки кодов."""
        delimiter = self.delimiter_edit.text().strip()
        if len(delimiter) != 1:
            QMessageBox.warning(self, "Настройки", "Разделитель CSV — один символ: ; или ,")
            self.delimiter_edit.setFocus()
            return False
        self.config.set("export", "csv_delimiter", delimiter)
        self.config.set("validation", "lenient_codes", bool(self.lenient_box.isChecked()))
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(self, "Настройки", f"Не удалось сохранить:\n{exc}")
            return False
        self.import_export_hint.setText("Сохранено. Строгая проверка применится при следующем запуске.")
        return True

    def _browse_backup_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Каталог резервных копий")
        if chosen:
            self.backup_dir_edit.setText(chosen)

    def _create_backup(self) -> None:
        """Создаёт резервную копию сейчас."""
        if not self.save_backup_settings():
            return
        try:
            path = self.services.database.backup(self.config.backup_dir, self.config.backup_keep, force=True)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Резервная копия", f"Не удалось создать:\n{exc}")
            return
        if path is None:
            QMessageBox.warning(self, "Резервная копия", "Копия не создана.")
            return
        self.backup_hint.setText(f"Создана: {path}")

    # ------------------------------------------------------------------ #
    #  База данных
    # ------------------------------------------------------------------ #
    def _browse_database(self) -> None:
        """Выбор файла БД или нового пути для неё."""
        start = self.path_edit.text().strip() or str(self.config.db_path)
        chosen, _filter = QFileDialog.getSaveFileName(
            self,
            "Выберите файл базы данных",
            start,
            "База SQLite (*.db *.sqlite *.sqlite3);;Все файлы (*)",
        )
        if chosen:
            self.path_edit.setText(chosen)

    def _use_test_database(self) -> None:
        """Подставляет путь к тестовой базе."""
        self.path_edit.setText(str(default_test_db_path()))

    def _apply_database(self) -> None:
        """Передаёт выбранный путь главному окну для сохранения и перезапуска."""
        text = self.path_edit.text().strip()
        if not text:
            self.database_hint.setText("Укажите путь к файлу базы данных.")
            self.path_edit.setFocus()
            return
        target = Path(text).expanduser()
        if target.resolve() == Path(self.services.database.path).resolve():
            self.database_hint.setText("Эта база уже открыта.")
            return
        self.databaseChangeRequested.emit(str(target))


__all__ = ["SettingsTab"]
