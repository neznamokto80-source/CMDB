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
    """Подгоняет колонки по содержимому и растягивает таблицу на всю ширину."""
    if view is None:
        return
    view.resizeColumnsToContents()

    header = view.horizontalHeader()
    model = view.model()
    if header is None or model is None:
        return

    header.setStretchLastSection(True)
    metrics = header.fontMetrics()
    widths: list[int] = []
    for column in range(model.columnCount()):
        text = model.headerData(column, Qt.Horizontal)
        width = header.sectionSize(column)
        if text is not None and str(text) != "":
            needed = metrics.horizontalAdvance(str(text)) + padding
            if width < needed:
                width = needed
                header.resizeSection(column, needed)
        widths.append(width)

    # Пустого белого поля справа быть не должно: остаток ширины
    # распределяется по колонкам пропорционально их содержимому.
    viewport = getattr(view, "viewport", None)
    if viewport is not None and widths and header.count() == len(widths):
        available = int(viewport().width())
        total = sum(widths)
        if available > total and total > 0:
            extra = available - total
            given = 0
            for column, width in enumerate(widths):
                share = int(extra * width / total)
                if column == len(widths) - 1:
                    share = extra - given
                given += share
                header.resizeSection(column, width + share)


__all__ = ["fit_columns", "HEADER_PADDING"]
