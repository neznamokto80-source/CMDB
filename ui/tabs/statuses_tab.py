"""
Вкладка «Статусы»: справочник статусов, редактируется из интерфейса.

Строка справочника: код (хранится в записях), название для интерфейса и
область применения — к какому объекту относится статус: техника, пользователь,
рабочее место или любой объект. Удалить занятый статус нельзя.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from ui import style
from ui.design.widgets import Card, EmptyState, FlowLayout, PageHeader, make_button
from ui.dialogs.changes_dialog import (
    ReviewField,
    diff_fields,
    review_changes,
    snapshot,
)
from ui.widgets.search_widget import SearchLineEdit
from utils.errors import CmdbError
from utils.validators import STATUS_SCOPE_LABELS, STATUS_SCOPES
from ui.tablefit import fit_columns

COLUMNS = (
    "Код", "Название", "Применяется к", "Комментарий", "Служебный", "Записей"
)


class StatusDialog(QDialog):
    """Добавление и изменение статуса справочника."""

    def __init__(self, services: AppServices, item: dict | None = None, parent=None):
        super().__init__(parent)
        self.services = services
        self.item = item
        #: Код созданного статуса: его возвращает форма поля «Статус».
        self.created_code = ""
        self.setWindowTitle(
            f"Изменение статуса: {item['label']}" if item else "Новый статус"
        )
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        form = QFormLayout()
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("Например: in_repair")
        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("Например: В ремонте")
        self.scope_combo = QComboBox()
        for scope in STATUS_SCOPES:
            self.scope_combo.addItem(STATUS_SCOPE_LABELS[scope], scope)
        self.comment_edit = QLineEdit()
        self.comment_edit.setPlaceholderText("Свободный текст")

        form.addRow("Код *", self.code_edit)
        form.addRow("Название *", self.label_edit)
        form.addRow("Применяется к", self.scope_combo)
        form.addRow("Комментарий", self.comment_edit)
        layout.addLayout(form)

        if item:
            # Код записан в исторических версиях, поэтому не меняется.
            self.code_edit.setText(str(item["code"]))
            self.code_edit.setReadOnly(True)
            self.label_edit.setText(str(item["label"]))
            self.comment_edit.setText(str(item.get("comment") or ""))
            index = self.scope_combo.findData(str(item["applies_to"]))
            self.scope_combo.setCurrentIndex(index if index >= 0 else 0)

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

    def _confirm_scope(self, scope: str) -> bool:
        """Предупреждает, что у записей остался бы неподходящий статус.

        Например, «На складе» становится статусом только техники, а он уже
        стоит у пользователей. Возвращает False, если пользователь отказался.
        """
        if not self.item:
            return True
        try:
            conflicts = self.services.statuses.conflicts(
                int(self.item["status_id"]), scope
            )
        except CmdbError:  # noqa: BLE001 - проверка не должна мешать сохранению
            return True
        if not conflicts:
            return True

        scope_label = STATUS_SCOPE_LABELS.get(scope, scope)
        lines: list[str] = []
        for item in conflicts:
            keys = ", ".join(item["keys"])
            rest = int(item["total"]) - len(item["keys"])
            if rest > 0:
                keys += f", и ещё {rest}"
            lines.append(f"{item['entity_label']}: {keys}")

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Статус не подходит части записей")
        box.setText(
            f"Статус «{self.label_edit.text().strip()}» станет доступен "
            f"только для «{scope_label}».")
        box.setInformativeText(
            "Сейчас этот статус стоит у других объектов:\n\n" + "\n".join(lines)
        )
        box.setDetailedText(
            "\n".join(
                f"{item['entity_label']}: всего {item['total']} — "
                + ", ".join(item["keys"])
                for item in conflicts
            )
        )
        change_button = box.addButton("Изменить всё равно", QMessageBox.AcceptRole)
        box.addButton("Отмена", QMessageBox.RejectRole)
        box.exec_()
        return box.clickedButton() is change_button

    def _review_fields(self) -> list[ReviewField]:
        """Поля статуса для окна изменений."""
        return [
            ReviewField("code", "Код", widget=self.code_edit),
            ReviewField("label", "Название", widget=self.label_edit),
            ReviewField("scope", "Применяется к", widget=self.scope_combo),
            ReviewField("comment", "Комментарий", widget=self.comment_edit),
        ]

    def review(self) -> None:
        """Показывает изменения и сохраняет после подтверждения."""
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self.accept()

    def _save(self) -> bool:
        """Пишет статус через сервис. False — диалог остаётся открытым."""
        for widget in (
            self.code_edit, self.label_edit, self.scope_combo, self.comment_edit
        ):
            style.clear_error(widget)
        scope = str(self.scope_combo.currentData() or "all")
        comment = self.comment_edit.text()
        if not self._confirm_scope(scope):
            return False
        try:
            if self.item:
                self.services.statuses.update(
                    int(self.item["status_id"]), self.label_edit.text(), scope,
                    force=True, comment=comment,
                )
            else:
                self.services.statuses.create(
                    self.code_edit.text(), self.label_edit.text(), scope, comment
                )
                self.created_code = self.code_edit.text().strip().lower()
        except CmdbError as exc:
            field = getattr(exc, "field", "")
            widget = {"code": self.code_edit, "label": self.label_edit}.get(field)
            if widget is not None:
                style.mark_error(widget)
                widget.setFocus()
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return False
        return True

    def accept(self) -> None:  # noqa: D401 - имя из Qt
        """Сохраняет статус и закрывает диалог только при успехе."""
        if self._save():
            QDialog.accept(self)


class StatusesTab(QWidget):
    """Справочник статусов: таблица и кнопки правки."""

    #: Сигнал «справочник изменился» — главное окно обновляет разделы.
    recordsChanged = pyqtSignal()

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.items: list[dict] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader(
            "Статусы", "Справочник статусов техники, пользователей и рабочих мест", self
        )
        root.addWidget(self.page_header)

        self.search = SearchLineEdit(
            "Поиск по статусам: код, название, комментарий…", parent=self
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
        for button in (
            self.add_button,
            self.edit_button,
            self.delete_button,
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
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.doubleClicked.connect(lambda _index: self.open_edit())
        table_layout.addWidget(self.table, 1)
        self.empty_state = EmptyState("Статусов нет.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)
        root.addWidget(table_card, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает справочник с учётом поиска."""
        try:
            items = self.services.statuses.list_items()
        except Exception as exc:  # noqa: BLE001 - показываем причину в подсказке
            self.hint.setText(f"Не удалось прочитать справочник статусов: {exc}")
            return

        query = self.search.text().strip().casefold()
        if query:
            items = [
                item for item in items
                if query in " ".join(
                    str(item.get(key) or "")
                    for key in ("code", "label", "scope_label", "comment")
                ).casefold()
            ]
        self.items = items
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            values = (
                str(item["code"]),
                str(item["label"]),
                str(item["scope_label"]),
                str(item.get("comment") or ""),
                "да" if item.get("is_system") else "",
                str(item["usage"]),
            )
            for column, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if column == 5:
                    cell.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                self.table.setItem(row, column, cell)
        fit_columns(self.table)
        self.empty_state.setVisible(not items)
        shown = f"Найдено: {len(items)}." if query else f"Статусов в справочнике: {len(items)}."
        self.hint.setText(
            f"{shown} «Записей» — сколько актуальных записей используют статус. "
            "Занятый статус удалить нельзя."
        )

    def selected_item(self) -> dict | None:
        """Строка справочника, выбранная в таблице."""
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        row = rows[0].row()
        return self.items[row] if 0 <= row < len(self.items) else None

    def _require_item(self) -> dict | None:
        """Выбранный статус или подсказка «выберите строку»."""
        item = self.selected_item()
        if item is None:
            QMessageBox.information(
                self, "Выбор записи", "Выберите статус в таблице."
            )
        return item

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def select_code(self, code: str) -> bool:
        """Выделяет статус в таблице и прокручивает к нему список."""
        wanted = str(code or "").strip().casefold()
        if not wanted:
            return False
        if self.table.selectionModel() is not None:
            self.table.clearSelection()
        for row, item in enumerate(self.items):
            if str(item.get("code") or "").strip().casefold() != wanted:
                continue
            self.table.selectRow(row)
            cell = self.table.item(row, 0)
            if cell is not None:
                self.table.scrollToItem(cell, QAbstractItemView.PositionAtCenter)
            return True
        return False

    def select_record(self, code: str) -> bool:
        """Выбор после сохранения; при поиске сбрасывает фильтр."""
        if self.select_code(code):
            return True
        if code and self.search.text().strip():
            self.search.blockSignals(True)
            self.search.setText("")
            self.search.blockSignals(False)
            self.refresh()
            return self.select_code(code)
        return False

    def open_create(self) -> None:
        """Добавляет статус в справочник."""
        dialog = StatusDialog(self.services, None, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()
            self.select_record(dialog.created_code or dialog.code_edit.text().strip())

    def _check_system(self, item: dict) -> bool:
        """Служебный статус менять и удалять нельзя."""
        if not item.get("is_system"):
            return True
        QMessageBox.information(
            self,
            "Служебный статус",
            f"«{item['label']}» ставится сам при удалении записи. "
            "Его нельзя изменить или удалить.",
        )
        return False

    def open_edit(self) -> None:
        """Меняет название и область применения статуса."""
        item = self._require_item()
        if item is None or not self._check_system(item):
            return
        dialog = StatusDialog(self.services, item, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()
            self.recordsChanged.emit()
            self.select_record(str(item.get("code") or ""))

    def open_delete(self) -> None:
        """Удаляет статус, если он не используется."""
        item = self._require_item()
        if item is None or not self._check_system(item):
            return
        answer = QMessageBox.question(
            self,
            "Удаление статуса",
            f"Удалить статус «{item['label']}» из справочника?",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.services.statuses.delete(int(item["status_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось удалить", str(exc))
            return
        self.refresh()
        self.recordsChanged.emit()
