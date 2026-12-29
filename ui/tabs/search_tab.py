"""
Вкладка «Поиск».

Поиск идёт в фоновом потоке (QThreadPool): на 500+ РМ и 1500+ единиц
техники запрос не должен подвешивать интерфейс. Двойной клик по строке
открывает карточку найденного объекта.
"""
from __future__ import annotations

from PyQt5.QtCore import QSortFilterProxyModel, Qt, QThreadPool, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from services.search_service import SEARCH_KINDS
from ui.design.widgets import Card, EmptyState, FlowLayout, PageHeader, make_button
from ui.models.search_model import SearchModel
from ui.widgets.search_widget import SearchLineEdit
from utils.tasks import FunctionTask
from ui.tablefit import fit_columns


class SearchTab(QWidget):
    """Сквозной поиск по РМ, технике и связям."""

    #: Запрос открыть карточку: (сущность, ключ).
    openRequested = pyqtSignal(str, str)

    def __init__(self, services: AppServices, parent=None,
                 embedded: bool = False):
        super().__init__(parent)
        self.services = services
        self.model = SearchModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.pool = QThreadPool.globalInstance()
        self._task: FunctionTask | None = None
        # В главном окне поиск один — поле верхней панели с подсказками.
        # Тогда собственное поле вкладки скрыто и получает запрос из него.
        self.embedded = bool(embedded)
        self._global_search = None
        self._build_ui()
        if self.embedded:
            self.search.hide()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader(
            "Поиск", "Сквозной поиск по рабочим местам, технике и пользователям", self
        )
        root.addWidget(self.page_header)

        # Одно поле поиска на вкладке: текст, инвентарный номер, ФИО или
        # код с наклейки QR/штрихкода. Сканер работает как клавиатура:
        # ввёл код и Enter — поиск покажет совпадение.
        row_container = QWidget(self)
        row = FlowLayout(row_container, margin=0, spacing=8)
        self.kind_combo = QComboBox(self)
        for value, label in SEARCH_KINDS:
            self.kind_combo.addItem(label, value)
        self.kind_combo.currentIndexChanged.connect(lambda _index: self.run_search())
        row.addWidget(self.kind_combo)

        self.search = SearchLineEdit(
            "Код РМ, инвентарный номер, ФИО, модель, IP… или код с QR/штрихкода",
            400,
        )
        self.search.setMinimumWidth(320)
        self.search.setToolTip(
            "Введите код или отсканируйте наклейку QR/штрихкода и нажмите "
            "Enter: поиск идёт по всей базе"
        )
        self.search.searchTriggered.connect(lambda _text: self.run_search())
        self.search.returnPressed.connect(self.run_search)
        row.addWidget(self.search, 1)

        self.search_button = make_button("Найти", "primary", parent=self)
        self.search_button.clicked.connect(self.run_search)
        row.addWidget(self.search_button)
        root.addWidget(row_container)

        # Совместимость: раньше это были два поля (сканер и поиск).
        self.scan_edit = self.search
        self.scan_button = self.search_button

        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)
        self.view = QTableView(table_card)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseInsensitive)
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.view.doubleClicked.connect(self._open_selected)
        table_layout.addWidget(self.view, 1)
        self.empty_state = EmptyState("Ничего не найдено.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)
        root.addWidget(table_card, 1)

        self.hint = QLabel(
            "Показаны все записи выбранного раздела. Введите запрос, чтобы "
            "сузить список: регистр не важен."
        )
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)
        # Сразу показываем все записи выбранного раздела (по умолчанию «Все»).
        from PyQt5.QtCore import QTimer
        QTimer.singleShot(0, self.run_search)

    # ------------------------------------------------------------------ #
    #  Поиск
    # ------------------------------------------------------------------ #
    def run_search(self) -> None:
        """Запускает поиск в фоновом потоке (пустой запрос — все записи)."""
        text = self.search.text().strip()
        if self._task is not None:
            return  # предыдущий запрос ещё выполняется

        self.search_button.setEnabled(False)
        self.hint.setText("Идёт поиск…")
        kind = str(self.kind_combo.currentData() or "all")

        task = FunctionTask(
            self.services.search.search, text, kind, self.services.table_limit
        )
        task.signals.finished.connect(self._on_finished)
        task.signals.failed.connect(self._on_failed)
        self._task = task
        self.pool.start(task)

    def _on_finished(self, rows) -> None:
        """Показывает результаты поиска."""
        self._task = None
        self.search_button.setEnabled(True)
        self.model.set_rows(list(rows or []))
        self.empty_state.setVisible(self.model.rowCount() == 0)
        fit_columns(self.view)
        text = self.search.text().strip()
        self.hint.setText(
            f"Найдено записей: {self.model.rowCount()}"
            if text
            else f"Показаны все записи раздела: {self.model.rowCount()}"
        )

    def _on_failed(self, message: str) -> None:
        """Ошибка поиска: показываем и разблокируем кнопку."""
        self._task = None
        self.search_button.setEnabled(True)
        self.hint.setText("Поиск не выполнен.")
        self.empty_state.setVisible(True)
        QMessageBox.warning(self, "Ошибка поиска", message)

    # ------------------------------------------------------------------ #
    #  Переход к карточке
    # ------------------------------------------------------------------ #
    def _open_selected(self, index) -> None:
        """Двойной клик: открыть карточку найденного объекта."""
        source_index = self.proxy.mapToSource(index)
        target = self.model.row_entity(source_index.row())
        if target is None:
            return
        entity, key = target
        if entity == "links":
            self.openRequested.emit("links", key)
            return
        self.openRequested.emit(entity, key)

    def set_global_search(self, widget) -> None:
        """Связывает вкладку с единственным полем поиска главного окна."""
        self._global_search = widget
        if self.embedded and widget is not None:
            self.search.hide()
            self.search.blockSignals(True)
            self.search.setText(widget.edit.text())
            self.search.blockSignals(False)

    def set_query(self, text: str, schedule: bool = False) -> None:
        """Ставит запрос в поле вкладки без лишнего сигнала."""
        self.search.blockSignals(True)
        self.search.setText(str(text or ""))
        self.search.blockSignals(False)
        self.search._timer.stop()
        if schedule:
            self.search._timer.start()

    def scan_code(self) -> None:
        """Открывает карточку по коду с наклейки (сканер или ручной ввод)."""
        code = self.search.text().strip()
        if not code:
            self.search.setFocus()
            return
        try:
            rows = self.services.search.search(code, "all", 10)
        except Exception as exc:  # noqa: BLE001 - сканирование не должно падать
            QMessageBox.warning(self, "Сканирование", f"Не удалось найти код: {exc}")
            return
        exact = [
            row for row in rows if str(row.get("key") or "").lower() == code.lower()
        ]
        target = (exact or rows or [None])[0]
        if target is None:
            QMessageBox.information(
                self,
                "Сканирование",
                f"Код «{code}» не найден в актуальных записях.",
            )
            self.search.selectAll()
            return
        entity = str(target.get("entity") or "")
        key = str(target.get("key") or "")
        if entity in ("placements", "assignments"):
            self.openRequested.emit("links", key)
        elif entity:
            self.openRequested.emit(entity, key)
        self.search.clear()

    def focus_scan(self) -> None:
        """Фокус в поле поиска (Ctrl+L)."""
        self.focus_search()

    def focus_search(self) -> None:
        """Переводит фокус в единственное поле поиска (Ctrl+F)."""
        if self._global_search is not None:
            self._global_search.focus_search()
            return
        self.search.setFocus()
        self.search.selectAll()
