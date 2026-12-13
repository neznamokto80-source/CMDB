"""
Экспорт таблиц в CSV и Excel.

CSV пишется стандартной библиотекой: utf-8-sig и «;» открываются в русском
Excel без мастера импорта. Excel — через openpyxl; если библиотеки нет,
поднимается ExportUnavailable, и UI предлагает сохранить CSV.
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path


class ExportUnavailable(RuntimeError):
    """Нужная для формата библиотека не установлена."""


def default_name(prefix: str, suffix: str) -> str:
    """Имя файла с меткой времени: workplaces_20261210_101500.csv."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{stamp}.{suffix}"


def _cell(value) -> str:
    """Значение → строка для CSV (None превращается в пустую строку)."""
    if value is None:
        return ""
    return str(value)


def export_csv(
    path: Path,
    columns: list[tuple[str, str]],
    rows: list[dict],
    delimiter: str = ";",
    encoding: str = "utf-8-sig",
) -> int:
    """Пишет CSV и возвращает число строк данных.

    columns — список пар (имя поля, заголовок).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding=encoding, newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter, quoting=csv.QUOTE_MINIMAL)
        writer.writerow([header for _name, header in columns])
        for row in rows:
            writer.writerow([_cell(row.get(name)) for name, _header in columns])
    return len(rows)


def export_workbook(path: Path, sheets: list[tuple[str, list[tuple[str, str]], list[dict]]]) -> int:
    """Пишет одну книгу Excel: листы по разделам. Возвращает число строк.

    sheets — список (название листа, колонки, строки). Одинаковое
    оформление с export_excel: жирный заголовок, закреплённая строка.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:  # pragma: no cover - зависит от окружения
        raise ExportUnavailable(
            "Для Excel нужна библиотека openpyxl: python -m pip install openpyxl"
        ) from exc

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    workbook.remove(workbook.active)
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1E66F5")
    total = 0

    for title, columns, rows in sheets:
        sheet = workbook.create_sheet((title or "Данные")[:31])
        sheet.append([header for _name, header in columns])
        for cell in sheet[1]:
            cell.font = header_font
            cell.fill = header_fill
        for row in rows:
            sheet.append([row.get(name) for name, _header in columns])
        for index, (name, header) in enumerate(columns, start=1):
            longest = len(str(header))
            for row in rows:
                longest = max(longest, len(_cell(row.get(name))))
            sheet.column_dimensions[get_column_letter(index)].width = min(longest + 2, 60)
        sheet.freeze_panes = "A2"
        total += len(rows)

    if not workbook.worksheets:
        workbook.create_sheet("Данные")
    workbook.save(str(path))
    return total


def export_excel(
    path: Path,
    columns: list[tuple[str, str]],
    rows: list[dict],
    title: str = "Данные",
) -> int:
    """Пишет .xlsx с заголовком жирным шрифтом и автошириной колонок."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:  # pragma: no cover - зависит от окружения
        raise ExportUnavailable(
            "Для Excel нужна библиотека openpyxl: python -m pip install openpyxl"
        ) from exc

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = (title or "Данные")[:31]

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1E66F5")
    sheet.append([header for _name, header in columns])
    for cell in sheet[1]:
        cell.font = header_font
        cell.fill = header_fill

    for row in rows:
        sheet.append([row.get(name) for name, _header in columns])

    # Автоширина: длина самого длинного значения в колонке (но не больше 60).
    for index, (name, header) in enumerate(columns, start=1):
        longest = len(str(header))
        for row in rows:
            longest = max(longest, len(_cell(row.get(name))))
        sheet.column_dimensions[get_column_letter(index)].width = min(longest + 2, 60)

    sheet.freeze_panes = "A2"
    workbook.save(str(path))
    return len(rows)
