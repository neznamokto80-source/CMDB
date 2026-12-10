"""
Состояние записи на выбранную дату.

Запрос: valid_from <= момент И (valid_to IS NULL ИЛИ valid_to > момент).
Момент берётся как конец выбранного дня по локальному времени и переводится
в UTC, поэтому «на 1 марта» показывает данные на конец 1 марта.
"""
from __future__ import annotations

from datetime import datetime, time

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import (
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from utils.fields import STATUS_LABELS, Field
from utils.timeutil import to_utc_iso


class StateAtDateDialog(QDialog):
    """Показывает версию записи, действовавшую на конец выбранной даты."""

    def __init__(self, service, entity: str, business_key: str,
                 fields: tuple[Field, ...], parent=None):
        super().__init__(parent)
        self.service = service
        self.entity = entity
        self.key = business_key
        self.fields = fields

        self.setWindowTitle(f"Состояние на дату: {business_key}")
        self.resize(560, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # Выбор даты: QDateEdit с календарём, как в требованиях.
        date_row = QFormLayout()
        self.date_edit = QDateEdit(QDate.currentDate(), self)
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        date_row.addRow("Дата:", self.date_edit)
        layout.addLayout(date_row)

        self.show_button = QPushButton("Показать состояние")
        self.show_button.setObjectName("primary")
        self.show_button.clicked.connect(self._load_state)
        layout.addWidget(self.show_button)

        self.group = QGroupBox("Версия на дату")
        self.form = QFormLayout(self.group)
        self.form.setContentsMargins(16, 12, 16, 12)
        self.readonly_widgets: dict[str, QLineEdit] = {}
        for field in self.fields:
            edit = QLineEdit(self)
            edit.setReadOnly(True)
            self.form.addRow(field.label, edit)
            self.readonly_widgets[field.name] = edit
        # Реквизиты периода тоже показываем: видно, какая это версия.
        self.valid_from = QLineEdit(self)
        self.valid_from.setReadOnly(True)
        self.valid_to = QLineEdit(self)
        self.valid_to.setReadOnly(True)
        self.author = QLineEdit(self)
        self.author.setReadOnly(True)
        self.form.addRow("Действует с", self.valid_from)
        self.form.addRow("Действует по", self.valid_to)
        self.form.addRow("Автор версии", self.author)
        layout.addWidget(self.group, 1)

        self.status_label = QLabel("")
        self.status_label.setObjectName("hint")
        layout.addWidget(self.status_label)

        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.button(QDialogButtonBox.Close).setText("Закрыть")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        self._load_state()

    def moment_iso(self) -> str:
        """Конец выбранного дня в локальном времени → строка UTC для БД."""
        chosen = self.date_edit.date().toPyDate()
        end_of_day = datetime.combine(chosen, time(23, 59, 59, 999999))
        return to_utc_iso(end_of_day)

    def _load_state(self) -> None:
        """Читает версию на выбранную дату и заполняет форму."""
        from utils.timeutil import to_local_text

        data = self.service.get_at(self.key, self.moment_iso())
        if data is None:
            for edit in self.readonly_widgets.values():
                edit.clear()
            self.valid_from.clear()
            self.valid_to.clear()
            self.author.clear()
            self.status_label.setText(
                f"На выбранную дату запись «{self.key}» ещё не существовала."
            )
            return

        for field in self.fields:
            value = data.get(field.name)
            if field.kind == "combo":
                value = STATUS_LABELS.get(str(value or ""), value)
            self.readonly_widgets[field.name].setText(
                "" if value is None else str(value)
            )
        self.valid_from.setText(to_local_text(str(data.get("valid_from", ""))))
        self.valid_to.setText(
            to_local_text(str(data.get("valid_to", "") or "")) or "актуальна"
        )
        self.author.setText(str(data.get("created_by", "")))
        self.status_label.setText(f"Версия найдена: row_id {data.get('row_id')}.")
