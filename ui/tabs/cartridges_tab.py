"""Вкладка «Справочники → Картриджи».

Модели картриджей принтеров. Модель можно добавить, изменить и удалить.
В окне картриджа выбираются принтеры из справочника принтеров, к которым
он подходит. Удаление мягкое: в таблице остаётся пометка deleted = 1,
запись скрывается из интерфейса, а новая модель с тем же названием получает
новый номер.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.design.widgets import Card, EmptyState, FlowLayout, PageHeader, make_button
from ui.dialogs.column_settings_dialog import ColumnSettingsDialog
from ui.dialogs.changes_dialog import (
    ReviewField,
    diff_fields,
    review_changes,
    snapshot,
)
from ui.tablefit import fit_columns
from ui.widgets.search_widget import SearchLineEdit
from utils.column_settings import (
    apply_column_settings,
    load_column_settings,
    reset_column_settings as reset_columns_setting,
    save_column_settings,
)
from utils.errors import CmdbError

COLUMN_DEFS = (
    ("model", "Модель картриджа"),
    ("printers", "Принтеры"),
    ("usage", "Принтеров"),
    ("stock_on_hand", "Остаток"),
    ("comment", "Комментарий"),
)
COLUMNS = tuple(label for _key, label in COLUMN_DEFS)


class CartridgeDialog(QDialog):
    """Добавление и изменение модели картриджа."""

    def __init__(self, services, item: dict | None = None, parent=None):
        super().__init__(parent)
        self.services = services
        self.item = item
        self.selected_printers: list[str] = []
        self.printer_labels: dict[str, str] = {}
        self.setWindowTitle(
            f"Изменение картриджа: {item['model']}" if item else "Новый картридж"
        )
        # Окно по содержимому: форма и список привязанных принтеров видны
        # целиком, новая строка не прячется в маленьком окне.
        self.setMinimumSize(560, 480)
        self.resize(660, 580)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setRowWrapPolicy(QFormLayout.DontWrapRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.model_edit = QLineEdit(self)
        self.model_edit.setPlaceholderText("Например: HP 106A")
        self.model_edit.setMinimumWidth(300)
        self.comment_edit = QLineEdit(self)
        self.comment_edit.setPlaceholderText("Свободный текст")
        if item is not None:
            self.model_edit.setText(str(item.get("model") or ""))
            self.comment_edit.setText(str(item.get("comment") or ""))
        form.addRow("Модель картриджа *", self.model_edit)
        form.addRow("Комментарий", self.comment_edit)
        layout.addLayout(form)

        printer_title = QLabel("Принтеры из справочника, к которым подходит картридж")
        printer_title.setObjectName("hint")
        printer_title.setWordWrap(True)
        layout.addWidget(printer_title)

        pick_row = QHBoxLayout()
        self.printer_combo = QComboBox(self)
        self.printer_combo.setEditable(False)
        self._load_printers()
        pick_row.addWidget(self.printer_combo, 1)
        attach_button = QPushButton("Привязать")
        attach_button.setObjectName("secondary")
        attach_button.clicked.connect(self._attach_printer)
        pick_row.addWidget(attach_button)
        layout.addLayout(pick_row)

        self.printers_table = QTableWidget(0, 1, self)
        self.printers_table.setHorizontalHeaderLabels(["Привязанные принтеры"])
        self.printers_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.printers_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.printers_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.printers_table.setAlternatingRowColors(True)
        self.printers_table.setWordWrap(True)
        self.printers_table.verticalHeader().setVisible(False)
        self.printers_table.horizontalHeader().setStretchLastSection(True)
        self.printers_table.horizontalHeader().setMinimumSectionSize(120)
        self.printers_table.setMinimumHeight(220)
        layout.addWidget(self.printers_table, 1)

        detach_row = QHBoxLayout()
        detach_button = QPushButton("Отвязать")
        detach_button.setObjectName("danger")
        detach_button.clicked.connect(self._detach_printer)
        detach_row.addWidget(detach_button)
        detach_row.addStretch(1)
        layout.addLayout(detach_row)

        if item is not None:
            for printer in self.services.maintenance.cartridge_printers(
                int(item["cartridge_id"])
            ):
                number = str(printer.get("inventory_no") or "").strip()
                if not number:
                    continue
                self.printer_labels[number] = (
                    self.services.maintenance.printer_label(printer)
                )
                if number not in self.selected_printers:
                    self.selected_printers.append(number)
            self._refresh_printers()

        self._initial_values = snapshot(self._review_fields())

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_button = make_button("Отмена", "ghost", parent=self)
        cancel_button.clicked.connect(self.reject)
        save_button = make_button("Проверить", "primary", parent=self)
        save_button.clicked.connect(self.review)
        buttons.addWidget(cancel_button)
        buttons.addWidget(save_button)
        layout.addLayout(buttons)

    def _printers_text(self) -> str:
        """Привязанные принтеры одной строкой."""
        return ", ".join(
            self.printer_labels.get(number, number)
            for number in self.selected_printers
        )

    def _review_fields(self) -> list[ReviewField]:
        """Поля картриджа для окна изменений."""
        return [
            ReviewField("model", "Модель картриджа", widget=self.model_edit),
            ReviewField("comment", "Комментарий", widget=self.comment_edit),
            ReviewField("printers", "Принтеры", getter=self._printers_text),
        ]

    def review(self) -> None:
        """Показывает изменения и сохраняет после подтверждения."""
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self.accept()

    def _load_printers(self) -> None:
        """Заполняет выпадающий список принтеров из справочника принтеров."""
        rows: list[dict] = []
        try:
            rows = self.services.printers.list_current()
        except Exception as exc:  # noqa: BLE001 - окно не должно падать
            self.printer_combo.addItem("Не удалось прочитать принтеры", "")
            self.printer_combo.setToolTip(str(exc))
            return
        self.printer_combo.addItem("— выберите принтер —", "")
        for printer in sorted(
            rows, key=lambda row: str(row.get("inventory_no") or "")
        ):
            number = str(printer.get("inventory_no") or "").strip()
            if not number:
                continue
            label = self.services.maintenance.printer_label(printer)
            self.printer_labels[number] = label
            self.printer_combo.addItem(label, number)

    def _refresh_printers(self) -> None:
        self.printers_table.setRowCount(len(self.selected_printers))
        for row, number in enumerate(self.selected_printers):
            cell = QTableWidgetItem(
                self.printer_labels.get(number, number)
            )
            cell.setData(Qt.UserRole, number)
            self.printers_table.setItem(row, 0, cell)
        self.printers_table.resizeRowsToContents()
        fit_columns(self.printers_table)

    def _select_printer_row(self, row: int) -> None:
        """Выделяет строку принтера и прокручивает к ней таблицу."""
        if not self.selected_printers:
            self.printers_table.clearSelection()
            return
        row = max(0, min(row, self.printers_table.rowCount() - 1))
        self.printers_table.selectRow(row)
        cell = self.printers_table.item(row, 0)
        if cell is not None:
            self.printers_table.scrollToItem(
                cell, QAbstractItemView.PositionAtCenter
            )

    def _attach_printer(self) -> None:
        number = str(self.printer_combo.currentData() or "").strip()
        if not number:
            QMessageBox.information(self, "Картриджи", "Выберите принтер из списка.")
            return
        if number in self.selected_printers:
            QMessageBox.information(
                self, "Картриджи", "Этот принтер уже привязан."
            )
            return
        self.selected_printers.append(number)
        self._refresh_printers()
        # Только что привязанный принтер сразу виден и выделен.
        self._select_printer_row(len(self.selected_printers) - 1)
        self.printer_combo.setCurrentIndex(0)

    def _detach_printer(self) -> None:
        rows = self.printers_table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(
                self, "Картриджи", "Выберите принтер в списке."
            )
            return
        removed_row = rows[0].row()
        cell = self.printers_table.item(removed_row, 0)
        number = str(cell.data(Qt.UserRole) or "") if cell is not None else ""
        self.selected_printers = [
            value for value in self.selected_printers if value != number
        ]
        self._refresh_printers()
        self._select_printer_row(min(removed_row, len(self.selected_printers) - 1))

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        model = self.model_edit.text().strip()
        if not model:
            QMessageBox.information(self, "Картриджи", "Укажите модель картриджа.")
            return
        try:
            if self.item is not None:
                updated = self.services.maintenance.update_cartridge(
                    int(self.item["cartridge_id"]),
                    model,
                    str(self.item.get("printer_model") or ""),
                    self.comment_edit.text(),
                    user=self.services.user,
                    printers=list(self.selected_printers),
                )
                if not updated:
                    QMessageBox.warning(
                        self, "Картриджи", "Картридж не найден в справочнике."
                    )
                    return
            else:
                self.services.maintenance.add_cartridge(
                    model,
                    "",
                    self.comment_edit.text(),
                    user=self.services.user,
                    printers=list(self.selected_printers),
                )
        except CmdbError as exc:
            QMessageBox.warning(self, "Картриджи", str(exc))
            return
        QDialog.accept(self)


class CartridgesTab(QWidget):
    """Справочник моделей картриджей."""

    recordsChanged = pyqtSignal()

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.items: list[dict] = []
        self._columns = list(COLUMN_DEFS)
        self.column_settings = load_column_settings(
            self.config, "cartridges", self._columns
        )
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader(
            "Картриджи", "Модели картриджей принтеров", self
        )
        root.addWidget(self.page_header)

        hint = QLabel(
            "Модели картриджей принтеров. В окне картриджа выберите принтеры "
            "из справочника принтеров. Удаление только помечает модель "
            "удалённой в базе: в интерфейсе она пропадает, новая модель с тем "
            "же названием получит новый номер."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.search = SearchLineEdit(
            "Поиск по модели картриджа, принтеру или комментарию…", parent=self
        )
        self.search.setMinimumWidth(280)
        self.search.searchTriggered.connect(lambda _text: self.refresh())
        root.addWidget(self.search)

        actions_container = QWidget(self)
        actions = FlowLayout(actions_container, margin=0, spacing=8)
        self.add_button = make_button("Добавить", "primary", parent=self)
        self.add_button.clicked.connect(self.open_create)
        self.edit_button = make_button("Изменить", "secondary", parent=self)
        self.edit_button.clicked.connect(self.open_edit)
        self.delete_button = make_button("Удалить", "danger", parent=self)
        self.delete_button.clicked.connect(self.open_delete)
        self.columns_button = make_button("Столбцы", "secondary", parent=self)
        self.columns_button.setToolTip(
            "Показать, скрыть и изменить порядок столбцов"
        )
        self.columns_button.clicked.connect(self.open_column_settings)
        for button in (
            self.add_button, self.edit_button, self.delete_button,
            self.columns_button,
        ):
            actions.addWidget(button)
        root.addWidget(actions_container)

        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)

        self.table = QTableWidget(0, len(COLUMNS), table_card)
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(True)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(90)
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        header.setContextMenuPolicy(Qt.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_columns_menu)
        self.table.setColumnWidth(0, 200)
        self.table.setColumnWidth(1, 280)
        self.table.doubleClicked.connect(lambda _index: self.open_edit())
        table_layout.addWidget(self.table, 1)

        self.empty_state = EmptyState("Картриджей нет.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)

        root.addWidget(table_card, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

    def refresh(self) -> None:
        """Перечитывает справочник картриджей с учётом поиска."""
        try:
            items = self.services.maintenance.cartridges()
        except Exception as exc:  # noqa: BLE001 - раздел не должен падать
            self.items = []
            self.hint.setText(f"Не удалось прочитать картриджи: {exc}")
            return
        query = self.search.text().strip().casefold()
        if query:
            items = [
                item for item in items
                if query in " ".join(
                    str(item.get(key) or "")
                    for key in ("model", "printers_text", "printer_model", "comment")
                ).casefold()
            ]
        self.items = items
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            printers_text = str(item.get("printers_text") or "")
            cells = (
                str(item.get("model") or ""),
                printers_text,
                str(item.get("usage") or 0),
                str(item.get("stock_on_hand") or 0),
                str(item.get("comment") or ""),
            )
            for column, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if column == 0:
                    cell.setData(Qt.UserRole, item)
                if column in (2, 3):
                    cell.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                self.table.setItem(row, column, cell)
        if self.items:
            self.table.resizeRowsToContents()
        self.hint.setText(
            f"Найдено картриджей: {len(self.items)}."
            if query else f"Картриджей в справочнике: {len(self.items)}."
        )
        if hasattr(self, "empty_state"):
            self.empty_state.setVisible(len(self.items) == 0)
        self._apply_column_settings()

    # ------------------------------------------------------------------ #
    #  Настройка столбцов
    # ------------------------------------------------------------------ #
    def _apply_column_settings(self) -> None:
        """Применяет к таблице скрытие и порядок столбцов."""
        self.column_settings = apply_column_settings(
            self.table, self._columns, self.column_settings
        )

    def set_column_settings(self, settings: dict, save: bool = True) -> dict:
        """Задаёт настройку столбцов, при необходимости сохраняет её."""
        if save:
            self.column_settings = save_column_settings(
                self.config, "cartridges", self._columns, settings
            )
        else:
            self.column_settings = apply_column_settings(
                self.table, self._columns, settings
            )
            return self.column_settings
        self._apply_column_settings()
        return self.column_settings

    def reset_column_settings(self) -> dict:
        """Сбрасывает настройку столбцов вкладки к умолчанию."""
        self.column_settings = reset_columns_setting(
            self.config, "cartridges", self._columns
        )
        self._apply_column_settings()
        return self.column_settings

    def open_column_settings(self) -> None:
        """Открывает окно настройки столбцов."""
        dialog = ColumnSettingsDialog(
            self._columns, self.column_settings, self
        )
        if dialog.exec_() == QDialog.Accepted:
            self.set_column_settings(dialog.result_settings())

    def _show_columns_menu(self, pos) -> None:
        """Контекстное меню по заголовку таблицы."""
        menu = QMenu(self)
        setup = menu.addAction("Настройка столбцов…")
        setup.triggered.connect(self.open_column_settings)
        reset = menu.addAction("Сбросить настройку столбцов")
        reset.triggered.connect(self.reset_column_settings)
        menu.exec_(self.table.horizontalHeader().mapToGlobal(pos))

    def refresh_theme(self) -> None:
        """Обновляет элементы после смены темы."""
        if hasattr(self, "page_header"):
            self.page_header.refresh_theme()
        for button in (
            getattr(self, "add_button", None),
            getattr(self, "edit_button", None),
            getattr(self, "delete_button", None),
            getattr(self, "columns_button", None),
        ):
            if button is not None and hasattr(button, "refresh_theme"):
                button.refresh_theme()

    def selected_item(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        cell = self.table.item(rows[0].row(), 0)
        return cell.data(Qt.UserRole) if cell is not None else None

    def _require_item(self) -> dict | None:
        item = self.selected_item()
        if item is None:
            QMessageBox.information(
                self, "Картриджи", "Выберите модель в таблице."
            )
        return item

    def _select_cartridge(self, model: str = "",
                          cartridge_id: int | None = None) -> bool:
        """Выделяет картридж в таблице и прокручивает к нему список."""
        self.table.clearSelection()
        for row, item in enumerate(self.items):
            if cartridge_id is not None:
                match = int(item.get("cartridge_id") or 0) == int(cartridge_id)
            else:
                match = (
                    str(item.get("model") or "").strip().casefold()
                    == str(model or "").strip().casefold()
                )
            if not match:
                continue
            self.table.selectRow(row)
            cell = self.table.item(row, 0)
            if cell is not None:
                self.table.scrollToItem(cell, QAbstractItemView.PositionAtCenter)
            return True
        return False

    def select_cartridge(self, model: str = "",
                         cartridge_id: int | None = None) -> bool:
        """Публичный выбор картриджа: при необходимости сбрасывает поиск."""
        if self._select_cartridge(model, cartridge_id):
            return True
        if self.search.text().strip():
            self.search.blockSignals(True)
            self.search.setText("")
            self.search.blockSignals(False)
            self.refresh()
            return self._select_cartridge(model, cartridge_id)
        return False

    def open_create(self) -> None:
        """Добавляет модель картриджа."""
        known = {int(item.get("cartridge_id") or 0) for item in self.items}
        dialog = CartridgeDialog(self.services, None, self)
        if dialog.exec_() == QDialog.Accepted:
            model = dialog.model_edit.text().strip()
            self.refresh()
            added = [
                item for item in self.items
                if int(item.get("cartridge_id") or 0) not in known
            ]
            if added:
                target = max(added, key=lambda row: int(row.get("cartridge_id") or 0))
                self.select_cartridge(cartridge_id=int(target.get("cartridge_id") or 0))
            else:
                self.select_cartridge(model=model)
            self.recordsChanged.emit()

    def open_edit(self) -> None:
        """Меняет модель картриджа."""
        item = self._require_item()
        if item is None:
            return
        cartridge_id = int(item.get("cartridge_id") or 0)
        dialog = CartridgeDialog(self.services, item, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.select_cartridge(model=dialog.model_edit.text().strip(),
                                  cartridge_id=cartridge_id)
            self.recordsChanged.emit()

    def open_delete(self) -> None:
        """Мягко удаляет модель картриджа."""
        item = self._require_item()
        if item is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить картридж",
            f"Удалить модель «{item['model']}» из справочника?\n\n"
            "Она останется в базе помеченной как удалённая и не будет "
            "показываться в интерфейсе.",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.services.maintenance.delete_cartridge(
                int(item["cartridge_id"]), user=self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Картриджи", str(exc))
            return
        self.refresh()
        self.recordsChanged.emit()


__all__ = ["CartridgesTab", "CartridgeDialog"]
