"""
Смена базы данных из интерфейса.

Можно выбрать любой файл БД, открыть готовую тестовую базу с демо-данными
или пересоздать её. После подтверждения приложение сохраняет путь и
перезапускается с новой базой.
"""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtWidgets import (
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
    QVBoxLayout,
)

from utils.db_warning import warning_for_engine
from utils.testdb import default_test_db_path, ensure_test_database, create_test_database


class DatabaseDialog(QDialog):
    """Диалог выбора файла базы данных."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Смена базы данных")
        self.resize(640, 340)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        current = QLabel(f"Текущая база: {config.db_path}")
        current.setWordWrap(True)
        current.setObjectName("hint")
        layout.addWidget(current)

        group = QGroupBox("Новая база данных")
        form = QFormLayout(group)
        form.setContentsMargins(16, 12, 16, 12)
        form.setSpacing(8)

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit(str(config.db_path))
        self.path_edit.setPlaceholderText("Путь к файлу .db")
        browse_button = QPushButton("Обзор…")
        browse_button.setObjectName("secondary")
        browse_button.clicked.connect(self._browse)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse_button)
        form.addRow("Файл БД", path_row)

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
        form.addRow("Тестовая БД", test_row)
        layout.addWidget(group)

        self.hint = QLabel(
            f"Тестовая база: {default_test_db_path()}\n"
            "После переключения приложение перезапустится с выбранной базой."
        )
        self.hint.setWordWrap(True)
        self.hint.setObjectName("hint")
        layout.addWidget(self.hint)

        # Предупреждение о внешней СУБД: показывается для PostgreSQL,
        # MSSQL и Oracle, работу не блокирует.
        self.engine_warning = QLabel("")
        self.engine_warning.setWordWrap(True)
        self.engine_warning.setObjectName("hint")
        layout.addWidget(self.engine_warning)
        self.show_engine_warning(
            config.value("database", "engine", "sqlite")
        )
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Переключить и перезапустить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def show_engine_warning(self, engine) -> str:
        """Показывает предупреждение для внешнего движка."""
        text = warning_for_engine(engine)
        self.engine_warning.setText(text)
        self.engine_warning.setVisible(bool(text))
        return text

    # ------------------------------------------------------------------ #
    #  Выбор пути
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
    #  Подтверждение
    # ------------------------------------------------------------------ #
    def selected_path(self) -> Path:
        """Выбранный путь к базе данных."""
        return Path(self.path_edit.text().strip())

    def _accept(self) -> None:
        """Проверяет путь и закрывает диалог."""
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
        self.accept()
