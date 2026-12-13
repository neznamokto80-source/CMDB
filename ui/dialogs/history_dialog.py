"""
История версий записи (SCD Type 2).

Таблица показывает все версии с интервалами и автором. Кнопка «Сравнить с
предыдущей» открывает diff двух выбранных версий: видно, что именно
изменилось и когда.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
)

from ui.dialogs.diff_dialog import DiffDialog
from ui.dialogs.state_at_date_dialog import StateAtDateDialog
from ui.models.history_model import HistoryModel
from utils.fields import ENTITY_LABELS, FIELDS
from ui.tablefit import fit_columns


class HistoryDialog(QDialog):
    """Все версии одной записи и переход к сравнению."""

    def __init__(self, service, entity: str, business_key: str, parent=None):
        super().__init__(parent)
        self.service = service
        self.entity = entity
        self.key = business_key
        self.fields = FIELDS[entity]

        label = ENTITY_LABELS.get(entity, "Запись")
        self.setWindowTitle(f"История: {label} {business_key}")
        self.resize(980, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self.model = HistoryModel(self.fields)
        self.model.set_rows(service.get_history(business_key))

        self.view = QTableView(self)
        self.view.setModel(self.model)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        fit_columns(self.view)
        layout.addWidget(self.view, 1)

        hint = QLabel(
            "Интервалы указаны в локальном времени. «Действует по» пусто — "
            "версия актуальна. Архивные версии показаны серым."
        )
        hint.setObjectName("hint")
        layout.addWidget(hint)

        buttons_row = QHBoxLayout()
        self.compare_button = QPushButton("Сравнить с предыдущей")
        self.compare_button.setObjectName("secondary")
        self.compare_button.clicked.connect(self._compare)
        self.at_date_button = QPushButton("Состояние на дату…")
        self.at_date_button.setObjectName("secondary")
        self.at_date_button.clicked.connect(self._show_at_date)
        self.restore_button = QPushButton("Вернуть эту версию")
        self.restore_button.setObjectName("primary")
        self.restore_button.clicked.connect(self._restore)
        buttons_row.addWidget(self.compare_button)
        buttons_row.addWidget(self.at_date_button)
        buttons_row.addWidget(self.restore_button)
        buttons_row.addStretch(1)

        close_box = QDialogButtonBox(QDialogButtonBox.Close, self)
        close_box.button(QDialogButtonBox.Close).setText("Закрыть")
        close_box.rejected.connect(self.reject)
        close_box.accepted.connect(self.accept)
        buttons_row.addWidget(close_box)
        layout.addLayout(buttons_row)

        if self.model.rowCount() == 0:
            self.compare_button.setEnabled(False)
            self.at_date_button.setEnabled(False)
            self.restore_button.setEnabled(False)

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def _current_row(self) -> int:
        indexes = self.view.selectionModel().selectedRows()
        return indexes[0].row() if indexes else -1

    def _compare(self) -> None:
        """Сравнивает выбранную версию с предыдущей (более старой)."""
        row = self._current_row()
        if row < 0:
            QMessageBox.information(self, "Выбор версии", "Выберите строку истории.")
            return
        older = row + 1
        if older >= self.model.rowCount():
            QMessageBox.information(
                self,
                "Нет предыдущей версии",
                "Это самая старая версия записи — сравнивать не с чем.",
            )
            return
        before = self.model.row_dict(older) or {}
        after = self.model.row_dict(row) or {}
        dialog = DiffDialog(
            before,
            after,
            self.fields,
            title=f"Версии {self.key}: было / стало",
            parent=self,
        )
        dialog.exec_()

    def _restore(self) -> None:
        """Возвращает значения выбранной версии новой актуальной версией.

        Версия не переписывается: создаётся новая с теми же значениями.
        Поэтому история остаётся полной.
        """
        row = self._current_row()
        if row < 0:
            QMessageBox.information(self, "Выбор версии", "Выберите строку истории.")
            return
        version = self.model.row_dict(row) or {}
        if not version.get("valid_to"):
            QMessageBox.information(
                self, "Возврат версии", "Эта версия уже актуальна."
            )
            return
        moment = str(version.get("valid_from") or "")
        if QMessageBox.question(
            self,
            "Вернуть версию",
            f"Вернуть значения версии от {moment[:10]}?\n\n"
            "Будет создана новая версия с этими значениями. История сохранится.",
        ) != QMessageBox.Yes:
            return

        key_field = self.service.repo.key_field
        changes = {
            field.name: version.get(field.name)
            for field in self.fields
            if field.name != key_field and field.name in version
        }
        try:
            self.service.update(self.key, changes)
        except Exception as exc:  # noqa: BLE001 - показываем причину
            QMessageBox.warning(self, "Не удалось вернуть", str(exc))
            return
        self.model.set_rows(self.service.get_history(self.key))
        fit_columns(self.view)
        QMessageBox.information(self, "Возврат версии", "Значения вернулись.")

    def _show_at_date(self) -> None:
        """Открывает форму «состояние на дату»."""
        dialog = StateAtDateDialog(
            self.service, self.entity, self.key, self.fields, parent=self
        )
        dialog.exec_()
