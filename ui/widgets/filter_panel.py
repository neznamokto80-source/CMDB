"""
Поиск по полям раздела.

Для каждого поля сущности — выпадающий список со значениями из базы: статусы,
ФИО, операционная система, ОЗУ и так далее. Список открывается стрелкой, а
ввод сужает его по части текста, как фильтр в Excel: набрали «Ак» — в списке
остались только подходящие значения.

Выбрать можно и значение из списка, и напечатать своё. Условия складываются:
выбрали модель, затем процессор — в таблице остаются только записи, где
совпало и то, и другое. Значения в списках зависят друг от друга: после
выбора модели в остальных полях остаются только её значения. Пустое поле
ничего не ограничивает.

Список пересчитывается, когда поле покинули или выбрали значение, — во время
ввода его не перестраиваем, иначе подсказки закрывались бы на каждой букве.
Панель свёрнута по умолчанию и разворачивается флажком; место отдаётся
таблице — как у журнала в BO_API. Сквозной поиск по всем разделам — отдельный
пункт меню слева «Поиск».
"""
from __future__ import annotations

from typing import Callable

from PyQt5.QtCore import QTimer, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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


def setup_narrowing(combo: QComboBox) -> None:
    """Включает сужение списка по части текста, как в Excel.

    Completer ищет подстроку в любом месте подписи и показывает все
    подходящие значения, а не только первые буквы.
    """
    completer = combo.completer()
    if completer is None:
        completer = QCompleter(combo.model(), combo)
        combo.setCompleter(completer)
    completer.setCaseSensitivity(Qt.CaseInsensitive)
    # MatchContains — подстрока в любом месте подписи; PopupCompletion —
    # показывать только подходящие значения. Unfiltered показал бы все.
    completer.setFilterMode(Qt.MatchContains)
    completer.setCompletionMode(QCompleter.PopupCompletion)


class FilterPanel(QGroupBox):
    """Поиск по полям сущности: выпадающее поле с вводом на каждое поле."""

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
        self.edits: dict[str, QLineEdit] = {}
        self.operators: dict[str, QComboBox] = {}
        self._last: dict[str, str] = {}

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(TYPING_DELAY)
        self._timer.timeout.connect(self._emit_changed)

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
            grid.addWidget(label, row, pair * 2)
            if field.kind in ("int", "float"):
                # Числовое поле — только ввод числа и условие сравнения:
                # выпадающий список значений для пробега и ОЗУ не нужен.
                holder = QWidget(self)
                line = QHBoxLayout(holder)
                line.setContentsMargins(0, 0, 0, 0)
                line.setSpacing(4)
                operator = QComboBox(holder)
                operator.setMinimumWidth(88)
                operator.setToolTip("Условие сравнения числа")
                for code, text in (
                    ("=", "="),
                    (">", "больше"),
                    ("<", "меньше"),
                    (">=", "≥"),
                    ("<=", "≤"),
                ):
                    operator.addItem(text, code)
                number_edit = QLineEdit(holder)
                number_edit.setMinimumWidth(110)
                number_edit.setPlaceholderText("число")
                number_edit.setClearButtonEnabled(True)
                number_edit.setToolTip(
                    "Введите число и выберите условие: равно, больше, меньше."
                )
                number_edit.textChanged.connect(lambda _text: self._timer.start())
                number_edit.editingFinished.connect(self._on_field_left)
                self.edits[field.name] = number_edit
                self.operators[field.name] = operator
                line.addWidget(operator)
                line.addWidget(number_edit, 1)
                grid.addWidget(holder, row, pair * 2 + 1)
                continue
            combo = QComboBox(self)
            combo.setMinimumWidth(150)
            # Все поля с вводом: можно выбрать значение или набрать своё.
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.NoInsert)
            setup_narrowing(combo)
            edit = combo.lineEdit()
            edit.setPlaceholderText("любой")
            edit.setClearButtonEnabled(True)
            edit.setToolTip(
                "Начните вводить текст — список сузится. Пустое поле "
                "ничего не ограничивает."
            )
            edit.textChanged.connect(lambda _text: self._timer.start())
            edit.editingFinished.connect(self._on_field_left)
            combo.activated.connect(lambda _index: self._on_choice())
            self.combos[field.name] = combo
            grid.addWidget(combo, row, pair * 2 + 1)

        body.addLayout(grid)

        self.bottom = QHBoxLayout()
        self.hint = QLabel(
            "Выберите значение в одном поле — остальные поля покажут подходящие."
        )
        self.hint.setObjectName("hint")
        self.bottom.addWidget(self.hint, 1)
        self.reset_button = QPushButton("Сбросить")
        self.reset_button.setObjectName("secondary")
        self.reset_button.clicked.connect(self.reset)
        self.bottom.addWidget(self.reset_button)
        body.addLayout(self.bottom)

        root.addWidget(self.body)

    def add_action_button(self, button: QWidget) -> None:
        """Добавляет кнопку в нижний ряд панели перед «Сбросить»."""
        index = self.bottom.indexOf(self.reset_button)
        self.bottom.insertWidget(index if index >= 0 else -1, button)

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
            combo = self.combos.get(field.name)
            if combo is None:
                continue
            text = combo.currentText()
            others = {name: value for name, value in chosen.items()
                      if name != field.name}
            options = list(self.options_provider(field, others))
            edit = combo.lineEdit()
            combo.blockSignals(True)
            if edit is not None:
                edit.blockSignals(True)
            combo.clear()
            for value, label in options:
                combo.addItem(label, value)
            combo.setEditText(text)
            if edit is not None:
                edit.blockSignals(False)
            combo.blockSignals(False)
        self._last = self.values()

    def _resolve(self, field: Field, text: str) -> str:
        """Значение поля из введённого текста.

        Подпись статуса показывается человеку, а в базу идёт код: «Активен» →
        active. Если текст — часть подписи и подходит ровно одно значение,
        берётся оно: так работает фильтр по мере ввода.
        """
        if not text:
            return ""
        combo = self.combos[field.name]
        low = text.casefold()
        pairs = [(combo.itemText(index), combo.itemData(index))
                 for index in range(combo.count())]
        for label, data in pairs:
            if str(label).casefold() == low or str(data or "").casefold() == low:
                return str(data or "")
        partial = [data for label, data in pairs
                   if low in str(label).casefold()]
        if len(partial) == 1:
            return str(partial[0] or "")
        return text

    def values(self) -> dict[str, str]:
        """Выбранные значения по полям: {поле: значение}.

        У числовых полей перед значением ставится выбранный оператор:
        «>5000», «<1000». Равенство «=» не пишется: значение хранится как есть.
        """
        result: dict[str, str] = {}
        for field in self.fields:
            number_edit = self.edits.get(field.name)
            if number_edit is not None:
                value = number_edit.text().strip().replace(",", ".")
            else:
                combo = self.combos.get(field.name)
                if combo is None:
                    continue
                value = self._resolve(field, combo.currentText().strip())
            if not value:
                continue
            operator = self.operators.get(field.name)
            if operator is not None:
                code = str(operator.currentData() or "=")
                if code and code != "=":
                    value = f"{code}{value}"
            result[field.name] = value
        return result

    def _reset_number(self, field_name: str) -> None:
        """Очищает числовое поле и его условие."""
        number_edit = self.edits.get(field_name)
        if number_edit is not None:
            number_edit.blockSignals(True)
            number_edit.clear()
            number_edit.blockSignals(False)
        operator = self.operators.get(field_name)
        if operator is not None:
            operator.blockSignals(True)
            operator.setCurrentIndex(0)
            operator.blockSignals(False)

    def reset(self) -> None:
        """Снимает все условия поиска."""
        self._timer.stop()
        for field in self.fields:
            number_edit = self.edits.get(field.name)
            if number_edit is not None:
                self._reset_number(field.name)
                continue
            combo = self.combos.get(field.name)
            if combo is None:
                continue
            edit = combo.lineEdit()
            combo.blockSignals(True)
            if edit is not None:
                edit.blockSignals(True)
            combo.setEditText("")
            if edit is not None:
                edit.blockSignals(False)
            combo.blockSignals(False)
        self._last = {}
        self.filtersChanged.emit()

    def set_values(self, values: dict) -> None:
        """Ставит сохранённые условия и пересчитывает таблицу."""
        self._timer.stop()
        for field in self.fields:
            value = str(values.get(field.name) or "")
            operator = self.operators.get(field.name)
            code = "="
            if operator is not None:
                for candidate in (">=", "<=", ">", "<", "="):
                    if value.startswith(candidate):
                        code = candidate
                        value = value[len(candidate):].strip()
                        break
                operator.blockSignals(True)
                index = operator.findData(code)
                operator.setCurrentIndex(index if index >= 0 else 0)
                operator.blockSignals(False)
            number_edit = self.edits.get(field.name)
            if number_edit is not None:
                number_edit.blockSignals(True)
                number_edit.setText(value)
                number_edit.blockSignals(False)
                continue
            combo = self.combos.get(field.name)
            if combo is None:
                continue
            edit = combo.lineEdit()
            combo.blockSignals(True)
            if edit is not None:
                edit.blockSignals(True)
            label = value
            for index in range(combo.count()):
                if str(combo.itemData(index) or "") == value:
                    label = combo.itemText(index)
                    break
            combo.setEditText(label if value else "")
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
            widget = self.edits.get(field.name) or self.combos.get(field.name)
            if widget is None:
                continue
            widget.setFocus()
            if isinstance(widget, QLineEdit):
                widget.selectAll()
            elif widget.isEditable():
                widget.lineEdit().selectAll()
            return

    # ------------------------------------------------------------------ #
    #  Сигналы
    # ------------------------------------------------------------------ #
    def _on_field_left(self) -> None:
        """Поле покинули: пересчитываем списки и применяем условия."""
        self._timer.stop()
        before = self._last
        self.reload_values()
        if self.values() != before:
            self._emit_changed()

    def _on_choice(self) -> None:
        """Значение выбрали из списка: сужаем остальные списки."""
        self._timer.stop()
        self.reload_values()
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


__all__ = ["FilterPanel", "setup_narrowing"]
