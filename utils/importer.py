"""

Импорт данных из CSV, Excel и OpenDocument.



Модуль не пишет в БД напрямую: строки проверяются теми же валидаторами, что и

форма (repo.clean), затем создаются или обновляются через сервис сущности.

Поэтому правила ключа, статусов, ссылок и уникальности совпадают с ручным

вводом.



Формат файла:

  * первая строка — заголовки: имя поля (code) или подпись («Код РМ»);

  * остальные строки — данные;

  * обязательные поля без значения дают ошибку строки, строка не грузится.



Поддержаны файлы .csv, .txt, .xlsx, .xlsm и .ods. Для .ods внешняя

библиотека не нужна: файл читается через zipfile и разбор XML.



Если ключ строки уже есть в актуальных данных, строка может обновить запись

(update_existing). В предпросмотре видно действие: создать, обновить,

без изменений.

"""

from __future__ import annotations



import csv

import zipfile

from dataclasses import dataclass, field

from pathlib import Path

from xml.etree import ElementTree



from utils.diff import diff_dicts

from utils.errors import CmdbError, ValidationError

from utils.fields import ENTITY_KEYS, FIELDS, Field, field_map

from utils.validators import STATUS_LABELS



# Заголовки, которые считаем пустыми при поиске колонок.

_BOM = "\ufeff"



#: Подписи действий строки в предпросмотре.

ACTION_LABELS = {

    "create": "Создать",

    "update": "Обновить",

    "same": "Без изменений",

    "error": "Ошибка",

}





# Заголовки файла приложения «CMDB Сканер».

SCANNER_HEADERS: tuple[str, ...] = (
    "Дата",
    "Время",
    "Сканированный код",
    "Серийный номер",
    "Инвентарный номер",
    "Ответственный",
    "Кабинет",
    "ОС",
    "IP",
    "Имя хоста",
)

#: Необязательные колонки сканера: их может не быть в старом экспорте.
SCANNER_OPTIONAL_HEADERS: tuple[str, ...] = (
    "MAC-адрес",
)



# Префикс инвентарного номера → раздел техники.

SCANNER_PREFIX_TO_ENTITY: dict[str, str] = {

    "PC": "computers",

    "LT": "laptops",

    "MON": "monitors",

    "PH": "phones",

}





class ImportFileError(RuntimeError):

    """Файл не читается или формат не поддержан."""





@dataclass

class ImportRow:

    """Одна строка файла и результат её проверки."""



    number: int

    values: dict

    errors: list[str] = field(default_factory=list)

    warnings: list[str] = field(default_factory=list)

    #: create | update | same | error

    action: str = "create"

    #: Поля, которые изменятся при обновлении.

    changes: dict = field(default_factory=dict)

    #: Раздел техники для строк сканера (computers, laptops, ...).

    entity: str = ""



    @property

    def key(self) -> str:

        """Бизнес-ключ строки (как в файле, без нормализации)."""

        return str(self.values.get("__key__", "") or "")



    @property

    def ok(self) -> bool:

        """Строку можно загрузить."""

        return not self.errors



    @property

    def action_label(self) -> str:

        """Подпись действия для предпросмотра."""

        return ACTION_LABELS.get(self.action, self.action)





@dataclass

class ImportResult:

    """Итог загрузки."""



    imported: int = 0

    updated: int = 0

    unchanged: int = 0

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

    sheets = _read_xlsx_sheets(path)

    return sheets[0][1] if sheets else []





def _read_xlsx_sheets(path: Path) -> list[tuple[str, list[list]]]:

    """Читает все листы .xlsx: [(название листа, строки)]."""

    try:

        from openpyxl import load_workbook

    except ImportError as exc:

        raise ImportFileError(

            "Для Excel нужна библиотека openpyxl: python -m pip install openpyxl"

        ) from exc

    try:
        # read_only=False: openpyxl сам собирает размер листа по ячейкам.
        # В read_only он доверяет тегу dimension, а файлы сканера бывают
        # с dimension="A1" — тогда видна только первая колонка.
        workbook = load_workbook(str(path), read_only=False, data_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl бросает разные ошибки
        raise ImportFileError(f"Не удалось прочитать Excel: {exc}") from exc

    try:

        result: list[tuple[str, list[list]]] = []

        for sheet in workbook.worksheets:

            rows = [list(row) for row in sheet.iter_rows(values_only=True)]

            result.append((str(sheet.title or ""), rows))

        return result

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





def _read_ods_sheet(sheet) -> list[list]:

    """Строки одного листа ODS."""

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





def _read_ods_sheets(path: Path) -> list[tuple[str, list[list]]]:

    """Читает все листы .ods: это zip-архив с XML внутри."""

    try:

        with zipfile.ZipFile(str(path)) as archive:

            content = archive.read("content.xml")

    except (KeyError, zipfile.BadZipFile, OSError) as exc:

        raise ImportFileError(f"Не удалось прочитать ODS: {exc}") from exc

    try:

        # Локальный файл ODS, внешние сущности не загружаются;
        # защита expat от «миллиона смехов» включена в Python.
        root = ElementTree.fromstring(content)  # nosec B314

    except ElementTree.ParseError as exc:

        raise ImportFileError(f"Файл ODS повреждён: {exc}") from exc



    sheets: list[tuple[str, list[list]]] = []

    for sheet in root.iter(f"{{{_ODS_TABLE}}}table"):

        title = str(sheet.get(f"{{{_ODS_TABLE}}}name") or f"Лист {len(sheets) + 1}")

        sheets.append((title, _read_ods_sheet(sheet)))

    return sheets





def _read_ods(path: Path) -> list[list]:

    """Читает первый лист .ods."""

    sheets = _read_ods_sheets(path)

    return sheets[0][1] if sheets else []





def read_sheets(path: Path) -> list[tuple[str, list[list]]]:

    """Читает все листы файла: [(название листа, строки)]."""

    path = Path(path)

    if not path.exists():

        raise ImportFileError(f"Файл не найден: {path}")

    suffix = path.suffix.lower()

    if suffix in (".xlsx", ".xlsm"):

        return _read_xlsx_sheets(path)

    if suffix == ".ods":

        return _read_ods_sheets(path)

    if suffix == ".xls":

        raise ImportFileError(

            "Старый формат .xls не поддержан. Сохраните файл как .xlsx, .ods или CSV."

        )

    if suffix in (".csv", ".txt"):

        rows, _encoding = _open_csv(path)

        return [("", rows)]

    raise ImportFileError("Поддержаны файлы .csv, .xlsx и .ods")





def read_table(path: Path) -> list[list]:

    """Читает первый лист файла в таблицу строк."""

    sheets = read_sheets(path)

    return sheets[0][1] if sheets else []





def map_columns(entity: str, headers: list) -> dict[str, int]:

    """Сопоставляет заголовки файла с полями сущности.



    Заголовок может быть именем поля (code) или подписью («Код РМ»).

    Возвращает имя поля → номер колонки.

    """

    fields = FIELDS[entity]

    by_label = {_title(field.label): field.name for field in fields}

    by_name = {_title(field.name): field.name for field in fields}

    mapping: dict[str, int] = {}

    for index, header in enumerate(headers):

        text = _clean_header(header)

        if not text:

            continue

        name = by_label.get(_title(text)) or by_name.get(_title(text))

        if name and name not in mapping:

            mapping[name] = index

    return mapping





def _title(text: str) -> str:

    """Нормализованный заголовок для сравнения.



    Пробелы, точки и регистр не важны: «Инв. Номер» и «Инвентарный №»

    приводятся к одной форме. Похожие буквы заменяются: латинская «C» и

    русская «С» в заголовке не различаются.

    """

    text = str(text or "").replace(_BOM, "").strip().casefold()

    text = text.replace("ё", "е")

    for source, target in (

        ("c", "с"), ("a", "а"), ("e", "е"), ("o", "о"), ("p", "р"),

        ("x", "х"), ("y", "у"), ("k", "к"), ("m", "м"), ("t", "т"),

        ("h", "н"), ("b", "в"),

    ):

        text = text.replace(source, target)

    for char in (".", ",", ":", ";", "№", "(", ")", "/", "\\", "_", "-"):

        text = text.replace(char, " ")

    return " ".join(text.split())





def missing_required(entity: str, mapping: dict[str, int]) -> list[Field]:

    """Обязательные поля, для которых в файле нет колонки."""

    return [

        field

        for field in FIELDS[entity]

        if (field.required or field.name == ENTITY_KEYS[entity])

        and field.name not in mapping

    ]





def detect_entity(headers: list) -> str:

    """Подбирает сущность по заголовкам файла: угадывает раздел.



    Раздел подходит, если в файле есть все обязательные поля. Из подходящих

    берётся тот, где совпало больше колонок.

    """

    best = ""

    best_score = 0

    for entity in FIELDS:

        mapping = map_columns(entity, headers)

        if missing_required(entity, mapping):

            continue

        if len(mapping) > best_score:

            best = entity

            best_score = len(mapping)

    return best





def _cell(row: list, index: int) -> str:

    """Значение ячейки строкой: None и пустые ячейки → \"\"."""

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

    return text  # название из справочника проверит валидатор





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

    mapping: dict[str, int] | None = None,

    update_existing: bool = False,

) -> list[ImportRow]:

    """Проверяет строки файла и возвращает их с найденными ошибками.



    Проверка:

      1. нет обязательного значения (колонка есть, ячейка пуста);

      2. значение не проходит валидатор (код, IP, почта, число, статус);

      3. ключ повторяется в файле;

      4. ключ уже есть в БД: ошибка или обновление (update_existing).

        """
    if entity == "scanner":
        return prepare_scanner_rows(
            headers, raw_rows, service, update_existing=update_existing, mapping=mapping
        )
    mapping = map_columns(entity, headers) if mapping is None else dict(mapping)
    key_field = ENTITY_KEYS[entity]

    fields = field_map(entity)

    required = [

        fields[name]

        for name, field_item in fields.items()

        if field_item.required or name == key_field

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



        if row.errors:

            row.action = "error"

            result.append(row)

            continue



        try:

            cleaned = service.repo.clean(values)

        except (ValidationError, CmdbError) as exc:

            row.errors.append(_readable_error(exc))

            row.action = "error"

            result.append(row)

            continue



        key = str(cleaned.get(key_field, ""))

        row.values.update(cleaned)

        row.values["__key__"] = key

        if key in seen:

            row.errors.append(

                f"«{fields[key_field].label}» «{key}»: повтор в файле "

                f"(строка {seen[key]})"

            )

            row.action = "error"

            result.append(row)

            continue

        seen[key] = offset



        current = service.get_current(key)

        if current is None:

            row.action = "create"

        elif not update_existing:

            row.errors.append(f"«{key}» уже есть в актуальных данных")

            row.action = "error"

        else:

            changes = {

                name: cleaned[name]

                for name in values

                if name in cleaned and name != key_field

            }

            diff = diff_dicts(current, {**current, **changes}, service.repo.columns)

            if diff:

                row.action = "update"

                row.changes = {name: changes[name] for name in diff if name in changes}

            else:

                row.action = "same"

        result.append(row)

    return result





def apply_rows(
    service, rows: list[ImportRow], update_existing: bool = False
) -> ImportResult:
    """Создаёт и обновляет записи для строк без ошибок."""
    if hasattr(service, "entity_service") and not hasattr(service, "repo"):
        return apply_scanner_rows(service, rows, update_existing=update_existing)
    outcome = ImportResult()

    for row in rows:

        if not row.ok:

            outcome.skipped += 1

            continue

        if row.action == "same":

            outcome.unchanged += 1

            continue

        if row.action == "update":

            if not update_existing:

                outcome.skipped += 1

                continue

            try:

                service.update(row.key, dict(row.changes))

            except (ValidationError, CmdbError) as exc:

                outcome.skipped += 1

                outcome.errors.append(f"Строка {row.number}: {_readable_error(exc)}")

            except Exception as exc:  # noqa: BLE001 - одна строка не должна рушить импорт

                outcome.skipped += 1

                outcome.errors.append(f"Строка {row.number}: {exc}")

            else:

                outcome.updated += 1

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





def _scanner_header_index(headers: list) -> dict[str, int] | None:

    """Сопоставляет заголовки файла с заголовками сканера.



    Возвращает канонический заголовок → номер колонки или None, если набор

    заголовков не совпадает со сканером (лишние или недостающие колонки).

    """

    cleaned = [_clean_header(header) for header in headers]
    present = [item for item in cleaned if item]
    minimum = len(SCANNER_HEADERS)
    maximum = minimum + len(SCANNER_OPTIONAL_HEADERS)
    if not minimum <= len(present) <= maximum:
        return None

    mapping: dict[str, int] = {}
    used: set[int] = set()
    for canonical in SCANNER_HEADERS:
        target = _title(canonical)
        found = None
        for index, header in enumerate(cleaned):
            if index in used:
                continue
            if _title(header) == target:
                found = index
                break
        if found is None:
            return None
        mapping[canonical] = found
        used.add(found)

    # Остальные колонки допустимы только из необязательных.
    for index, header in enumerate(cleaned):
        if index in used or not header:
            continue
        matched = None
        for canonical in SCANNER_OPTIONAL_HEADERS:
            if _title(header) == _title(canonical):
                matched = canonical
                break
        if matched is None or matched in mapping:
            return None
        mapping[matched] = index
        used.add(index)

    if not minimum <= len(used) <= maximum:
        return None

    return mapping





def is_scanner_headers(headers: list) -> bool:

    """Проверяет, что заголовки файла — формат сканера."""

    return _scanner_header_index(headers) is not None





def is_scanner_file(headers: list) -> bool:

    """Синоним is_scanner_headers."""

    return is_scanner_headers(headers)





def detect_scanner(headers: list) -> bool:

    """Синоним is_scanner_headers."""

    return is_scanner_headers(headers)





def scanner_entity_for_inventory(inventory_no: str) -> str | None:

    """Раздел техники по префиксу инвентарного номера."""

    text = str(inventory_no or "").strip().upper()

    if not text or "-" not in text:

        return None

    prefix = text.split("-", 1)[0]

    return SCANNER_PREFIX_TO_ENTITY.get(prefix)





def _services_get(services, entity: str):

    if hasattr(services, "entity_service"):

        return services.entity_service(entity)

    if isinstance(services, dict):

        return services[entity]

    raise AttributeError("services не поддерживает entity_service")





def prepare_scanner_rows(

    headers: list,

    raw_rows: list[list],

    services,

    update_existing: bool = True,

    mapping: dict[str, int] | None = None,

) -> list[ImportRow]:

    """Проверяет строки файла сканера и готовит их к загрузке.



    Каждая строка ищет существующую запись техники по серийному номеру, а при

    его отсутствии — по инвентарному. При совпадении готовится обновление

    только непустых полей скана. Ненайденная запись помечается ошибкой.

    """

    if not headers and not raw_rows:
        return []
    if not raw_rows:
        return []
    header_index = _scanner_header_index(headers)
    if header_index is None:
        raise ImportFileError(

            "Файл не распознан как экспорт сканера «CMDB Сканер»: "

            "ожидаются колонки " + ", ".join(SCANNER_HEADERS)

        )



    idx_serial = header_index["Серийный номер"]

    idx_inventory = header_index["Инвентарный номер"]

    idx_scanned = header_index["Сканированный код"]

    idx_owner = header_index["Ответственный"]

    idx_cabinet = header_index["Кабинет"]

    idx_os = header_index["ОС"]
    idx_ip = header_index["IP"]
    idx_host = header_index["Имя хоста"]
    idx_mac = header_index.get("MAC-адрес")




    result: list[ImportRow] = []

    seen: dict[str, int] = {}



    for offset, raw in enumerate(raw_rows[1:], start=2):

        serial = _cell(raw, idx_serial)

        inventory = _cell(raw, idx_inventory)

        scanned_code = _cell(raw, idx_scanned)

        owner = _cell(raw, idx_owner)

        cabinet = _cell(raw, idx_cabinet)

        os_value = _cell(raw, idx_os)

        ip_value = _cell(raw, idx_ip)
        host_value = _cell(raw, idx_host)
        mac_value = _cell(raw, idx_mac) if idx_mac is not None else ""

        values: dict = {
            "serial_no": serial,
            "inventory_no": inventory,
            "owner": owner,
            "cabinet": cabinet,
            "os": os_value,
            "ip": ip_value,
            "host_name": host_value,
            "mac": mac_value,
            "scanned_code": scanned_code,
        }

        if not any(str(v).strip() for v in values.values()):

            continue



        row = ImportRow(number=offset, values=dict(values))

        entity = scanner_entity_for_inventory(inventory)



        # Если инвентарный номер не задан, ищем раздел по серийному номеру.

        if entity is None and serial:

            found_entities: list[str] = []

            for candidate in ("computers", "laptops", "monitors", "phones"):

                try:

                    service = _services_get(services, candidate)

                except Exception:  # noqa: BLE001

                    continue

                if service.get_current_by_serial(serial) is not None:

                    found_entities.append(candidate)

            if len(found_entities) == 1:

                entity = found_entities[0]

            elif len(found_entities) > 1:

                row.errors.append(

                    f"Серийный номер «{serial}» найден в нескольких разделах"

                )

                row.action = "error"

                result.append(row)

                continue



        if entity is None:

            row.errors.append(

                "Не удалось определить раздел техники по инвентарному номеру "

                f"«{inventory}»"

            )

            row.action = "error"

            result.append(row)

            continue



        row.entity = entity

        service = _services_get(services, entity)



        # Поиск дубля в файле.

        seen_key = f"{entity}:{serial or inventory}"

        if seen_key in seen:

            row.errors.append(

                f"Повтор в файле (строка {seen[seen_key]})"

            )

            row.action = "error"

            result.append(row)

            continue



        # Поиск существующей записи.

        current = None

        if serial:

            current = service.get_current_by_serial(serial)

        if current is None and inventory:

            current = service.get_current(inventory)



        if current is None:

            if serial:

                row.errors.append(

                    f"Запись с серийным номером «{serial}» не найдена"

                )

            else:

                row.errors.append(f"Запись «{inventory}» не найдена")

            row.action = "error"

            result.append(row)

            continue



        seen[seen_key] = offset



        # Поля, которые реально есть в разделе.

        columns = getattr(service.repo, "columns", ())

        candidate_changes: dict = {}

        if inventory:

            candidate_changes["inventory_no"] = inventory

        if owner:

            candidate_changes["owner"] = owner

        if cabinet:

            candidate_changes["cabinet"] = cabinet

        if os_value:

            candidate_changes["os"] = os_value

        if ip_value:
            candidate_changes["ip"] = ip_value
        if mac_value:
            candidate_changes["mac"] = mac_value
        if host_value:

            if "host_name" in columns:

                candidate_changes["host_name"] = host_value

            elif "name" in columns and entity in ("computers", "laptops", "monitors"):

                candidate_changes["name"] = host_value



        # Оставляем только поля раздела.

        candidate_changes = {

            name: value

            for name, value in candidate_changes.items()

            if name in columns

        }



        try:

            cleaned = service.repo.clean(candidate_changes, partial=True)

        except Exception as exc:  # noqa: BLE001

            row.errors.append(str(exc))

            row.action = "error"

            result.append(row)

            continue



        # Объединяем с текущей записью.

        before = dict(current)

        merged = {name: before.get(name) for name in columns}

        merged.update(cleaned)

        from utils.diff import diff_dicts



        diff = diff_dicts(before, merged, columns)

        if not diff:

            row.action = "same"

            row.changes = {}

        else:

            row.action = "update"

            row.changes = {

                name: cleaned[name]

                for name in cleaned

                if name in diff

            }

        row.values["__key__"] = str(current.get(service.repo.key_field, ""))

        result.append(row)



    return result





def apply_scanner_rows(services, rows: list[ImportRow], update_existing: bool = True) -> ImportResult:

    """Загружает строки сканера, группируя по разделу техники."""

    outcome = ImportResult()

    by_entity: dict[str, list[ImportRow]] = {}

    for row in rows:

        by_entity.setdefault(row.entity or "", []).append(row)

    for entity, entity_rows in by_entity.items():

        if not entity:

            outcome.skipped += len(entity_rows)

            continue

        try:

            service = _services_get(services, entity)

        except Exception as exc:  # noqa: BLE001

            outcome.skipped += len(entity_rows)

            outcome.errors.append(str(exc))

            continue

        result = apply_rows(service, entity_rows, update_existing=update_existing)

        outcome.imported += result.imported

        outcome.updated += result.updated

        outcome.unchanged += result.unchanged

        outcome.skipped += result.skipped

        outcome.errors.extend(result.errors)

    return outcome





# Синонимы для совместимости с возможными именами в тестах.

prepare_scan_rows = prepare_scanner_rows

apply_scan_rows = apply_scanner_rows

is_scanner = is_scanner_headers

detect_scanner_headers = is_scanner_headers

