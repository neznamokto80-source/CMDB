"""
Диалог импорта данных из CSV или Excel.

Порядок работы:
  1. выбрать сущность и файл;
  2. увидеть предварительную проверку: какие строки загрузятся, а какие нет;
  3. загрузить строки без ошибок.

Строки с пустыми обязательными полями и с неверными значениями не грузятся.
Перед загрузкой диалог предупреждает, сколько строк пропущено и почему.
"""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from services import AppServices
from utils.fields import (
    ENTITY_KEYS,
    ENTITY_LABELS_PLURAL,
    FIELDS,
)
from utils.importer import (
    ImportFileError,
    ImportRow,
    apply_rows,
    map_columns,
    missing_required,
    prepare_rows,
    read_table,
)
from utils.paths import app_dir

# Сколько строк показывать в предварительной таблице.
PREVIEW_LIMIT = 300


class ImportDialog(QDialog):
    """Импорт CSV/Excel с проверкой обязательных полей и предпросмотром."""

    def __init__(
        self,
        services: AppServices,
        config=None,
        entity: str | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowFlags(
            self.windowFlags() & ~Qt.WindowContextHelpButtonHint
        )
        self.services = services
        self.config = config
        self.rows: list[ImportRow] = []
        self.path: Path | None = None
        self.imported = 0

        self.setWindowTitle("Импорт данных из CSV или Excel")
        self.resize(980, 620)
        self._build_ui(entity)
        self._update_summary()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self, entity: str | None) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("Раздел:"))
        self.entity_combo = QComboBox(self)
        for name in FIELDS:
            self.entity_combo.addItem(ENTITY_LABELS_PLURAL[name], name)
        if entity in FIELDS:
            self.entity_combo.setCurrentIndex(self.entity_combo.findData(entity))
        self.entity_combo.currentIndexChanged.connect(self._reload)
        top.addWidget(self.entity_combo)

        self.path_label = QLabel("Файл не выбран")
        self.path_label.setObjectName("hint")
        top.addWidget(self.path_label, 1)

        self.choose_button = QPushButton("Выбрать файл…")
        self.choose_button.setObjectName("secondary")
        self.choose_button.clicked.connect(self.choose_file)
        top.addWidget(self.choose_button)
        root.addLayout(top)

        self.hint = QLabel(
            "Первая строка файла — заголовки: подписи полей («Код РМ») или их "
            "имена (code). Обязательные поля нельзя оставлять пустыми."
        )
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        self.table = QTableWidget(self)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        root.addWidget(self.table, 1)

        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.load_button = QPushButton("Загрузить")
        self.load_button.setObjectName("primary")
        self.load_button.setEnabled(False)
        self.load_button.clicked.connect(self.load_data)
        buttons.addWidget(self.load_button)

        close_button = QPushButton("Закрыть")
        close_button.setObjectName("secondary")
        close_button.clicked.connect(self.reject)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

    # ------------------------------------------------------------------ #
    #  Чтение и проверка
    # ------------------------------------------------------------------ #
    def choose_file(self) -> None:
        """Выбор файла и сразу предварительная проверка."""
        start = str(self.config.export_dir if self.config else app_dir() / "exports")
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Файл для импорта",
            start,
            "Таблицы (*.csv *.xlsx *.xlsm *.ods *.txt);;CSV (*.csv);;"
            "Excel (*.xlsx *.xlsm);;OpenDocument (*.ods)",
        )
        if not path:
            return
        self.path = Path(path)
        self.path_label.setText(str(self.path))
        self._reload()

    def _entity(self) -> str:
        return str(self.entity_combo.currentData())

    def _reload(self) -> None:
        """Перечитывает файл при смене файла или раздела."""
        self.rows = []
        self.imported = 0
        if self.path is None:
            self._update_summary()
            return
        try:
            table = read_table(self.path)
        except ImportFileError as exc:
            self.rows = []
            self._update_summary()
            QMessageBox.critical(self, "Импорт", str(exc))
            return

        if not table:
            self.rows = []
            self._update_summary()
            QMessageBox.warning(self, "Импорт", "Файл пустой.")
            return

        headers = table[0]
        entity = self._entity()
        mapping = map_columns(entity, headers)
        missing = missing_required(entity, mapping)
        self.rows = prepare_rows(entity, headers, table, self.services.entity_service(entity))
        self._fill_table(entity, headers, mapping)
        self._update_summary()

        if missing:
            names = ", ".join(f"«{field.label}»" for field in missing)
            QMessageBox.warning(
                self,
                "Нет обязательных колонок",
                f"В файле нет колонок обязательных полей: {names}.\n\n"
                "Проверьте заголовки. Строки без этих данных загрузить нельзя.",
            )

    def _fill_table(self, entity: str, headers: list, mapping: dict[str, int]) -> None:
        """Показывает строки файла и результат проверки."""
        key_field = ENTITY_KEYS[entity]
        columns = [("__row__", "Строка"), ("__key__", "Ключ")]
        columns += [(field.name, field.label) for field in FIELDS[entity]]
        columns.append(("__status__", "Проверка"))

        self.table.clear()
        self.table.setColumnCount(len(columns))
        self.table.setHorizontalHeaderLabels([label for _name, label in columns])
        shown = self.rows[:PREVIEW_LIMIT]
        self.table.setRowCount(len(shown))

        for row_index, row in enumerate(shown):
            item = QTableWidgetItem(str(row.number))
            item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row_index, 0, item)
            key = str(row.values.get(key_field, "") or "")
            self.table.setItem(row_index, 1, QTableWidgetItem(key))

            for column, (name, _label) in enumerate(columns[2:-1], start=2):
                text = str(row.values.get(name, "") or "")
                cell = QTableWidgetItem(text)
                if name == key_field and not text:
                    cell.setBackground(QColor("#f38ba8"))
                self.table.setItem(row_index, column, cell)

            check = QTableWidgetItem(
                "Готово" if row.ok else "; ".join(row.errors)
            )
            if not row.ok:
                check.setForeground(QColor("#f38ba8"))
            self.table.setItem(row_index, len(columns) - 1, check)

        self.table.resizeColumnsToContents()
        for index in range(self.table.columnCount()):
            self.table.setColumnWidth(
                index, max(80, min(320, self.table.columnWidth(index)))
            )

    # ------------------------------------------------------------------ #
    #  Итоги и загрузка
    # ------------------------------------------------------------------ #
    def _update_summary(self) -> None:
        """Текст «готово / с ошибками» и доступность кнопки."""
        total = len(self.rows)
        bad = sum(1 for row in self.rows if not row.ok)
        good = total - bad
        if total == 0:
            text = "Выберите файл, чтобы проверить данные."
        else:
            text = (
                f"Строк в файле: {total}. Готово к загрузке: {good}. "
                f"С ошибками: {bad}."
            )
            if total > PREVIEW_LIMIT:
                text += f" В таблице показаны первые {PREVIEW_LIMIT}."
            if bad:
                text += " Строки с ошибками не будут загружены."
        self.summary.setText(text)
        self.summary.setObjectName("hint")
        self.load_button.setEnabled(good > 0)

    def load_data(self) -> None:
        """Загружает строки без ошибок после подтверждения."""
        good = [row for row in self.rows if row.ok]
        bad = len(self.rows) - len(good)
        if not good:
            QMessageBox.warning(
                self,
                "Импорт",
                "Нет строк без ошибок. Заполните обязательные поля в файле "
                "и выберите его снова.",
            )
            return
        if bad:
            answer = QMessageBox.question(
                self,
                "Есть строки с ошибками",
                f"Строк с ошибками: {bad}. Они не будут загружены.\n\n"
                f"Загрузить {len(good)} корректных строк?",
            )
            if answer != QMessageBox.Yes:
                return

        result = apply_rows(self.services.entity_service(self._entity()), self.rows)
        self.imported = result.imported
        text = f"Загружено строк: {result.imported}.\nПропущено: {result.skipped}."
        if result.errors:
            text += "\n\nПервые ошибки:\n" + "\n".join(result.errors[:10])
        box = QMessageBox(self)
        box.setWindowTitle("Импорт завершён")
        box.setIcon(QMessageBox.Information if result.imported else QMessageBox.Warning)
        box.setText(text)
        box.exec_()
        if result.imported:
            self.accept()
        else:
            self._reload()
