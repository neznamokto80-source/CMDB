"""Тесты импорта CSV и проверки обязательных полей."""
from __future__ import annotations

import csv
import zipfile
from pathlib import Path

import pytest

from utils.importer import (
    ImportFileError,
    apply_rows,
    map_columns,
    missing_required,
    prepare_rows,
    read_table,
)


def write_csv(path: Path, headers: list[str], rows: list[list], delimiter=";",
              encoding="utf-8-sig") -> Path:
    """Пишет тестовый CSV."""
    with path.open("w", encoding=encoding, newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter)
        writer.writerow(headers)
        writer.writerows(rows)
    return path


def test_reads_utf8_and_cp1251_csv(tmp_path):
    """CSV читается в UTF-8 и в кодировке русского Excel."""
    headers = ["Код РМ", "Расположение"]
    utf8 = write_csv(tmp_path / "a.csv", headers, [["РМ-0001", "Каб. 101"]])
    cp = write_csv(tmp_path / "b.csv", headers, [["РМ-0002", "Каб. 102"]],
                   encoding="cp1251")

    first = read_table(utf8)
    second = read_table(cp)
    assert first[0] == headers
    assert first[1][0] == "РМ-0001"
    assert second[1][0] == "РМ-0002"


def test_columns_by_label_and_name():
    """Заголовки сопоставляются по подписи и по имени поля."""
    by_name = map_columns("workplaces", ["code", "Код РМ", "Лишнее"])
    by_label = map_columns("workplaces", ["Код РМ", "Ответственный"])
    assert by_name == {"code": 0}
    assert by_label == {"code": 0, "user_login": 1}


def test_missing_required_column_is_reported():
    """Без колонки обязательного поля список missing не пуст."""
    mapping = map_columns("users", ["ФИО", "Почта"])
    missing = missing_required("users", mapping)
    assert [field.name for field in missing] == ["login"]

    full = map_columns("users", ["Логин", "ФИО"])
    assert missing_required("users", full) == []


def test_empty_required_field_blocks_row(services):
    """Пустой логин — ошибка строки, такая строка не грузится."""
    headers = ["Логин", "ФИО"]
    rows = [["", "Иванов Иван"], ["petrov", "Петров Пётр"]]
    result = prepare_rows("users", headers, [headers] + rows, services.users)

    assert len(result) == 2
    assert not result[0].ok
    assert "поле обязательно" in result[0].errors[0]
    assert result[1].ok


def test_status_label_and_lowercase_login(services):
    """Подпись статуса переводится в значение, логин приводится к нижнему."""
    headers = ["Логин", "ФИО", "Статус"]
    rows = [["IVANOV", "Иванов Иван", "Активен"]]
    result = prepare_rows("users", headers, [headers] + rows, services.users)

    assert result[0].ok
    assert result[0].values["login"] == "ivanov"
    assert result[0].values["status"] == "active"


def test_duplicate_in_file_is_error(services):
    """Повтор ключа внутри файла помечается ошибкой."""
    headers = ["Код РМ"]
    rows = [["РМ-0001"], ["РМ-0001"]]
    result = prepare_rows("workplaces", headers, [headers] + rows,
                          services.workplaces)

    assert result[0].ok
    assert not result[1].ok
    assert "повтор в файле" in result[1].errors[0]


def test_existing_key_is_error(services):
    """Ключ, который уже есть в актуальных данных, не грузится."""
    services.workplaces.create({"code": "РМ-0005"}, "tester")
    headers = ["Код РМ"]
    rows = [["РМ-0005"]]
    result = prepare_rows("workplaces", headers, [headers] + rows,
                          services.workplaces)

    assert not result[0].ok
    assert "уже есть" in result[0].errors[0]


def test_invalid_value_is_error(services):
    """Неверный IP даёт ошибку строки."""
    headers = ["Инвентарный №", "IP-адрес"]
    rows = [["INV-PC-0001", "999.1.1.1"]]
    result = prepare_rows("computers", headers, [headers] + rows,
                          services.computers)

    assert not result[0].ok


def test_apply_rows_imports_only_valid(services):
    """Загружаются только строки без ошибок."""
    headers = ["Логин", "ФИО"]
    rows = [["ivanov", "Иванов Иван"], ["", "Без логина"],
            ["petrov", "Петров Пётр"]]
    prepared = prepare_rows("users", headers, [headers] + rows, services.users)
    outcome = apply_rows(services.users, prepared)

    assert outcome.imported == 2
    assert outcome.skipped == 1
    assert services.users.get_current("ivanov") is not None
    assert services.users.get_current("petrov") is not None


def test_reads_xlsx(tmp_path):
    """Excel читается через openpyxl, если библиотека установлена."""
    openpyxl = pytest.importorskip("openpyxl")
    path = tmp_path / "users.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Логин", "ФИО"])
    sheet.append(["sidorov", "Сидоров Сидор"])
    workbook.save(str(path))

    table = read_table(path)
    assert table[0] == ["Логин", "ФИО"]
    assert table[1][0] == "sidorov"


def test_reads_ods(tmp_path):
    """OpenDocument читается без внешних библиотек."""
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:body><office:spreadsheet><table:table table:name=\"Лист1\">"
        "<table:table-row>"
        "<table:table-cell><text:p>Логин</text:p></table:table-cell>"
        "<table:table-cell><text:p>ФИО</text:p></table:table-cell>"
        "</table:table-row>"
        "<table:table-row>"
        "<table:table-cell><text:p>sidorov</text:p></table:table-cell>"
        "<table:table-cell><text:p>Сидоров Сидор</text:p></table:table-cell>"
        '<table:table-cell table:number-columns-repeated="20"/>'
        "</table:table-row>"
        "</table:table></office:spreadsheet></office:body></office:document-content>"
    )
    path = tmp_path / "users.ods"
    with zipfile.ZipFile(str(path), "w") as archive:
        archive.writestr(
            "mimetype", "application/vnd.oasis.opendocument.spreadsheet"
        )
        archive.writestr("content.xml", content)

    table = read_table(path)
    assert table[0] == ["Логин", "ФИО"]
    assert table[1][0] == "sidorov"
    assert table[1][1] == "Сидоров Сидор"


def test_unsupported_file(tmp_path):
    """Старый .xls не поддержан, текст ошибки понятен."""
    path = tmp_path / "old.xls"
    path.write_bytes(b"x")
    with pytest.raises(ImportFileError):
        read_table(path)
