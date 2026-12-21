"""
Диалог импорта данных из CSV, Excel или ODS.

Порядок работы:
  1. выбрать раздел и файл (у книги можно выбрать лист);
  2. проверить, какая колонка файла идёт в какое поле;
  3. увидеть предварительную проверку и действие по строке;
  4. загрузить: новые записи создаются, существующие обновляются.

Сопоставление колонок запоминается для такого же набора заголовков.
Кнопка «Все листы» загружает книгу целиком: раздел определяется по заголовкам.
"""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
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
from utils.fields import ENTITY_KEYS, ENTITY_LABELS, ENTITY_LABELS_PLURAL, FIELDS
from utils.importer import (
    ImportFileError,
    ImportRow,
    apply_rows,
    apply_scanner_rows,
    detect_entity,
    is_scanner_headers,
    map_columns,
    missing_required,
    prepare_rows,
    prepare_scanner_rows,
    read_sheets,
)
from utils.paths import app_dir
from ui import style
from ui.design.theme import theme_manager
from ui.tablefit import fit_columns

# Сколько строк показывать в предварительной таблице.
PREVIEW_LIMIT = 300


class ImportDialog(QDialog):
    """Импорт CSV/Excel/ODS с проверкой и предпросмотром."""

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
        self.scanner_mode: bool = False
        self.path: Path | None = None
        self.sheets: list[tuple[str, list[list]]] = []
        self.imported = 0
        self.mapping_combos: dict[str, QComboBox] = {}

        self.setWindowTitle("Импорт данных из CSV, Excel или ODS")
        self.resize(1080, 720)
        self._build_ui(entity)
        theme_manager().themeChanged.connect(self.refresh_theme)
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
        self.entity_combo.currentIndexChanged.connect(self._entity_changed)
        top.addWidget(self.entity_combo)

        self.path_label = QLabel("Файл не выбран")
        self.path_label.setObjectName("hint")
        top.addWidget(self.path_label, 1)

        self.choose_button = QPushButton("Выбрать файл…")
        self.choose_button.setObjectName("secondary")
        self.choose_button.clicked.connect(self.choose_file)
        top.addWidget(self.choose_button)
        root.addLayout(top)

        sheet_row = QHBoxLayout()
        sheet_row.addWidget(QLabel("Лист:"))
        self.sheet_combo = QComboBox(self)
        self.sheet_combo.setMinimumWidth(220)
        self.sheet_combo.currentIndexChanged.connect(self._reload)
        sheet_row.addWidget(self.sheet_combo)
        self.sheet_combo.setEnabled(False)
        sheet_row.addStretch(1)
        root.addLayout(sheet_row)

        self.hint = QLabel(
            "Первая строка — заголовки. Ниже выберите, какая колонка файла "
            "идёт в какое поле. Обязательные поля отмечены «*»."
        )
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        self.mapping_group = QGroupBox("Сопоставление колонок")
        self.mapping_layout = QVBoxLayout(self.mapping_group)
        self.mapping_layout.setContentsMargins(12, 8, 12, 8)
        self.mapping_group.setVisible(False)
        root.addWidget(self.mapping_group)

        options = QHBoxLayout()
        self.update_box = QCheckBox(
            "Обновлять существующие записи (совпадение по ключу)"
        )
        self.update_box.toggled.connect(self._recompute)
        options.addWidget(self.update_box)
        options.addStretch(1)
        root.addLayout(options)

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
        self.all_button = QPushButton("Загрузить все листы…")
        self.all_button.setObjectName("secondary")
        self.all_button.setEnabled(False)
        self.all_button.setToolTip(
            "Определить раздел по заголовкам каждого листа и загрузить книгу целиком"
        )
        self.all_button.clicked.connect(self.load_all_sheets)
        buttons.addWidget(self.all_button)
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
    #  Чтение файла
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
        try:
            self.sheets = read_sheets(self.path)
        except ImportFileError as exc:
            self.sheets = []
            self.sheet_combo.clear()
            QMessageBox.critical(self, "Импорт", str(exc))
            self._update_summary()
            return
        self.sheet_combo.blockSignals(True)
        self.sheet_combo.clear()
        for index, (title, rows) in enumerate(self.sheets):
            name = title or f"Лист {index + 1}"
            self.sheet_combo.addItem(f"{name} ({max(0, len(rows) - 1)} строк)", index)
        self.sheet_combo.blockSignals(False)
        self.sheet_combo.setEnabled(len(self.sheets) > 1)
        self.all_button.setEnabled(len(self.sheets) > 1)
        self.sheet_combo.setCurrentIndex(0)
        self._reload()

    def _entity(self) -> str:
        return str(self.entity_combo.currentData())

    def _entity_changed(self) -> None:
        """Смена раздела: заново строит сопоставление и проверку."""
        self._reload()

    def _sheet_rows(self) -> list[list]:
        index = self.sheet_combo.currentData()
        if index is None or index >= len(self.sheets):
            return []
        return self.sheets[int(index)][1]

    def _headers(self) -> list:
        rows = self._sheet_rows()
        return list(rows[0]) if rows else []

    def _reload(self) -> None:
        """Перечитывает лист при смене файла, листа или раздела."""
        self.rows = []
        self.imported = 0
        table = self._sheet_rows()
        if not table:
            self.scanner_mode = False
            self.entity_combo.setEnabled(True)
            self.mapping_group.setVisible(False)
            self.mapping_combos = {}
            self._update_summary()
            if self.path is not None:
                QMessageBox.warning(self, "Импорт", "Лист пустой.")
            return

        headers = list(table[0])
        self.scanner_mode = is_scanner_headers(headers)
        self.entity_combo.setEnabled(not self.scanner_mode)
        if self.scanner_mode:
            self.mapping_group.setVisible(False)
            self.mapping_combos = {}
            self.hint.setText(
                "Файл распознан как экспорт сканера «CMDB Сканер». "
                "Раздел техники определяется по префиксу инвентарного номера."
            )
            self._recompute()
            return

        entity = self._entity()
        mapping = self._saved_mapping(entity, headers)
        if not mapping:
            mapping = map_columns(entity, headers)
        self._build_mapping(entity, headers, mapping)
        self._recompute()

    # ------------------------------------------------------------------ #
    #  Сопоставление колонок
    # ------------------------------------------------------------------ #
    def _mapping_signature(self, headers: list) -> str:
        return "|".join(str(header or "").strip().casefold() for header in headers)

    def _saved_mapping(self, entity: str, headers: list) -> dict[str, int]:
        """Сопоставление, сохранённое для такого же набора заголовков."""
        if self.config is None:
            return {}
        stored = self.config.value("import_mapping", entity, {}) or {}
        saved = stored.get(self._mapping_signature(headers)) if isinstance(stored, dict) else None
        if not isinstance(saved, dict):
            return {}
        mapping: dict[str, int] = {}
        for field, title in saved.items():
            for index, header in enumerate(headers):
                if str(header or "").strip() == str(title):
                    mapping[str(field)] = index
                    break
        return mapping

    def _save_mapping(self, entity: str, headers: list, mapping: dict[str, int]) -> None:
        """Запоминает сопоставление для этого набора заголовков."""
        if self.config is None or not mapping:
            return
        stored = self.config.value("import_mapping", entity, {}) or {}
        if not isinstance(stored, dict):
            stored = {}
        stored[self._mapping_signature(headers)] = {
            name: str(headers[index]) for name, index in mapping.items()
        }
        self.config.set("import_mapping", entity, stored)
        try:
            self.config.save()
        except OSError:
            pass  # сопоставление — удобство, а не данные

    def _build_mapping(self, entity: str, headers: list, mapping: dict[str, int]) -> None:
        """Строит список «поле — колонка файла»."""
        while self.mapping_layout.count():
            item = self.mapping_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        row_widget = QTableWidget(len(FIELDS[entity]), 2, self.mapping_group)
        row_widget.setHorizontalHeaderLabels(["Поле", "Колонка файла"])
        row_widget.verticalHeader().setVisible(False)
        row_widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
        row_widget.setSelectionMode(QAbstractItemView.NoSelection)
        row_widget.horizontalHeader().setStretchLastSection(True)
        row_widget.setMaximumHeight(230)
        self.mapping_combos = {}

        for row, field in enumerate(FIELDS[entity]):
            caption = field.label + (" *" if field.required else "")
            row_widget.setItem(row, 0, QTableWidgetItem(caption))
            combo = QComboBox(row_widget)
            combo.addItem("— нет —", -1)
            for index, header in enumerate(headers):
                text = str(header or "").strip()
                if text:
                    combo.addItem(text, index)
            index = mapping.get(field.name)
            position = combo.findData(index) if index is not None else 0
            combo.setCurrentIndex(position if position >= 0 else 0)
            combo.currentIndexChanged.connect(self._mapping_changed)
            self.mapping_combos[field.name] = combo
            row_widget.setCellWidget(row, 1, combo)

        fit_columns(row_widget)
        row_widget.setColumnWidth(1, max(220, row_widget.columnWidth(1)))
        self.mapping_layout.addWidget(row_widget)
        self.mapping_group.setVisible(True)

    def _current_mapping(self) -> dict[str, int]:
        """Текущее сопоставление из формы."""
        mapping: dict[str, int] = {}
        for name, combo in self.mapping_combos.items():
            index = int(combo.currentData())
            if index >= 0:
                mapping[name] = index
        return mapping

    def _mapping_changed(self) -> None:
        """Пользователь поменял колонку: пересчитываем проверку и запоминаем."""
        self._save_mapping(self._entity(), self._headers(), self._current_mapping())
        self._recompute()

    # ------------------------------------------------------------------ #
    #  Проверка и таблица
    # ------------------------------------------------------------------ #
    def _recompute(self) -> None:
        """Проверяет строки листа с текущими настройками."""
        table = self._sheet_rows()
        if not table:
            self.rows = []
            self._fill_table(self._entity(), [], {})
            self._update_summary()
            return
        headers = list(table[0])
        if self.scanner_mode:
            self.rows = prepare_scanner_rows(
                headers,
                table,
                self.services,
                update_existing=self.update_box.isChecked(),
            )
            self._fill_table("scanner", headers, {})
            self._update_summary()
            self.all_button.setEnabled(False)
            return
        entity = self._entity()
        mapping = self._current_mapping()
        self.rows = prepare_rows(
            entity,
            headers,
            table,
            self.services.entity_service(entity),
            mapping=mapping,
            update_existing=self.update_box.isChecked(),
        )
        self._fill_table(entity, headers, mapping)
        self._update_summary()

        missing = missing_required(entity, mapping)
        if missing:
            names = ", ".join(f"«{field.label}»" for field in missing)
            self.hint.setText(
                f"В файле не выбраны обязательные колонки: {names}. "
                "Укажите их в сопоставлении."
            )
        else:
            self.hint.setText(
                "Первая строка — заголовки. Ниже выберите, какая колонка файла "
                "идёт в какое поле. Обязательные поля отмечены «*»."
            )
        self.all_button.setEnabled(len(self.sheets) > 1)

    def _fill_table(self, entity: str, headers: list, mapping: dict[str, int]) -> None:
        """Показывает строки файла и результат проверки."""
        if entity == "scanner":
            columns = [
                ("__row__", "Строка"),
                ("__entity__", "Раздел"),
                ("__key__", "Найденная запись"),
                ("__changes__", "Изменятся поля"),
                ("__status__", "Действие"),
            ]
            self.table.clear()
            self.table.setColumnCount(len(columns))
            self.table.setHorizontalHeaderLabels([label for _name, label in columns])
            shown = self.rows[:PREVIEW_LIMIT]
            self.table.setRowCount(len(shown))
            for row_index, row in enumerate(shown):
                item = QTableWidgetItem(str(row.number))
                item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row_index, 0, item)
                self.table.setItem(
                    row_index, 1,
                    QTableWidgetItem(ENTITY_LABELS_PLURAL.get(row.entity, row.entity)),
                )
                self.table.setItem(row_index, 2, QTableWidgetItem(str(row.key)))
                changes = ", ".join(sorted(row.changes))
                cell = QTableWidgetItem(changes)
                if row.changes:
                    cell.setToolTip("Изменится: " + ", ".join(sorted(row.changes)))
                self.table.setItem(row_index, 3, cell)
                if row.ok:
                    check = QTableWidgetItem(row.action_label)
                    if row.action == "update":
                        check.setData(Qt.UserRole, "update")
                    elif row.action == "same":
                        check.setData(Qt.UserRole, "same")
                else:
                    check = QTableWidgetItem("Ошибка: " + "; ".join(row.errors))
                    check.setData(Qt.UserRole, "error")
                self.table.setItem(row_index, 4, check)
            self._recolor_items()
            fit_columns(self.table)
            for index in range(self.table.columnCount()):
                self.table.setColumnWidth(
                    index, max(80, min(320, self.table.columnWidth(index)))
                )
            return
        key_field = ENTITY_KEYS[entity]
        columns = [("__row__", "Строка"), ("__key__", "Ключ")]
        columns += [(field.name, field.label) for field in FIELDS[entity]]
        columns.append(("__status__", "Действие"))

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
                    cell.setData(Qt.UserRole, "missing_key")
                self.table.setItem(row_index, column, cell)

            if row.ok:
                check = QTableWidgetItem(row.action_label)
                if row.action == "same":
                    check.setData(Qt.UserRole, "same")
                elif row.action == "update":
                    check.setData(Qt.UserRole, "update")
                    if row.changes:
                        check.setToolTip(
                            "Изменится: " + ", ".join(sorted(row.changes))
                        )
            else:
                check = QTableWidgetItem("Ошибка: " + "; ".join(row.errors))
                check.setData(Qt.UserRole, "error")
            self.table.setItem(row_index, len(columns) - 1, check)
        self._recolor_items()

        fit_columns(self.table)
        for index in range(self.table.columnCount()):
            self.table.setColumnWidth(
                index, max(80, min(320, self.table.columnWidth(index)))
            )

    def _recolor_items(self) -> None:
        """Раскрашивает ячейки предпросмотра цветами текущей темы."""
        missing = style.error_color()
        muted = style.muted_color()
        accent = style.accent_color()
        for row_index in range(self.table.rowCount()):
            for column_index in range(self.table.columnCount()):
                item = self.table.item(row_index, column_index)
                if item is None:
                    continue
                tag = item.data(Qt.UserRole)
                if tag == "missing_key":
                    item.setBackground(missing)
                elif tag == "same":
                    item.setForeground(muted)
                elif tag == "update":
                    item.setForeground(accent)
                elif tag == "error":
                    item.setForeground(missing)

    def refresh_theme(self, *_args) -> None:
        """Перекрашивает предпросмотр после смены темы."""
        self._recolor_items()

    # ------------------------------------------------------------------ #
    #  Итоги и загрузка
    # ------------------------------------------------------------------ #
    def _update_summary(self) -> None:
        """Текст «готово / с ошибками» и доступность кнопки."""
        total = len(self.rows)
        bad = sum(1 for row in self.rows if not row.ok)
        good = total - bad
        creates = sum(1 for row in self.rows if row.ok and row.action == "create")
        updates = sum(1 for row in self.rows if row.ok and row.action == "update")
        same = sum(1 for row in self.rows if row.ok and row.action == "same")
        if total == 0:
            text = "Выберите файл, чтобы проверить данные."
        else:
            text = (
                f"Строк в листе: {total}. Создать: {creates}. "
                f"Обновить: {updates}. Без изменений: {same}. "
                f"С ошибками: {bad}."
            )
            if total > PREVIEW_LIMIT:
                text += f" В таблице показаны первые {PREVIEW_LIMIT}."
            if bad:
                text += " Строки с ошибками не будут загружены."
        self.summary.setText(text)
        self.summary.setObjectName("hint")
        self.load_button.setEnabled(good > 0 and creates + updates > 0)

    def _report(self, result, title: str = "Импорт завершён") -> None:
        """Показывает итог загрузки."""
        text = (
            f"Создано записей: {result.imported}.\n"
            f"Обновлено записей: {result.updated}.\n"
            f"Пропущено: {result.skipped}."
        )
        if result.errors:
            text += "\n\nПервые ошибки:\n" + "\n".join(result.errors[:10])
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(
            QMessageBox.Information
            if result.imported or result.updated
            else QMessageBox.Warning
        )
        box.setText(text)
        box.exec_()

    def load_data(self) -> None:
        """Загружает строки без ошибок после подтверждения."""
        good = [row for row in self.rows if row.ok]
        bad = len(self.rows) - len(good)
        if not good:
            QMessageBox.warning(
                self,
                "Импорт",
                "Нет строк без ошибок. Проверьте сопоставление колонок и данные.",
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

        if not self.scanner_mode:
            self._save_mapping(self._entity(), self._headers(), self._current_mapping())
        if self.scanner_mode:
            result = apply_scanner_rows(
                self.services,
                self.rows,
                update_existing=self.update_box.isChecked(),
            )
        else:
            result = apply_rows(
                self.services.entity_service(self._entity()),
                self.rows,
                update_existing=self.update_box.isChecked(),
            )
        self.imported = result.imported + result.updated
        self._report(result)
        if self.imported:
            self.accept()
        else:
            self._recompute()

    def load_all_sheets(self) -> None:
        """Загружает все листы книги: раздел определяется по заголовкам."""
        if len(self.sheets) < 2:
            return
        plan: list[tuple[str, str | None, list[ImportRow], bool]] = []
        skipped: list[str] = []
        for title, table in self.sheets:
            if not table or not any(str(cell or "").strip() for cell in table[0]):
                continue
            headers = list(table[0])
            if is_scanner_headers(headers):
                rows = prepare_scanner_rows(
                    headers,
                    table,
                    self.services,
                    update_existing=self.update_box.isChecked(),
                )
                plan.append((title, None, rows, True))
                continue
            entity = detect_entity(headers)
            if not entity:
                sheet_name = title or "лист без названия"
                skipped.append(
                    f"Лист {sheet_name} пропущен: не формат сканера"
                )
                continue
            rows = prepare_rows(
                entity,
                headers,
                table,
                self.services.entity_service(entity),
                update_existing=self.update_box.isChecked(),
            )
            plan.append((title, entity, rows, False))

        if not plan:
            QMessageBox.warning(
                self,
                "Все листы",
                "Не удалось определить раздел ни для одного листа. "
                "Загрузите лист по одному с ручным сопоставлением колонок.",
            )
            return

        lines = []
        for title, entity, rows, is_scanner in plan:
            label = "Сканер" if is_scanner else ENTITY_LABELS_PLURAL[entity]
            lines.append(
                f"{title or 'Лист'}: {label} — строк "
                f"{sum(1 for row in rows if row.ok)}"
            )
        if skipped:
            lines.append("Пропущены: " + ", ".join(skipped))
        if QMessageBox.question(
            self,
            "Загрузить все листы",
            "Будут загружены листы:\n" + "\n".join(lines) + "\n\nПродолжить?",
        ) != QMessageBox.Yes:
            return

        created = updated = failed = 0
        unchanged = 0
        errors: list[str] = []
        for title, entity, rows, is_scanner in plan:
            if is_scanner:
                result = apply_scanner_rows(
                    self.services,
                    rows,
                    update_existing=self.update_box.isChecked(),
                )
            else:
                result = apply_rows(
                    self.services.entity_service(entity),
                    rows,
                    update_existing=self.update_box.isChecked(),
                )
            created += result.imported
            updated += result.updated
            unchanged += result.unchanged
            failed += result.skipped
            errors.extend(f"{title}: {error}" for error in result.errors[:3])
        box = QMessageBox(self)
        box.setWindowTitle("Все листы")
        box.setIcon(QMessageBox.Information if created or updated else QMessageBox.Warning)
        text = (
            f"Обновлено: {updated}.\nБез изменений: {unchanged}.\n"
            f"Ошибок: {failed}."
        )
        if skipped:
            text += "\n\n" + "\n".join(skipped)
        if errors:
            text += "\n\n" + "\n".join(errors[:10])
        box.setText(text)
        box.exec_()
        if created or updated:
            self.imported = created + updated
            self.accept()
