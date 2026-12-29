"""
Раздел «Инвентаризация».

Проверка идёт по сессии: выбрали область (вся база, кабинет или РМ),
ввели или отсканировали номер — устройство отмечено как найденное.
Отсутствующее и лишнее отмечаются вручную. В конце печатается протокол
расхождений.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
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

from services.inventory_service import RESULTS
from utils.documents import inventory_protocol, write_document
from utils.errors import CmdbError
from utils.timeutil import to_local_text
from ui.design.widgets import Card, EmptyState, FlowLayout, PageHeader, make_button
from ui.tablefit import fit_columns


class InventoryTab(QWidget):
    """Сессия инвентаризации и отметки проверки."""

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.session_id: int | None = None
        self.items: list[dict] = []
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader(
            "Инвентаризация", "Проверка техники: найдено, не найдено, лишнее", self
        )
        root.addWidget(self.page_header)

        hint = QLabel(
            "Инвентаризация отмечает, что нашли, чего нет и что лишнее. "
            "Реквизиты записей не меняются: расхождения видно в протоколе."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("Проверка:"))
        self.session_combo = QComboBox()
        self.session_combo.setMinimumWidth(320)
        self.session_combo.currentIndexChanged.connect(self._on_session_changed)
        top.addWidget(self.session_combo, 1)
        self.start_button = make_button("Новая проверка", "primary", parent=self)
        self.start_button.clicked.connect(self._start)
        self.close_button = make_button("Закрыть проверку", "secondary", parent=self)
        self.close_button.clicked.connect(self._close)
        top.addWidget(self.start_button)
        top.addWidget(self.close_button)
        root.addLayout(top)

        scan_row = QHBoxLayout()
        scan_row.setSpacing(8)
        scan_row.addWidget(QLabel("Сканировать номер:"))
        self.scan_edit = QLineEdit()
        self.scan_edit.setPlaceholderText(
            "Отсканируйте QR или наберите инвентарный номер и нажмите Enter"
        )
        self.scan_edit.returnPressed.connect(self._scan)
        scan_row.addWidget(self.scan_edit, 1)
        self.mark_button = make_button("Найдено", "primary", parent=self)
        self.mark_button.clicked.connect(lambda: self._mark_selected("ok"))
        scan_row.addWidget(self.mark_button)
        root.addLayout(scan_row)

        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)
        self.table = QTableWidget(0, 7, table_card)
        self.table.setHorizontalHeaderLabels(
            ["Отметка", "Тип", "Инвентарный №", "Модель", "Кабинет", "РМ", "Расположение"]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table_layout.addWidget(self.table, 1)
        self.empty_state = EmptyState("Проверок нет. Нажмите «Новая проверка».", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)
        root.addWidget(table_card, 1)

        buttons_container = QWidget(self)
        buttons = FlowLayout(buttons_container, margin=0, spacing=8)
        missing = make_button("Не найдено", "danger", parent=self)
        missing.clicked.connect(lambda: self._mark_selected("missing"))
        extra = make_button("Лишнее", "secondary", parent=self)
        extra.clicked.connect(lambda: self._mark_selected("extra"))
        clear = make_button("Снять отметку", "secondary", parent=self)
        clear.clicked.connect(self._unmark_selected)
        self.mark_buttons = (missing, extra, clear)
        protocol = make_button("Протокол", "primary", parent=self)
        protocol.clicked.connect(self._print_protocol)
        buttons.addWidget(missing)
        buttons.addWidget(extra)
        buttons.addWidget(clear)
        buttons.addWidget(protocol)
        root.addWidget(buttons_container)

        self.progress = QLabel("")
        self.progress.setObjectName("hint")
        root.addWidget(self.progress)

    def apply_role(self) -> None:
        """Роль «Просмотр» не может начинать и отмечать проверку."""
        editable = bool(getattr(self.services, "can_edit", True))
        for button in (self.start_button, self.close_button, self.mark_button):
            button.setEnabled(editable)
        for button in getattr(self, "mark_buttons", ()):
            button.setEnabled(editable)
        self.scan_edit.setEnabled(editable)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает список проверок и отчётов."""
        current = self.session_id
        try:
            sessions = self.services.inventory.sessions()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Инвентаризация", f"Не удалось прочитать: {exc}")
            sessions = []
        self.session_combo.blockSignals(True)
        self.session_combo.clear()
        for session in sessions:
            title = f"#{session['session_id']} · {session['title']}"
            if session.get("closed_at"):
                title += " (закрыта)"
            self.session_combo.addItem(title, int(session["session_id"]))
        if current is not None:
            index = self.session_combo.findData(int(current))
            if index >= 0:
                self.session_combo.setCurrentIndex(index)
        elif self.session_combo.count():
            self.session_combo.setCurrentIndex(0)
        self.session_combo.blockSignals(False)
        self.session_id = (
            int(self.session_combo.currentData())
            if self.session_combo.currentData() is not None
            else None
        )
        self._load_items()

    def _on_session_changed(self) -> None:
        """Выбор другой проверки."""
        data = self.session_combo.currentData()
        self.session_id = int(data) if data is not None else None
        self._load_items()

    def _load_items(self) -> None:
        """Список техники выбранной проверки."""
        self.items = []
        if self.session_id is None:
            self.table.setRowCount(0)
            self.empty_state.setVisible(True)
            self.progress.setText("Проверок нет. Нажмите «Новая проверка».")
            return
        try:
            self.items = self.services.inventory.expected(self.session_id)
            totals = self.services.inventory.totals(self.session_id)
        except CmdbError as exc:
            QMessageBox.warning(self, "Инвентаризация", str(exc))
            self.items = []
            totals = {"ok": 0, "missing": 0, "extra": 0, "total": 0}
        self.table.setRowCount(len(self.items))
        self.empty_state.setVisible(not self.items)
        for row, item in enumerate(self.items):
            values = (
                str(item.get("result_label") or "—"),
                str(item.get("type_label") or ""),
                str(item.get("inventory_no") or ""),
                str(item.get("model") or ""),
                str(item.get("cabinet") or ""),
                str(item.get("workplace_code") or ""),
                str(item.get("location") or ""),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.UserRole, row)
                self.table.setItem(row, column, cell)
        fit_columns(self.table)
        checked = totals.get("total", 0)
        self.progress.setText(
            f"Всего в списке: {len(self.items)}. Отмечено: {checked} "
            f"(найдено {totals.get('ok', 0)}, не найдено {totals.get('missing', 0)}, "
            f"лишнее {totals.get('extra', 0)})."
        )

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def _start(self) -> None:
        """Открывает новую проверку."""
        from PyQt5.QtWidgets import QInputDialog

        title, ok = QInputDialog.getText(
            self, "Новая проверка", "Название проверки:", text="Инвентаризация"
        )
        if not ok or not str(title).strip():
            return
        scope, ok = QInputDialog.getText(
            self,
            "Область проверки",
            "Кабинет (cabinet:101) или код РМ. Пусто — вся база:",
        )
        if not ok:
            return
        session_id = self.services.inventory.start(str(title), str(scope))
        self.session_id = session_id
        self.refresh()

    def _close(self) -> None:
        """Закрывает текущую проверку."""
        if self.session_id is None:
            QMessageBox.information(self, "Инвентаризация", "Проверка не выбрана.")
            return
        if QMessageBox.question(
            self, "Инвентаризация", "Закрыть проверку? Отметки сохранятся."
        ) != QMessageBox.Yes:
            return
        self.services.inventory.close(self.session_id)
        self.refresh()

    def _scan(self) -> None:
        """Отмечает устройство по введённому или отсканированному номеру."""
        if self.session_id is None:
            QMessageBox.information(self, "Инвентаризация", "Сначала начните проверку.")
            return
        code = self.scan_edit.text().strip()
        if not code:
            return
        found = self.services.inventory.mark_by_code(self.session_id, code)
        if found is None:
            QMessageBox.warning(
                self,
                "Инвентаризация",
                f"Номер «{code}» не найден среди актуальной техники. "
                "Можно отметить его как лишнее вручную.",
            )
            return
        self.scan_edit.clear()
        self._load_items()
        self.progress.setText(
            f"Отмечено: {found['type_label']} {found['equipment_no']} "
            f"{found.get('model') or ''}".strip()
        )

    def _selected_items(self) -> list[dict]:
        """Выбранные строки списка."""
        result = []
        for index in self.table.selectionModel().selectedRows():
            cell = self.table.item(index.row(), 0)
            if cell is None:
                continue
            try:
                result.append(self.items[int(cell.data(Qt.UserRole))])
            except (TypeError, ValueError, IndexError):
                continue
        return result

    def _mark_selected(self, result: str) -> None:
        """Ставит отметку выбранным строкам."""
        if self.session_id is None:
            QMessageBox.information(self, "Инвентаризация", "Сначала начните проверку.")
            return
        items = self._selected_items()
        if not items:
            QMessageBox.information(self, "Инвентаризация", "Выберите строку.")
            return
        errors = []
        for item in items:
            try:
                self.services.inventory.mark(
                    self.session_id,
                    str(item["equipment_type"]),
                    str(item["inventory_no"]),
                    result,
                )
            except CmdbError as exc:
                errors.append(str(exc))
        self._load_items()
        if errors:
            QMessageBox.warning(self, "Инвентаризация", "\n".join(errors[:10]))

    def _unmark_selected(self) -> None:
        """Снимает отметку с выбранных строк."""
        if self.session_id is None:
            return
        for item in self._selected_items():
            self.services.inventory.unmark(
                self.session_id,
                str(item["equipment_type"]),
                str(item["inventory_no"]),
            )
        self._load_items()

    def _print_protocol(self) -> None:
        """Печатает протокол проверки."""
        if self.session_id is None:
            QMessageBox.information(self, "Инвентаризация", "Проверка не выбрана.")
            return
        session = self.services.inventory.sessions()
        title = f"Проверка #{self.session_id}"
        started = ""
        for item in session:
            if int(item["session_id"]) == self.session_id:
                title = str(item["title"])
                started = to_local_text(str(item["started_at"]))
                break
        rows = self.services.inventory.checked_rows(self.session_id)
        totals = self.services.inventory.totals(self.session_id)
        folder = (
            self.config.export_dir if self.config is not None else None
        )
        if folder is None:
            QMessageBox.warning(self, "Протокол", "Каталог выгрузки не задан.")
            return
        path = folder / f"inventory_{self.session_id}.html"
        try:
            write_document(
                path, inventory_protocol(title, started, rows, totals)
            )
        except OSError as exc:
            QMessageBox.warning(self, "Протокол", f"Не удалось записать файл:\n{exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


__all__ = ["InventoryTab", "RESULTS"]
