"""
Подгонка ширины колонок таблиц.

`resizeColumnsToContents()` считает ширину по тексту и не всегда учитывает
отступы заголовка из темы: «Инвентарный №» превращался в «Инвентарный N»,
а «Наименование» — в «аименование». Здесь после обычной подгонки колонка
расширяется до ширины заголовка, если он не влезает.

Функция одна на все таблицы: правило должно быть одинаковым везде.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt

#: Отступы заголовка: поля слева и справа плюс место под стрелку сортировки.
HEADER_PADDING = 40


def fit_columns(view, padding: int = HEADER_PADDING) -> None:
    """Подгоняет колонки таблицы по содержимому и по тексту заголовка."""
    if view is None:
        return
    view.resizeColumnsToContents()

    header = view.horizontalHeader()
    model = view.model()
    if header is None or model is None:
        return

    metrics = header.fontMetrics()
    for column in range(model.columnCount()):
        text = model.headerData(column, Qt.Horizontal)
        if text is None or str(text) == "":
            continue
        needed = metrics.horizontalAdvance(str(text)) + padding
        if header.sectionSize(column) < needed:
            header.resizeSection(column, needed)


__all__ = ["fit_columns", "HEADER_PADDING"]
