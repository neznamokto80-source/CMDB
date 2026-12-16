"""
Базовые модели таблиц.

Модель не хранит собственную копию данных: refresh() перечитывает их из БД
через сервис. Это исключает ситуацию «в таблице старое, в базе новое».
Сортировка выполняется прокси-моделью, поэтому source-модель остаётся
простой.
"""
from __future__ import annotations

from dataclasses import dataclass

from PyQt5.QtCore import QAbstractTableModel, QModelIndex, Qt
from PyQt5.QtGui import QColor

from ui import style
from ui.design.theme import theme_manager
from utils.timeutil import to_local_text
from utils.validators import EQUIPMENT_LABELS, RELATION_LABELS, STATUS_LABELS


@dataclass(frozen=True)
class Column:
    """Колонка таблицы.

    kind: text | datetime | status | equipment | relation | state | bool
    """

    attr: str
    header: str
    width: int = 140
    kind: str = "text"


class DictTableModel(QAbstractTableModel):
    """Модель списка словарей с описанием колонок в COLUMNS."""

    #: Описание колонок, задаётся в наследнике.
    COLUMNS: tuple[Column, ...] = ()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []
        theme_manager().themeChanged.connect(self._on_theme_changed)

    def _on_theme_changed(self, *_args) -> None:
        """Перерисовывает цвета ячеек (архивные строки) после смены темы."""
        rows = self.rowCount()
        columns = self.columnCount()
        if rows > 0 and columns > 0:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(rows - 1, columns - 1),
                [Qt.ForegroundRole, Qt.BackgroundRole],
            )

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def load_rows(self, *args, **kwargs) -> list[dict]:
        """Источник данных — реализуется наследником."""
        raise NotImplementedError

    def refresh(self, *args, **kwargs) -> None:
        """Перечитывает строки из БД."""
        self.beginResetModel()
        try:
            self._rows = list(self.load_rows(*args, **kwargs))
        finally:
            self.endResetModel()

    def set_rows(self, rows: list[dict]) -> None:
        """Подставляет готовые строки (используется поиском и журналом)."""
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    @property
    def rows(self) -> list[dict]:
        """Копия текущих строк."""
        return list(self._rows)

    def row_dict(self, row: int) -> dict | None:
        """Словарь строки по номеру."""
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    # ------------------------------------------------------------------ #
    #  QAbstractTableModel
    # ------------------------------------------------------------------ #
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal and 0 <= section < len(self.COLUMNS):
            return self.COLUMNS[section].header
        return section + 1

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        column = self.COLUMNS[index.column()]
        value = row.get(column.attr)

        if role == Qt.DisplayRole:
            return self._display(column.kind, value)

        if role == Qt.UserRole:
            # Исходное значение: нужно делегату статусов для выбора цвета.
            return value

        if role == Qt.TextAlignmentRole:
            if column.kind in ("int", "float"):
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)

        if role == Qt.ForegroundRole:
            # Архивные версии — серым, чтобы текущие данные читались первыми.
            if row.get("valid_to"):
                return style.archive_color()
            return None

        if role == Qt.ToolTipRole:
            text = self._display(column.kind, value)
            return text if text else None

        return None

    def _display(self, kind: str, value):
        """Человекочитаемое значение ячейки."""
        if kind == "datetime":
            return to_local_text(str(value)) if value else ""
        if kind == "status":
            return STATUS_LABELS.get(str(value or ""), str(value or ""))
        if kind == "equipment":
            return EQUIPMENT_LABELS.get(str(value or ""), str(value or ""))
        if kind == "relation":
            return RELATION_LABELS.get(str(value or ""), str(value or ""))
        if kind == "state":
            return "актуально" if not value else "архив"
        if kind == "bool":
            return "Да" if value else "Нет"
        return "" if value is None else str(value)

    def reset(self) -> None:  # pragma: no cover - совместимость с Qt-именами
        """Сброс модели (синоним refresh для старых вызовов)."""
        self.refresh()


class EmptyModel(DictTableModel):
    """Пустая модель: используется до первого поиска."""

    COLUMNS = (Column("message", "Сообщение", 400),)

    def load_rows(self) -> list[dict]:
        return []


def status_color(value: str) -> QColor:
    """Цвет статуса записи (используется в истории и карточке)."""
    if value == "written_off":
        return style.error_color()
    if value == "repair":
        return style.warning_color()
    return style.ok_color()
