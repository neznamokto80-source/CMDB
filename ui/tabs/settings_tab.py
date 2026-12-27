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
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from utils.access import ROLES, normalize_role
from utils.fields import ENTITY_LABELS
from ui.design.widgets import Card, PageHeader, SectionHeader, make_button
from ui.dialogs.prefix_dialog import PrefixDialog
from ui.dialogs.portal_settings_dialog import PortalSettingsDialog
from utils.numbering import NUMBERING_ENTITIES, number_prefix
from utils.testdb import default_test_db_path


class SettingsTab(QWidget):
    """Настройки приложения: база данных и номера записей."""

    #: Пользователь подтвердил смену файла БД (путь).
    databaseChangeRequested = pyqtSignal(str)

    def __init__(self, services, config, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        # Прокрутка: на невысоком окне группы не сжимаются и не налезают.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)
        scroll.setWidget(content)

        self.page_header = PageHeader(
            "Настройки", "База данных, номера записей, доступ и резервные копии", content
        )
        root.addWidget(self.page_header)

        intro = QLabel(
            "Настройки сохраняются в config.json рядом с программой. "
            "Путь к базе применяется после перезапуска."
        )
        intro.setObjectName("hint")
        intro.setWordWrap(True)
        root.addWidget(intro)

        self.database_group = self._build_database_group()
        root.addWidget(self.database_group)
        root.addWidget(self._build_numbering_group())
        root.addWidget(self._build_access_group())
        root.addWidget(self._build_backup_group())
        root.addWidget(self._build_import_export_group())
        root.addWidget(self._build_portal_group())
        root.addStretch(1)

    def _build_database_group(self) -> Card:
        """Файл базы данных, с которым приложение запускается."""
        group = Card()
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        layout.addWidget(SectionHeader("База данных", group))

        row = QHBoxLayout()
        row.setSpacing(8)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Путь к файлу .db")
        browse = make_button("Обзор…", "secondary", parent=group)
        browse.clicked.connect(self._browse_database)
        test = make_button("Тестовая БД", "secondary", parent=group)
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
        apply_button = make_button("Применить и перезапустить", "primary", parent=group)
        apply_button.clicked.connect(self._apply_database)
        actions.addWidget(apply_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        return group

    def _build_numbering_group(self) -> Card:
        """Префиксы номеров: сводка и отдельное окно заполнения."""
        group = Card()
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        layout.addWidget(SectionHeader("Префиксы номеров", group))

        self.numbering_summary = QLabel("")
        self.numbering_summary.setWordWrap(True)
        layout.addWidget(self.numbering_summary)

        hint = QLabel(
            "Пример: префикс «PC-» даёт номер PC-0001, затем PC-0002. "
            "Номер выдаётся автоматически: в поле записи его не вводят."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        actions = QHBoxLayout()
        edit_button = make_button("Заполнить префиксы…", "primary", parent=group)
        edit_button.setToolTip("Открыть окно с полями префиксов")
        edit_button.clicked.connect(self.edit_prefixes)
        actions.addWidget(edit_button)
        self.numbering_hint = QLabel("")
        self.numbering_hint.setObjectName("hint")
        actions.addWidget(self.numbering_hint, 1)
        layout.addLayout(actions)
        return group

    def _build_access_group(self) -> Card:
        """Пользователь, роль и кто сейчас работает с базой."""
        group = Card()
        outer = QVBoxLayout(group)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(8)
        outer.addWidget(SectionHeader("Доступ и активные пользователи", group))
        layout = QFormLayout()
        layout.setSpacing(8)
        outer.addLayout(layout)

        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("Имя для истории и журнала")
        layout.addRow("Пользователь", self.user_edit)

        self.role_combo = QComboBox()
        for value, label in ROLES:
            self.role_combo.addItem(label, value)
        index = self.role_combo.findData(self.services.role)
        if index >= 0:
            self.role_combo.setCurrentIndex(index)
        # Роль хранится в базе, а не в config.json: здесь только показ.
        self.role_combo.setEnabled(False)
        self.role_combo.setToolTip(
            "Роль меняется в окне «Пользователи и роли» (Файл)"
        )
        layout.addRow("Роль", self.role_combo)

        self.network_hint = QLabel("")
        self.network_hint.setObjectName("hint")
        self.network_hint.setWordWrap(True)
        layout.addRow("База", self.network_hint)

        row = QHBoxLayout()
        row.setSpacing(8)
        save = make_button("Сохранить доступ", "primary", parent=group)
        save.clicked.connect(self.save_access)
        show = make_button("Кто работает", "secondary", parent=group)
        show.clicked.connect(self.show_active_users)
        row.addWidget(save)
        row.addWidget(show)
        self.access_hint = QLabel("")
        self.access_hint.setObjectName("hint")
        row.addWidget(self.access_hint, 1)
        layout.addRow("", row)
        return group

    def save_access(self) -> bool:
        """Логин и роль теперь в базе: config.json их не задаёт."""
        self.access_hint.setText(
            "Логин и роль выдаёт администратор: Файл → Пользователи и роли. "
            "Правка config.json больше не даёт прав."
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

    def _build_portal_group(self) -> Card:
        """Портал заявителя: включение и настройки."""
        group = Card()
        outer = QVBoxLayout(group)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(8)
        outer.addWidget(SectionHeader("Портал заявителя", group))
        self.portal_enabled_box = QCheckBox("Портал заявителя включён")
        try:
            section = self.config.section("portal") if hasattr(self.config, "section") else {}
            enabled = bool(section.get("enabled", True)) if isinstance(section, dict) else True
        except Exception:  # noqa: BLE001
            enabled = True
        self.portal_enabled_box.setChecked(enabled)
        self.portal_enabled_box.stateChanged.connect(self._on_portal_toggle)
        outer.addWidget(self.portal_enabled_box)
        row = QHBoxLayout()
        self.portal_settings_btn = make_button("Настройки портала…", "primary", parent=group)
        self.portal_settings_btn.clicked.connect(self._open_portal_settings)
        row.addWidget(self.portal_settings_btn)
        self.portal_note = QLabel("Портал работает в веб-версии. После смены галочки "
               "перезапустите веб-службу. Настройки портала — отдельное окно.")
        self.portal_note.setObjectName("hint")
        self.portal_note.setWordWrap(True)
        row.addWidget(self.portal_note, 1)
        outer.addLayout(row)
        return group

    def _on_portal_toggle(self) -> None:
        try:
            self.config.set("portal", "enabled", bool(self.portal_enabled_box.isChecked()))
            self.config.save()
        except OSError:
            pass

    def _open_portal_settings(self) -> None:
        dlg = PortalSettingsDialog(self.config, self)
        dlg.exec_()
        try:
            section = self.config.section("portal") if hasattr(self.config, "section") else {}
            enabled = bool(section.get("enabled", True)) if isinstance(section, dict) else True
        except Exception:  # noqa: BLE001
            enabled = True
        self.portal_enabled_box.setChecked(enabled)

    def _build_backup_group(self) -> Card:
        """Резервные копии: каталог, число копий, создание сейчас."""
        group = Card()
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        layout.addWidget(SectionHeader("Резервные копии", group))
        row = QHBoxLayout()
        row.addWidget(QLabel("Каталог копий:"))
        self.backup_dir_edit = QLineEdit()
        self.backup_dir_edit.setPlaceholderText("data/backup")
        row.addWidget(self.backup_dir_edit, 1)
        browse = make_button("Обзор…", "secondary", parent=group)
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
        create = make_button("Создать копию сейчас", "primary", parent=group)
        create.clicked.connect(self._create_backup)
        save = make_button("Сохранить", "secondary", parent=group)
        save.clicked.connect(self.save_backup_settings)
        actions.addWidget(create)
        actions.addWidget(save)
        self.backup_hint = QLabel("")
        self.backup_hint.setObjectName("hint")
        actions.addWidget(self.backup_hint, 1)
        layout.addLayout(actions)
        return group

    def _build_import_export_group(self) -> Card:
        """Импорт и экспорт: разделитель CSV, строгая проверка кодов."""
        group = Card()
        outer = QVBoxLayout(group)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(8)
        outer.addWidget(SectionHeader("Импорт и экспорт", group))
        layout = QFormLayout()
        layout.setSpacing(8)
        outer.addLayout(layout)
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
        save = make_button("Сохранить", "primary", parent=group)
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
    def apply_role(self) -> None:
        """Скрывает путь к БД и подсказки о службе у не-администратора."""
        admin = bool(getattr(self.services, "can_admin", True))
        if hasattr(self, "database_group"):
            self.database_group.setVisible(admin)
        if hasattr(self, "database_hint"):
            self.database_hint.setVisible(admin)
        if hasattr(self, "path_edit"):
            self.path_edit.setVisible(admin)
        if hasattr(self, "network_hint"):
            self.network_hint.setVisible(admin)
        if hasattr(self, "portal_note"):
            self.portal_note.setVisible(admin)

    def refresh(self) -> None:
        """Показывает сохранённые значения."""
        self.path_edit.setText(str(self.config.db_path))
        self.database_hint.setText(f"Сейчас открыта база: {self.services.database.path}")
        self._show_prefix_summary()
        self.backup_dir_edit.setText(str(self.config.value("database", "backup_dir", "data/backup")))
        self.backup_keep_edit.setText(str(self.config.backup_keep))
        self.backup_on_start_box.setChecked(bool(self.config.backup_on_start))
        self.delimiter_edit.setText(self.config.csv_delimiter[:1] or ";")
        self.lenient_box.setChecked(bool(self.config.lenient_codes))
        try:
            self.portal_enabled_box.setChecked(bool(self.config.section("portal").get("enabled", True)))
        except Exception:  # noqa: BLE001
            self.portal_enabled_box.setChecked(True)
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

    def _show_prefix_summary(self) -> None:
        """Показывает текущие префиксы одной строкой."""
        parts = [
            f"{ENTITY_LABELS[entity]} — {number_prefix(self.config, entity)}"
            for entity in NUMBERING_ENTITIES
        ]
        self.numbering_summary.setText("Сейчас: " + "; ".join(parts) + ".")

    def edit_prefixes(self) -> bool:
        """Открывает окно заполнения префиксов. False — окно закрыто без сохранения."""
        dialog = PrefixDialog(self.config, self)
        if not dialog.exec_():
            return False
        self._show_prefix_summary()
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
