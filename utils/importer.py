"""
Импорт данных из CSV, Excel и OpenDocument.

Модуль не пишет в БД напрямую: строки проверяются теми же валидаторами, что и
форма (repo.clean), затем создаются через сервис сущности. Поэтому правила
ключа, статусов, ссылок и уникальности совпадают с ручным вводом.

Формат файла:
  * первая строка — заголовки: имя поля (code) или подпись («Код РМ»);
  * остальные строки — данные;
  * обязательные поля без значения дают ошибку строки, строка не грузится.

Поддержаны файлы .csv, .txt, .xlsx, .xlsm и .ods. Для .ods внешняя
библиотека не нужна: файл читается через zipfile и разбор XML.
"""
from __future__ import annotations

import csv
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

from utils.errors import CmdbError, ValidationError
from utils.fields import ENTITY_KEYS, FIELDS, Field, field_map
from utils.validators import STATUS_LABELS

# Заголовки, которые считаем пустыми при поиске колонок.
_BOM = "\ufeff"


class ImportFileError(RuntimeError):
    """Файл не читается или формат не поддержан."""


@dataclass
class ImportRow:
    """Одна строка файла и результат её проверки."""

    number: int
    values: dict
    errors: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        """Бизнес-ключ строки (как в файле, без нормализации)."""
        return str(self.values.get("__key__", "") or "")

    @property
    def ok(self) -> bool:
        """Строку можно загрузить."""
        return not self.errors


@dataclass
class ImportResult:
    """Итог загрузки."""

    imported: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def _clean_header(text) -> str:
    """Заголовок колонки без BOM и лишних пробелов."""
    return str(text or "").replace(_BOM, "").strip()


def _open_csv(path: Path):
    """Открывает CSV: utf-8-sig, затем cp1251 (русский Excel)."""
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "cp1251", "utf-8"):
        try:
            handle = path.open("r", encoding=encoding, newline="")
            sample = handle.read(8192)
            handle.seek(0)
            delimiter = _sniff_delimiter(sample)
            return list(csv.reader(handle, delimiter=delimiter)), encoding
        except UnicodeDecodeError as exc:  # пробуем следующую кодировку
            last_error = exc
            continue
        except OSError as exc:
            raise ImportFileError(f"Не удалось открыть файл: {exc}") from exc
    raise ImportFileError(
        "Не удалось определить кодировку CSV. Сохраните файл в UTF-8."
    ) from last_error


def _sniff_delimiter(sample: str) -> str:
    """Разделитель CSV: «;» из русского Excel, иначе по частоте."""
    try:
        return csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
    except csv.Error:
        return ";" if sample.count(";") >= sample.count(",") else ","


def _read_xlsx(path: Path) -> list[list]:
    """Читает первый лист .xlsx через openpyxl."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ImportFileError(
            "Для Excel нужна библиотека openpyxl: pip install openpyxl"
        ) from exc
    try:
        workbook = load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl бросает разные ошибки
        raise ImportFileError(f"Не удалось прочитать Excel: {exc}") from exc
    try:
        sheet = workbook.active
        return [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()


# Пространства имён OpenDocument.
_ODS_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_ODS_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_ODS_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
#: Предел повторов ячеек и строк: в ODS пустые хвосты повторяются тысячи раз.
_ODS_MAX_REPEAT = 200


def _ods_cell_text(cell) -> str:
    """Текст ячейки ODS: абзацы, иначе значение числа или даты."""
    parts = ["".join(node.itertext()) for node in cell.findall(f"{{{_ODS_TEXT}}}p")]
    text = "\n".join(part for part in parts if part).strip()
    if text:
        return text
    for name in ("value", "date-value", "time-value", "boolean-value"):
        value = cell.get(f"{{{_ODS_OFFICE}}}{name}")
        if value:
            return value
    return ""


def _read_ods(path: Path) -> list[list]:
    """Читает первый лист .ods: это zip-архив с XML внутри."""
    try:
        with zipfile.ZipFile(str(path)) as archive:
            content = archive.read("content.xml")
    except (KeyError, zipfile.BadZipFile, OSError) as exc:
        raise ImportFileError(f"Не удалось прочитать ODS: {exc}") from exc
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise ImportFileError(f"Файл ODS повреждён: {exc}") from exc

    sheet = root.find(f".//{{{_ODS_TABLE}}}table")
    if sheet is None:
        return []

    rows: list[list] = []
    for row in sheet.findall(f"{{{_ODS_TABLE}}}table-row"):
        cells: list = []
        for cell in list(row):
            if cell.tag not in (
                f"{{{_ODS_TABLE}}}table-cell",
                f"{{{_ODS_TABLE}}}covered-table-cell",
            ):
                continue
            try:
                repeat = int(cell.get(f"{{{_ODS_TABLE}}}number-columns-repeated", "1"))
            except ValueError:
                repeat = 1
            repeat = max(1, min(repeat, _ODS_MAX_REPEAT))
            value = _ods_cell_text(cell)
            # Длинные повторы пустых ячеек в конце строки не нужны.
            if not value and repeat > 1:
                repeat = 1
            cells.extend([value] * repeat)
        while cells and cells[-1] == "":
            cells.pop()
        try:
            row_repeat = int(row.get(f"{{{_ODS_TABLE}}}number-rows-repeated", "1"))
        except ValueError:
            row_repeat = 1
        row_repeat = max(1, min(row_repeat, _ODS_MAX_REPEAT))
        if not cells:
            row_repeat = 1
        rows.extend([list(cells)] * row_repeat)

    while rows and not any(str(value).strip() for value in rows[-1]):
        rows.pop()
    return rows


def read_table(path: Path) -> list[list]:
    """Читает файл в таблицу строк: CSV, TXT, XLSX, XLSM или ODS."""
    path = Path(path)
    if not path.exists():
        raise ImportFileError(f"Файл не найден: {path}")
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    if suffix == ".ods":
        return _read_ods(path)
    if suffix == ".xls":
        raise ImportFileError(
            "Старый формат .xls не поддержан. Сохраните файл как .xlsx, .ods или CSV."
        )
    if suffix in (".csv", ".txt"):
        rows, _encoding = _open_csv(path)
        return rows
    raise ImportFileError("Поддержаны файлы .csv, .xlsx и .ods")


def map_columns(entity: str, headers: list) -> dict[str, int]:
    """Сопоставляет заголовки файла с полями сущности.

    Заголовок может быть именем поля (code) или подписью («Код РМ»).
    Возвращает имя поля → номер колонки.
    """
    fields = FIELDS[entity]
    by_label = {field.label.strip().casefold(): field.name for field in fields}
    by_name = {field.name.casefold(): field.name for field in fields}
    mapping: dict[str, int] = {}
    for index, header in enumerate(headers):
        text = _clean_header(header)
        if not text:
            continue
        name = by_label.get(text.casefold()) or by_name.get(text.casefold())
        if name and name not in mapping:
            mapping[name] = index
    return mapping


def missing_required(entity: str, mapping: dict[str, int]) -> list[Field]:
    """Обязательные поля, для которых в файле нет колонки."""
    return [
        field
        for field in FIELDS[entity]
        if (field.required or field.name == ENTITY_KEYS[entity])
        and field.name not in mapping
    ]


def _cell(row: list, index: int) -> str:
    """Значение ячейки строкой: None и пустые ячейки → ""."""
    if index >= len(row):
        return ""
    value = row[index]
    if value is None:
        return ""
    return str(value).strip()


def _status_value(raw: str) -> str:
    """Статус из файла: подпись («Активен») или значение (active)."""
    text = raw.strip()
    if not text:
        return "active"
    folded = text.casefold()
    for value, label in STATUS_LABELS.items():
        if folded in (value, label.casefold()):
            return value
    return text  # неизвестное значение проверит валидатор


def _readable_error(exc: Exception) -> str:
    """Текст ошибки валидатора без технических подробностей."""
    if isinstance(exc, ValidationError):
        return str(exc)
    return str(exc) or exc.__class__.__name__


def prepare_rows(
    entity: str,
    headers: list,
    raw_rows: list[list],
    service,
) -> list[ImportRow]:
    """Проверяет строки файла и возвращает их с найденными ошибками.

    Проверка трёх уровней:
      1. нет обязательного значения (колонка есть, ячейка пуста);
      2. значение не проходит валидатор (код, IP, почта, число);
      3. ключ повторяется в файле или уже есть в актуальных данных.
    """
    mapping = map_columns(entity, headers)
    key_field = ENTITY_KEYS[entity]
    fields = field_map(entity)
    required = [
        fields[name]
        for name, field in fields.items()
        if field.required or name == key_field
    ]
    result: list[ImportRow] = []
    seen: dict[str, int] = {}

    for offset, raw in enumerate(raw_rows[1:], start=2):
        values: dict = {}
        for name, index in mapping.items():
            values[name] = _cell(raw, index)
        if not any(str(value).strip() for value in values.values()):
            continue  # полностью пустая строка — пропускаем молча
        if "status" in fields:
            values["status"] = _status_value(values.get("status", ""))

        row = ImportRow(number=offset, values=dict(values))
        for field_item in required:
            if not str(values.get(field_item.name, "")).strip():
                row.errors.append(f"«{field_item.label}»: поле обязательно")

        if not row.errors:
            try:
                cleaned = service.repo.clean(values)
            except ValidationError as exc:
                row.errors.append(_readable_error(exc))
            except CmdbError as exc:
                row.errors.append(_readable_error(exc))
            else:
                row.values.update(cleaned)
                key = str(cleaned.get(key_field, ""))
                row.values["__key__"] = key
                if key in seen:
                    row.errors.append(
                        f"«{fields[key_field].label}» «{key}»: повтор в файле "
                        f"(строка {seen[key]})"
                    )
                else:
                    seen[key] = offset
                    if service.get_current(key) is not None:
                        row.errors.append(f"«{key}» уже есть в актуальных данных")
        result.append(row)
    return result


def apply_rows(service, rows: list[ImportRow]) -> ImportResult:
    """Создаёт записи для строк без ошибок. Ошибки БД попадают в отчёт."""
    outcome = ImportResult()
    for row in rows:
        if not row.ok:
            outcome.skipped += 1
            continue
        values = {k: v for k, v in row.values.items() if k != "__key__"}
        try:
            service.create(values)
        except (ValidationError, CmdbError) as exc:
            outcome.skipped += 1
            outcome.errors.append(f"Строка {row.number}: {_readable_error(exc)}")
        except Exception as exc:  # noqa: BLE001 - одна строка не должна рушить импорт
            outcome.skipped += 1
            outcome.errors.append(f"Строка {row.number}: {exc}")
        else:
            outcome.imported += 1
    return outcome


def template_headers(entity: str) -> list[str]:
    """Заголовки для шаблона файла — подписи полей."""
    return [field.label for field in FIELDS[entity]]
