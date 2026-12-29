"""Вкладка справочника атрибута: значения, применимость и число записей.

Одна вкладка открывается на один код атрибута (модели, кабинет, КЕ…).
Значение можно добавить, изменить и удалить. Удаление мягкое: строка
закрывается, остаётся в истории и не показывается в интерфейсе. Новое
значение с тем же текстом получает новый номер.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from db.attrs import (
    ATTRS,
    ATTR_EXTRA_FIELDS,
    ATTR_EXTRA_LABELS,
    DICT_TITLES,
    ENTITY_TYPES,
)
from ui.design.widgets import Card, EmptyState, FlowLayout, PageHeader, make_button
from ui.dialogs.changes_dialog import (
    ReviewField,
    diff_fields,
    review_changes,
    snapshot,
)
from ui.tablefit import fit_columns
from ui.widgets.search_widget import SearchLineEdit
from utils.errors import CmdbError

#: Подписи типов для колонки «Применимо к».
TYPE_LABELS = dict(ENTITY_TYPES)


class DictionaryValueDialog(QDialog):
    """Добавление и изменение значения справочника."""

    def __init__(self, services, code: str, item: dict | None = None,
                 parent=None):
        super().__init__(parent)
        self.services = services
        self.code = code
        self.item = item
        title = DICT_TITLES.get(code, ATTRS.get(code, code))
        self.setWindowTitle(
            f"Изменение значения: {title}" if item else f"Новое значение: {title}"
        )
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        form = QFormLayout()
        self.value_edit = QLineEdit(self)
        self.value_edit.setPlaceholderText("Значение")
        if item is not None:
            self.value_edit.setText(str(item.get("value") or ""))
        form.addRow("Значение *", self.value_edit)
        self.extra_edits: dict[str, QLineEdit] = {}
        for name in ATTR_EXTRA_FIELDS.get(code, ()):
            edit = QLineEdit(self)
            edit.setPlaceholderText("Необязательно")
            if item is not None:
                edit.setText(str(item.get(name) or ""))
            self.extra_edits[name] = edit
            form.addRow(ATTR_EXTRA_LABELS.get(name, name), edit)
        layout.addLayout(form)

        label = QLabel("Применимо к типам:")
        layout.addWidget(label)
        self._boxes: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        selected = (
            list(item.get("applies") or [])
            if item is not None
            else self.services.values_dict.default_applies(code)
        )
        for index, (entity_type, title_text) in enumerate(ENTITY_TYPES):
            box = QCheckBox(title_text, self)
            box.setChecked(entity_type in selected)
            self._boxes[entity_type] = box
            grid.addWidget(box, index // 3, index % 3)
        layout.addLayout(grid)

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

    def _applies_text(self) -> str:
        """Отмеченные типы сущностей одной строкой."""
        return ", ".join(
            title for entity_type, title in ENTITY_TYPES
            if self._boxes[entity_type].isChecked()
        )

    def _review_fields(self) -> list[ReviewField]:
        """Поля значения справочника для окна изменений."""
        fields = [ReviewField("value", "Значение", widget=self.value_edit)]
        for name, edit in self.extra_edits.items():
            fields.append(ReviewField(
                name, ATTR_EXTRA_LABELS.get(name, name), widget=edit
            ))
        fields.append(ReviewField(
            "applies", "Применимо к", getter=self._applies_text
        ))
        return fields

    def review(self) -> None:
        """Показывает изменения и сохраняет после подтверждения."""
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self.accept()

    def values(self) -> tuple[str, list[str]]:
        """Введённый текст и отмеченные типы сущностей."""
        text = self.value_edit.text().strip()
        applies = [
            code for code, box in self._boxes.items() if box.isChecked()
        ]
        return text, applies

    def details(self) -> dict[str, str]:
        """Дополнительные поля значения: комментарий, производитель…"""
        return {
            name: edit.text().strip() for name, edit in self.extra_edits.items()
        }

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        text, applies = self.values()
        if not text:
            QMessageBox.information(self, "Справочник", "Укажите значение.")
            return
        try:
            details = self.details()
            if self.item is not None:
                self.services.values_dict.update_code(
                    self.code, int(self.item["value_id"]), text, applies,
                    details=details,
                )
            else:
                self.services.values_dict.add_code(
                    self.code, text, applies, details=details
                )
        except CmdbError as exc:
            QMessageBox.warning(self, "Справочник", str(exc))
            return
        QDialog.accept(self)


class DictionaryTab(QWidget):
    """Значения одного справочника атрибута."""

    recordsChanged = pyqtSignal()

    def __init__(self, services, code: str, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.code = code
        self.config = config
        self.items: list[dict] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        title = DICT_TITLES.get(self.code, ATTRS.get(self.code, self.code))
        self.page_header = PageHeader(
            f"Справочник: {title}", "Значения подсказываются в формах и фильтрах", self
        )
        root.addWidget(self.page_header)

        hint = QLabel(
            "Удаление только помечает значение удалённым в базе: в интерфейсе "
            "оно пропадает, а новое значение с тем же текстом получит новый номер."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.search = SearchLineEdit("Поиск по значениям справочника…", parent=self)
        self.search.setMinimumWidth(280)
        self.search.searchTriggered.connect(lambda _text: self.refresh())
        root.addWidget(self.search)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.add_button = make_button("Добавить", "primary", parent=self)
        self.add_button.clicked.connect(self.open_create)
        self.edit_button = make_button("Изменить", "secondary", parent=self)
        self.edit_button.clicked.connect(self.open_edit)
        self.delete_button = make_button("Удалить", "danger", parent=self)
        self.delete_button.clicked.connect(self.open_delete)
        for button in (
            self.add_button, self.edit_button, self.delete_button
        ):
            actions.addWidget(button)
        actions.addStretch(1)
        root.addLayout(actions)

        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)
        self.extra_fields = tuple(ATTR_EXTRA_FIELDS.get(self.code, ()))
        headers = ["Значение"] + [
            ATTR_EXTRA_LABELS.get(name, name) for name in self.extra_fields
        ] + ["Применимо к", "Записей"]
        self.table = QTableWidget(0, len(headers), table_card)
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.doubleClicked.connect(lambda _index: self.open_edit())
        table_layout.addWidget(self.table, 1)
        self.empty_state = EmptyState("Значений нет.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)
        root.addWidget(table_card, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

    def refresh(self) -> None:
        """Перечитывает значения справочника с учётом поиска."""
        try:
            items = self.services.values_dict.items_by_code(self.code)
        except Exception as exc:  # noqa: BLE001 - раздел не должен падать
            self.items = []
            self.hint.setText(f"Не удалось прочитать справочник: {exc}")
            return
        query = self.search.text().strip().casefold()
        if query:
            items = [
                item for item in items
                if query in " ".join(
                    str(item.get(key) or "")
                    for key in ("value", "applies_text") + self.extra_fields
                ).casefold()
            ]
        self.items = items
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            cells = [str(item["value"])]
            cells += [str(item.get(name) or "") for name in self.extra_fields]
            cells += [str(item.get("applies_text") or ""), str(item["total"])]
            for column, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if column == 0:
                    cell.setData(Qt.UserRole, item)
                if column == len(cells) - 1:
                    cell.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                self.table.setItem(row, column, cell)
        fit_columns(self.table)
        self.empty_state.setVisible(not self.items)
        self.hint.setText(
            f"Найдено значений: {len(self.items)}."
            if query else f"Значений в справочнике: {len(self.items)}."
        )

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
                self, "Справочник", "Выберите значение в таблице."
            )
        return item

    def select_value(self, value: str) -> bool:
        """Выделяет значение в таблице и прокручивает к нему список."""
        wanted = str(value or "").strip().casefold()
        if not wanted:
            return False
        if self.table.selectionModel() is not None:
            self.table.clearSelection()
        for row, item in enumerate(self.items):
            if str(item.get("value") or "").strip().casefold() != wanted:
                continue
            self.table.selectRow(row)
            cell = self.table.item(row, 0)
            if cell is not None:
                self.table.scrollToItem(cell, QAbstractItemView.PositionAtCenter)
            return True
        return False

    def select_record(self, value: str) -> bool:
        """Выбор после сохранения; при поиске сбрасывает фильтр."""
        if self.select_value(value):
            return True
        if value and self.search.text().strip():
            self.search.blockSignals(True)
            self.search.setText("")
            self.search.blockSignals(False)
            self.refresh()
            return self.select_value(value)
        return False

    def open_create(self) -> None:
        """Добавляет значение в справочник."""
        dialog = DictionaryValueDialog(self.services, self.code, None, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()
            self.select_record(dialog.value_edit.text().strip())

    def open_edit(self) -> None:
        """Меняет текст и применимость значения."""
        item = self._require_item()
        if item is None:
            return
        dialog = DictionaryValueDialog(self.services, self.code, item, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()
            self.select_record(dialog.value_edit.text().strip())

    def open_delete(self) -> None:
        """Мягко удаляет значение: пометка в базе, не физическое удаление."""
        item = self._require_item()
        if item is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить значение",
            f"Удалить значение «{item['value']}» из справочника?\n\n"
            "Запись останется в базе помеченной как удалённая и не будет "
            "показываться в интерфейсе.",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.services.values_dict.delete_code_by_id(
                self.code, int(item["value_id"])
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Справочник", str(exc))
            return
        self.refresh()
        self.recordsChanged.emit()


__all__ = ["DictionaryTab", "DictionaryValueDialog"]
