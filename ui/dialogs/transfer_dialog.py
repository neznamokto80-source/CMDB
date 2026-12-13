"""
Диалог «Увольнение и перевод сотрудника».

Показывает, что числится за сотрудником, и выполняет выбранный сценарий
одной кнопкой: вернуть технику на склад, передать другому сотруднику или
только сменить статус. Итог и ошибки видны сразу, без закрытия окна.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from utils.errors import CmdbError
from utils.validators import EQUIPMENT_LABELS, STATUS_LABELS
from ui.tablefit import fit_columns


class TransferDialog(QDialog):
    """Передача техники и рабочих мест сотрудника."""

    def __init__(self, services, login: str = "", parent=None):
        super().__init__(parent)
        self.services = services
        self.login = str(login or "").strip()
        self.setWindowTitle("Увольнение и перевод сотрудника")
        self.resize(760, 560)
        self._build_ui()
        self._load(self.login)

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Сотрудник:"))
        self.user_combo = QComboBox()
        self.user_combo.setMinimumWidth(320)
        for value, label in self.services.users.choices():
            self.user_combo.addItem(label, value)
        self.user_combo.currentIndexChanged.connect(self._on_user_changed)
        top.addWidget(self.user_combo, 1)
        root.addLayout(top)

        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["Что", "Номер", "Где сейчас"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table, 1)

        root.addWidget(QLabel("Что сделать:"))
        self.storage_radio = QRadioButton(
            "Вернуть технику на склад и освободить рабочие места"
        )
        self.transfer_radio = QRadioButton("Передать технику и РМ другому сотруднику")
        self.status_radio = QRadioButton("Только сменить статус, связи не трогать")
        self.storage_radio.setChecked(True)
        for button in (self.storage_radio, self.transfer_radio, self.status_radio):
            root.addWidget(button)
        self.transfer_radio.toggled.connect(self._update_target_state)

        row = QHBoxLayout()
        row.addWidget(QLabel("Новый сотрудник:"))
        self.target_combo = QComboBox()
        for value, label in self.services.users.choices():
            self.target_combo.addItem(label, value)
        row.addWidget(self.target_combo, 1)
        row.addWidget(QLabel("Статус:"))
        self.status_combo = QComboBox()
        for code, label in (
            ("fired", "Уволен"),
            ("active", "Активен"),
            ("works", "Работает"),
        ):
            self.status_combo.addItem(label, code)
        row.addWidget(self.status_combo)
        root.addLayout(row)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        buttons = QHBoxLayout()
        self.run_button = QPushButton("Выполнить")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self._run)
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(self.run_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        root.addLayout(buttons)
        self._update_target_state()

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def _current_login(self) -> str:
        return str(self.user_combo.currentData() or "")

    def _on_user_changed(self) -> None:
        """Смена сотрудника: перечитываем его технику и РМ."""
        self._load(self._current_login())

    def _load(self, login: str) -> None:
        """Показывает, что числится за сотрудником."""
        self.table.setRowCount(0)
        index = self.user_combo.findData(login)
        if index >= 0:
            self.user_combo.blockSignals(True)
            self.user_combo.setCurrentIndex(index)
            self.user_combo.blockSignals(False)
        if not login:
            self.summary.setText("Сотрудник не выбран.")
            return
        try:
            card = self.services.transfer.card(login)
        except Exception as exc:  # noqa: BLE001 - окно не должно падать
            self.summary.setText(f"Не удалось прочитать данные: {exc}")
            return
        if card is None:
            self.summary.setText("Сотрудник не найден.")
            return
        user = card["user"]
        self.summary.setText(
            f"<b>{user.get('fio') or user.get('login')}</b>"
            f" ({user.get('login')}), статус: "
            f"{STATUS_LABELS.get(str(user.get('status') or ''), '—')}. "
            f"Техники: {len(card['devices'])}, рабочих мест: {len(card['workplaces'])}."
        )
        rows: list[tuple[str, str, str]] = []
        for device in card["devices"]:
            rows.append(
                (
                    EQUIPMENT_LABELS.get(str(device["equipment_type"]), "Техника"),
                    str(device["equipment_no"]),
                    f"выдана ({device.get('relation') or 'owner'})",
                )
            )
        for workplace in card["workplaces"]:
            rows.append(
                ("Рабочее место", str(workplace["code"]), str(workplace.get("location") or ""))
            )
        self.table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        fit_columns(self.table)

    def _update_target_state(self) -> None:
        """Список нового сотрудника нужен только для передачи."""
        self.target_combo.setEnabled(self.transfer_radio.isChecked())
        if self.transfer_radio.isChecked():
            current = self._current_login()
            index = self.target_combo.findData(current)
            if index >= 0 and self.target_combo.count() > 1:
                self.target_combo.setCurrentIndex(0 if index != 0 else 1)
        self.status_combo.setEnabled(not self.transfer_radio.isChecked())
        if self.transfer_radio.isChecked():
            index = self.status_combo.findData("fired")
            if index >= 0:
                self.status_combo.setCurrentIndex(index)

    # ------------------------------------------------------------------ #
    #  Выполнение
    # ------------------------------------------------------------------ #
    def _run(self) -> None:
        """Выполняет выбранный сценарий."""
        login = self._current_login()
        if not login:
            QMessageBox.information(self, "Передача", "Выберите сотрудника.")
            return
        if self.storage_radio.isChecked():
            mode = "storage"
        elif self.transfer_radio.isChecked():
            mode = "transfer"
        else:
            mode = "status"
        target = str(self.target_combo.currentData() or "") if mode == "transfer" else ""
        status = str(self.status_combo.currentData() or "") if mode != "transfer" else "fired"
        if mode == "transfer" and not target:
            QMessageBox.information(self, "Передача", "Выберите нового сотрудника.")
            return
        question = "Выполнить передачу дел?"
        if mode == "transfer":
            question = f"Передать технику и РМ сотруднику {target}?"
        if QMessageBox.question(self, "Передача дел", question) != QMessageBox.Yes:
            return
        try:
            summary = self.services.transfer.run(
                login, mode=mode, target_login=target, status=status
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Передача", str(exc))
            return
        text = (
            f"Техники обработано: {summary['devices']}.\n"
            f"Рабочих мест: {summary['workplaces']}.\n"
            f"Статус: {STATUS_LABELS.get(summary['status'], summary['status']) or 'не менялся'}."
        )
        if summary["errors"]:
            text += "\n\nНе выполнено:\n" + "\n".join(summary["errors"][:10])
            QMessageBox.warning(self, "Передача выполнена не полностью", text)
        else:
            QMessageBox.information(self, "Передача выполнена", text)
        self.hint.setText("Данные обновлены. Список сотрудника перечитан.")
        self._load(login)


__all__ = ["TransferDialog"]
