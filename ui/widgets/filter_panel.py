"""
Поиск по полям раздела.

Для каждого поля сущности — выпадающий список. В текстовых полях можно и
выбрать значение, и напечатать своё. Условия складываются: выбрали модель,
затем процессор — в таблице остаются только записи, где совпало и то, и
другое. Значения в списках зависят друг от друга: после выбора модели в
остальных полях остаются только её значения. Пустое поле ничего не
ограничивает.

Список пересчитывается после паузы ввода и сразу после очистки поля, так что
удаление значения возвращает записи. Панель свёрнута по умолчанию и
разворачивается флажком; место отдаётся таблице — как у журнала в BO_API.
Сквозной поиск по всем разделам — отдельный пункт меню слева «Поиск».
"""
from __future__ import annotations

from typing import Callable

from PyQt5.QtCore import QTimer, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from utils.fields import Field

#: Сколько пар «подпись — список» в одной строке.
PAIRS_PER_ROW = 3
#: Пауза после ввода перед пересчётом (мс).
TYPING_DELAY = 400
#: Значение «высота не ограничена» для QWidget.setMaximumHeight.
_UNLIMITED_HEIGHT = 16777215


class FilterPanel(QGroupBox):
    """Поиск по полям сущности: одно выпадающее поле на каждое поле."""

    filtersChanged = pyqtSignal()

    def __init__(
        self,
        fields: tuple[Field, ...],
        options_provider: Callable[[Field, dict], list[tuple[str, str]]],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.fields = tuple(fields)
        self.options_provider = options_provider
        self.combos: dict[str, QComboBox] = {}
        self._last: dict[str, str] = {}

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(TYPING_DELAY)
        self._timer.timeout.connect(self._on_typing_stopped)

        self._build_ui()
        self.reload_values()
        # По умолчанию панель свёрнута: таблица получает больше места.
        # Развернуть можно флажком «Свернуть» в заголовке.
        self.collapse_box.setChecked(True)

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 8)
        root.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.title_label = QLabel("ФИЛЬТРЫ")
        self.title_label.setObjectName("filter_title")
        head.addWidget(self.title_label)
        head.addStretch(1)

        self.collapse_box = QCheckBox("Свернуть")
        self.collapse_box.setCursor(Qt.PointingHandCursor)
        self.collapse_box.setToolTip("Скрыть поля поиска и отдать место таблице")
        self.collapse_box.toggled.connect(self._on_collapse)
        head.addWidget(self.collapse_box)
        root.addLayout(head)

        # Всё, что скрывается при сворачивании.
        self.body = QWidget(self)
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(6)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)

        for index, field in enumerate(self.fields):
            row = index // PAIRS_PER_ROW
            pair = index % PAIRS_PER_ROW
            label = QLabel(field.label)
            combo = QComboBox(self)
            combo.setMinimumWidth(150)
            if field.kind in ("combo", "reference"):
                # Значения строгие: выбрать можно только из списка.
                combo.setEditable(False)
                combo.activated.connect(lambda _index: self._emit_changed())
            else:
                combo.setEditable(True)
                combo.setInsertPolicy(QComboBox.NoInsert)
                edit = combo.lineEdit()
                edit.setPlaceholderText("любой")
                edit.setClearButtonEnabled(True)
                # Ввод и очистка кнопкой «×» пересчитывают список после паузы.
                edit.textChanged.connect(lambda _text: self._timer.start())
                edit.editingFinished.connect(self._on_typing_stopped)
            self.combos[field.name] = combo
            grid.addWidget(label, row, pair * 2)
            grid.addWidget(combo, row, pair * 2 + 1)

        body.addLayout(grid)

        bottom = QHBoxLayout()
        self.hint = QLabel(
            "Выберите значение в одном поле — остальные поля покажут подходящие."
        )
        self.hint.setObjectName("hint")
        bottom.addWidget(self.hint, 1)
        self.reset_button = QPushButton("Сбросить")
        self.reset_button.setObjectName("secondary")
        self.reset_button.clicked.connect(self.reset)
        bottom.addWidget(self.reset_button)
        body.addLayout(bottom)

        root.addWidget(self.body)

    # ------------------------------------------------------------------ #
    #  Сворачивание
    # ------------------------------------------------------------------ #
    def is_collapsed(self) -> bool:
        """Скрыты ли поля поиска."""
        return self.collapse_box.isChecked()

    def set_collapsed(self, collapsed: bool) -> None:
        """Сворачивает или разворачивает панель."""
        self.collapse_box.setChecked(bool(collapsed))

    def _on_collapse(self, collapsed: bool) -> None:
        """Прячет поля поиска и оставляет только строку заголовка."""
        self.body.setVisible(not collapsed)
        if collapsed:
            self.setMaximumHeight(self.sizeHint().height())
        else:
            self.setMaximumHeight(_UNLIMITED_HEIGHT)

    def showEvent(self, event) -> None:  # noqa: N802 - имя из Qt
        """Уточняет высоту свёрнутой панели после её показа.

        До показа стили ещё не применены, и размер строки заголовка меньше
        настоящего — иначе флажок «Свернуть» обрезался бы.
        """
        super().showEvent(event)
        if self.is_collapsed():
            self.setMaximumHeight(self.sizeHint().height())

    # ------------------------------------------------------------------ #
    #  Значения и выбор
    # ------------------------------------------------------------------ #
    def reload_values(self) -> None:
        """Перечитывает списки значений, выбранные значения сохраняет.

        Список каждого поля строится по условиям других полей: выбрали
        модель — в процессорах остаются только её процессоры.
        """
        self._timer.stop()
        chosen = self.values()
        for field in self.fields:
            combo = self.combos[field.name]
            text = combo.currentText()
            data = combo.currentData()
            others = {name: value for name, value in chosen.items()
                      if name != field.name}
            options = list(self.options_provider(field, others))
            edit = combo.lineEdit()
            combo.blockSignals(True)
            if edit is not None:
                edit.blockSignals(True)
            combo.clear()
            if combo.isEditable():
                for value, _label in options:
                    combo.addItem(value, value)
                combo.setEditText(text)
            else:
                combo.addItem("— любой —", "")
                for value, label in options:
                    combo.addItem(label, value)
                index = combo.findData(data)
                combo.setCurrentIndex(index if index >= 0 else 0)
            if edit is not None:
                edit.blockSignals(False)
            combo.blockSignals(False)
        self._last = self.values()

    def values(self) -> dict[str, str]:
        """Выбранные значения по полям: {поле: значение}."""
        result: dict[str, str] = {}
        for field in self.fields:
            combo = self.combos[field.name]
            if combo.isEditable():
                text = combo.currentText().strip()
                if text:
                    result[field.name] = text
            else:
                data = str(combo.currentData() or "")
                if data:
                    result[field.name] = data
        return result

    def reset(self) -> None:
        """Снимает все условия поиска."""
        self._timer.stop()
        for field in self.fields:
            combo = self.combos[field.name]
            edit = combo.lineEdit()
            combo.blockSignals(True)
            if edit is not None:
                edit.blockSignals(True)
            if combo.isEditable():
                combo.setEditText("")
            else:
                combo.setCurrentIndex(0)
            if edit is not None:
                edit.blockSignals(False)
            combo.blockSignals(False)
        self._last = {}
        self.filtersChanged.emit()

    def set_values(self, values: dict) -> None:
        """Ставит сохранённые условия и пересчитывает таблицу."""
        self._timer.stop()
        for field in self.fields:
            combo = self.combos[field.name]
            value = str(values.get(field.name) or "")
            edit = combo.lineEdit()
            combo.blockSignals(True)
            if edit is not None:
                edit.blockSignals(True)
            if combo.isEditable():
                combo.setEditText(value)
            else:
                index = combo.findData(value)
                combo.setCurrentIndex(index if index >= 0 else 0)
            if edit is not None:
                edit.blockSignals(False)
            combo.blockSignals(False)
        self._last = self.values()
        self.filtersChanged.emit()

    def focus_first(self) -> None:
        """Переводит фокус в первое поле поиска."""
        for field in self.fields:
            if self.is_collapsed():
                self.set_collapsed(False)
            combo = self.combos[field.name]
            combo.setFocus()
            if combo.isEditable():
                combo.lineEdit().selectAll()
            return

    # ------------------------------------------------------------------ #
    #  Сигналы
    # ------------------------------------------------------------------ #
    def _on_typing_stopped(self) -> None:
        """Enter, уход из поля, очистка или пауза ввода: применяем условия."""
        self._timer.stop()
        if self.values() != self._last:
            self._emit_changed()

    def _emit_changed(self) -> None:
        self._last = self.values()
        count = len(self._last)
        self.hint.setText(
            f"Условий в поиске: {count}. "
            "Выберите значение в одном поле — остальные поля покажут подходящие."
            if count
            else "Выберите значение в одном поле — остальные поля покажут подходящие."
        )
        self.filtersChanged.emit()


__all__ = ["FilterPanel"]
