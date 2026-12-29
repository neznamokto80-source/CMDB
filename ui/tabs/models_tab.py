"""Вкладка «Справочники → Модели».

Справочник моделей техники: тип раздела, диагональ, процессор, диск, дата
производства, срок гарантии и совместимые картриджи для модели принтера.
Дата гарантии считается как дата производства плюс срок в месяцах.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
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
from utils.validators import EQUIPMENT_LABELS, EQUIPMENT_TYPES

COLUMN_DEFS = (
    ("model", "Модель"),
    ("type", "Тип"),
    ("diagonal", "Диагональ"),
    ("cpu", "Процессор"),
    ("disk_gb", "Диск, ГБ"),
    ("manufacture_date", "Дата производства"),
    ("warranty_months", "Гарантия, мес"),
    ("warranty_until", "Гарантия до"),
    ("cartridges", "Совместимые картриджи"),
    ("comment", "Комментарий"),
)
COLUMNS = tuple(label for _key, label in COLUMN_DEFS)


def _split_cartridges(text: str) -> list[str]:
    """Строка «картридж 1, картридж 2» → список без повторов."""
    result: list[str] = []
    seen: set[str] = set()
    for part in str(text or "").replace(";", ",").split(","):
        name = part.strip()
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        result.append(name)
    return result


class ModelDialog(QDialog):
    """Добавление и изменение модели техники."""

    def __init__(self, services, item: dict | None = None, parent=None):
        super().__init__(parent)
        self.services = services
        self.item = item
        self.setWindowTitle(
            f"Изменение модели: {item['model']}" if item else "Новая модель"
        )
        self.setMinimumWidth(560)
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
        self.model_edit.setPlaceholderText("Например: Dell OptiPlex 7010")
        self.device_type_combo = QComboBox(self)
        for code in EQUIPMENT_TYPES:
            self.device_type_combo.addItem(
                EQUIPMENT_LABELS.get(code, code), code
            )
        self.diagonal_edit = QLineEdit(self)
        self.diagonal_edit.setPlaceholderText("Для мониторов и ноутбуков, например 23.8")
        self.cpu_edit = QLineEdit(self)
        self.cpu_edit.setPlaceholderText("Например: Intel Core i5-12400")
        self.disk_edit = QLineEdit(self)
        self.disk_edit.setPlaceholderText("Объём диска, ГБ")
        self.manufacture_edit = QLineEdit(self)
        self.manufacture_edit.setPlaceholderText("Месяц и год: 12.2026")
        self.warranty_edit = QLineEdit(self)
        self.warranty_edit.setPlaceholderText("12")
        self.comment_edit = QLineEdit(self)
        self.comment_edit.setPlaceholderText("Свободный текст")

        form.addRow("Модель *", self.model_edit)
        form.addRow("Тип техники *", self.device_type_combo)
        form.addRow("Диагональ, \"", self.diagonal_edit)
        form.addRow("Процессор", self.cpu_edit)
        form.addRow("Диск, ГБ", self.disk_edit)
        form.addRow("Дата производства", self.manufacture_edit)
        form.addRow("Гарантия, мес", self.warranty_edit)
        form.addRow("Комментарий", self.comment_edit)
        layout.addLayout(form)

        self.cartridge_group = QGroupBox(
            "Совместимые картриджи (для модели принтера)", self
        )
        cartridge_layout = QVBoxLayout(self.cartridge_group)
        cartridge_layout.setContentsMargins(10, 8, 10, 8)
        cartridge_layout.setSpacing(6)
        self.cartridges_list = QListWidget(self.cartridge_group)
        self.cartridges_list.setMaximumHeight(130)
        cartridge_layout.addWidget(self.cartridges_list)
        new_row = QHBoxLayout()
        new_row.addWidget(QLabel("Добавить картриджи:"))
        self.new_cartridges_edit = QLineEdit(self.cartridge_group)
        self.new_cartridges_edit.setPlaceholderText(
            "Названия через запятую, если модели ещё нет в справочнике"
        )
        new_row.addWidget(self.new_cartridges_edit, 1)
        cartridge_layout.addLayout(new_row)
        self.cartridge_hint = QLabel(
            "Отмеченные картриджи подтягиваются принтерам этой модели "
            "и не дублируются."
        )
        self.cartridge_hint.setObjectName("hint")
        self.cartridge_hint.setWordWrap(True)
        cartridge_layout.addWidget(self.cartridge_hint)
        layout.addWidget(self.cartridge_group)

        self._fill_cartridges()
        if item is not None:
            self._load_item(item)
        else:
            self.warranty_edit.setText("12")
        self.device_type_combo.currentIndexChanged.connect(
            self._sync_cartridge_visibility
        )
        self._sync_cartridge_visibility()

        self._initial_values = snapshot(self._review_fields())

        buttons_container = QWidget(self)
        buttons = FlowLayout(buttons_container, margin=0, spacing=6)
        cancel_button = make_button("Отмена", "ghost", parent=self)
        cancel_button.clicked.connect(self.reject)
        save_button = make_button("Проверить", "primary", parent=self)
        save_button.clicked.connect(self.review)
        buttons.addWidget(cancel_button)
        buttons.addWidget(save_button)
        layout.addWidget(buttons_container)

    def _fill_cartridges(self) -> None:
        """Заполняет список моделей картриджей из справочника."""
        names: list[str] = []
        try:
            names = list(self.services.maintenance.cartridge_models())
        except Exception:  # noqa: BLE001 - справочник не ломает окно
            names = []
        selected = list((self.item or {}).get("cartridges") or [])
        all_names: list[str] = []
        seen: set[str] = set()
        for name in list(names) + list(selected):
            text = str(name or "").strip()
            if not text or text.casefold() in seen:
                continue
            seen.add(text.casefold())
            all_names.append(text)
        selected_keys = {str(name).strip().casefold() for name in selected}
        self.cartridges_list.clear()
        for name in all_names:
            entry = QListWidgetItem(name)
            entry.setFlags(entry.flags() | Qt.ItemIsUserCheckable)
            entry.setCheckState(
                Qt.Checked if name.casefold() in selected_keys else Qt.Unchecked
            )
            self.cartridges_list.addItem(entry)

    def _load_item(self, item: dict) -> None:
        self.model_edit.setText(str(item.get("model") or ""))
        type_code = str(item.get("device_type") or "")
        index = self.device_type_combo.findData(type_code)
        if index >= 0:
            self.device_type_combo.setCurrentIndex(index)
        self.diagonal_edit.setText(
            "" if item.get("diagonal") is None else str(item.get("diagonal"))
        )
        self.cpu_edit.setText(str(item.get("cpu") or ""))
        self.disk_edit.setText(
            "" if item.get("disk_gb") is None else str(item.get("disk_gb"))
        )
        manufacture = str(item.get("manufacture_date") or "")
        if len(manufacture) >= 7 and manufacture[4] == "-":
            manufacture = f"{manufacture[5:7]}.{manufacture[:4]}"
        self.manufacture_edit.setText(manufacture)
        months = item.get("warranty_months")
        self.warranty_edit.setText("12" if months is None else str(months))
        self.comment_edit.setText(str(item.get("comment") or ""))

    def _sync_cartridge_visibility(self) -> None:
        is_printer = str(self.device_type_combo.currentData() or "") == "printer"
        self.cartridge_group.setVisible(is_printer)

    def _cartridges(self) -> list[str]:
        """Выбранные картриджи и новые названия из поля ввода."""
        if str(self.device_type_combo.currentData() or "") != "printer":
            return []
        result: list[str] = []
        seen: set[str] = set()
        for row in range(self.cartridges_list.count()):
            entry = self.cartridges_list.item(row)
            if entry is not None and entry.checkState() == Qt.Checked:
                text = entry.text().strip()
                if text and text.casefold() not in seen:
                    seen.add(text.casefold())
                    result.append(text)
        for name in _split_cartridges(self.new_cartridges_edit.text()):
            if name.casefold() not in seen:
                seen.add(name.casefold())
                result.append(name)
        return result

    def _cartridges_text(self) -> str:
        return ", ".join(self._cartridges())

    def _review_fields(self) -> list[ReviewField]:
        return [
            ReviewField("model", "Модель", widget=self.model_edit),
            ReviewField(
                "device_type", "Тип техники",
                getter=lambda: str(self.device_type_combo.currentText()),
            ),
            ReviewField("diagonal", "Диагональ", widget=self.diagonal_edit),
            ReviewField("cpu", "Процессор", widget=self.cpu_edit),
            ReviewField("disk_gb", "Диск, ГБ", widget=self.disk_edit),
            ReviewField(
                "manufacture_date", "Дата производства",
                widget=self.manufacture_edit,
            ),
            ReviewField(
                "warranty_months", "Гарантия, мес",
                widget=self.warranty_edit,
            ),
            ReviewField("comment", "Комментарий", widget=self.comment_edit),
            ReviewField(
                "cartridges", "Совместимые картриджи",
                getter=self._cartridges_text,
            ),
        ]

    def review(self) -> None:
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self.accept()

    def values(self) -> dict:
        return {
            "model": self.model_edit.text().strip(),
            "device_type": str(self.device_type_combo.currentData() or ""),
            "diagonal": self.diagonal_edit.text().strip(),
            "cpu": self.cpu_edit.text().strip(),
            "disk_gb": self.disk_edit.text().strip(),
            "manufacture_date": self.manufacture_edit.text().strip(),
            "warranty_months": self.warranty_edit.text().strip(),
            "comment": self.comment_edit.text().strip(),
            "cartridges": self._cartridges(),
        }

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        data = self.values()
        if not data["model"]:
            QMessageBox.information(self, "Модели", "Укажите модель.")
            return
        try:
            if self.item is not None:
                updated = self.services.models.update_model(
                    int(self.item["model_id"]),
                    data["model"],
                    data["device_type"],
                    diagonal=data["diagonal"],
                    cpu=data["cpu"],
                    disk_gb=data["disk_gb"],
                    manufacture_date=data["manufacture_date"],
                    warranty_months=data["warranty_months"],
                    cartridges=data["cartridges"],
                    comment=data["comment"],
                    user=self.services.user,
                )
                if not updated:
                    QMessageBox.warning(
                        self, "Модели", "Модель не найдена в справочнике."
                    )
                    return
            else:
                self.services.models.add_model(
                    data["model"],
                    data["device_type"],
                    diagonal=data["diagonal"],
                    cpu=data["cpu"],
                    disk_gb=data["disk_gb"],
                    manufacture_date=data["manufacture_date"],
                    warranty_months=data["warranty_months"],
                    cartridges=data["cartridges"],
                    comment=data["comment"],
                    user=self.services.user,
                )
        except CmdbError as exc:
            QMessageBox.warning(self, "Модели", str(exc))
            return
        QDialog.accept(self)


class ModelsTab(QWidget):
    """Справочник моделей техники."""

    recordsChanged = pyqtSignal()

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.items: list[dict] = []
        self._columns = list(COLUMN_DEFS)
        self.column_settings = load_column_settings(
            self.config, "models", self._columns
        )
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader(
            "Модели",
            "Справочник моделей техники: характеристики и совместимые картриджи",
            self,
        )
        root.addWidget(self.page_header)

        hint = QLabel(
            "Дата гарантии считается как дата производства плюс срок в месяцах. "
            "Пустые поля карточки устройства заполняются из модели, "
            "заполненные вручную значения не затираются."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.search = SearchLineEdit("Поиск по моделям…", parent=self)
        self.search.setMinimumWidth(280)
        self.search.searchTriggered.connect(lambda _text: self.refresh())
        self.search.textChanged.connect(lambda _text: self.refresh())
        root.addWidget(self.search)

        actions_container = QWidget(self)
        actions = FlowLayout(actions_container, margin=0, spacing=6)
        actions.setSpacing(8)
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
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.horizontalHeader().customContextMenuRequested.connect(
            self._show_columns_menu
        )
        self.table.doubleClicked.connect(lambda _index: self.open_edit())
        table_layout.addWidget(self.table, 1)
        self.empty_state = EmptyState("Моделей нет.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)
        root.addWidget(table_card, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

    def refresh(self) -> None:
        """Перечитывает справочник моделей с учётом поиска."""
        query = self.search.text().strip()
        try:
            items = self.services.models.list_models(search=query)
        except Exception as exc:  # noqa: BLE001 - раздел не должен падать
            self.items = []
            self.hint.setText(f"Не удалось прочитать модели: {exc}")
            return
        self.items = items
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            diagonal = item.get("diagonal")
            cells = (
                str(item.get("model") or ""),
                str(item.get("type_label") or ""),
                "" if diagonal in (None, "") else str(diagonal),
                str(item.get("cpu") or ""),
                "" if item.get("disk_gb") in (None, "") else str(item.get("disk_gb")),
                str(item.get("manufacture_date") or ""),
                str(item.get("warranty_months") if item.get("warranty_months") is not None else ""),
                str(item.get("warranty_until") or ""),
                str(item.get("cartridges_text") or ""),
                str(item.get("comment") or ""),
            )
            for column, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if column == 0:
                    cell.setData(Qt.UserRole, item)
                if column in (2, 4, 6):
                    cell.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                self.table.setItem(row, column, cell)
        self.hint.setText(
            f"Найдено моделей: {len(self.items)}."
            if query else f"Моделей в справочнике: {len(self.items)}."
        )
        if hasattr(self, "empty_state"):
            self.empty_state.setVisible(len(self.items) == 0)
        fit_columns(self.table)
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
                self.config, "models", self._columns, settings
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
            self.config, "models", self._columns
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

    def apply_role(self) -> None:
        """Правка справочника доступна только администратору."""
        admin = bool(getattr(self.services, "can_admin", True))
        for button in (
            self.add_button, self.edit_button, self.delete_button
        ):
            button.setEnabled(admin)

    def selected_item(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        cell = self.table.item(rows[0].row(), 0)
        return cell.data(Qt.UserRole) if cell is not None else None

    def _require_item(self) -> dict | None:
        item = self.selected_item()
        if item is None:
            QMessageBox.information(self, "Модели", "Выберите модель в таблице.")
        return item

    def select_model(self, model: str = "", model_id: int | None = None) -> bool:
        """Выделяет модель в таблице и прокручивает к ней список."""
        self.table.clearSelection()
        for row, item in enumerate(self.items):
            if model_id is not None:
                match = int(item.get("model_id") or 0) == int(model_id)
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
                self.table.scrollToItem(
                    cell, QAbstractItemView.PositionAtCenter
                )
            return True
        return False

    def select_and_remember(self, model: str = "",
                            model_id: int | None = None) -> bool:
        if self.select_model(model, model_id):
            return True
        if self.search.text().strip():
            self.search.blockSignals(True)
            self.search.setText("")
            self.search.blockSignals(False)
            self.refresh()
            return self.select_model(model, model_id)
        return False

    def open_create(self) -> None:
        """Добавляет модель в справочник."""
        dialog = ModelDialog(self.services, None, self)
        if dialog.exec_() == QDialog.Accepted:
            model = dialog.model_edit.text().strip()
            self.refresh()
            self.select_and_remember(model=model)
            self.recordsChanged.emit()

    def open_edit(self) -> None:
        """Меняет модель справочника."""
        item = self._require_item()
        if item is None:
            return
        model_id = int(item.get("model_id") or 0)
        dialog = ModelDialog(self.services, item, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.select_and_remember(
                model=dialog.model_edit.text().strip(), model_id=model_id
            )
            self.recordsChanged.emit()

    def open_delete(self) -> None:
        """Мягко удаляет модель из справочника."""
        item = self._require_item()
        if item is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить модель",
            f"Удалить модель «{item['model']}» из справочника?\n\n"
            "Она останется в базе помеченной как удалённая и не будет "
            "показываться в интерфейсе.",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.services.models.delete_model(
                int(item["model_id"]), user=self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Модели", str(exc))
            return
        self.refresh()
        self.recordsChanged.emit()


__all__ = ["ModelsTab", "ModelDialog", "COLUMNS"]
