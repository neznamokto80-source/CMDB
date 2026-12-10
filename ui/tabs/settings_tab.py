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
                "Префикс подставляется в поле номера. Номер после него "
                "вводит пользователь."
            )
            self._prefix_edits[entity] = edit
            form.addRow(ENTITY_LABELS[entity], edit)
        layout.addLayout(form)

        hint = QLabel(
            "Пример: префикс «PC-» и номер 0001 дают PC-0001. "
            "Пустой префикс разрешён: номер вводится целиком."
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

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Показывает сохранённые значения."""
        self.path_edit.setText(str(self.config.db_path))
        self.database_hint.setText(f"Сейчас открыта база: {self.services.database.path}")
        for entity, edit in self._prefix_edits.items():
            edit.setText(number_prefix(self.config, entity))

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
