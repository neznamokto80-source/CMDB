"""Тесты доработок 2.5.0: обновление при импорте, листы, даты, комплект, качество."""
from __future__ import annotations

import pytest

from utils.export import export_workbook
from utils.importer import (
    apply_rows,
    detect_entity,
    map_columns,
    prepare_rows,
    read_sheets,
)
from utils.labels import render_labels
from utils.validators import normalize_date


def test_import_updates_existing(services):
    """Строка с существующим ключом обновляет запись, а не ошибка."""
    services.workplaces.create({"code": "РМ-0005", "location": "Каб. 1"}, "tester")
    headers = ["Код РМ", "Расположение"]
    mapping = {"code": 0, "location": 1}
    rows = [["РМ-0005", "Каб. 2"], ["РМ-0006", "Каб. 3"]]
    prepared = prepare_rows("workplaces", headers, [headers] + rows,
                            services.workplaces, mapping=mapping,
                            update_existing=True)
    assert prepared[0].ok and prepared[0].action == "update"
    assert prepared[1].ok and prepared[1].action == "create"
    outcome = apply_rows(services.workplaces, prepared, update_existing=True)
    assert outcome.updated == 1 and outcome.imported == 1
    assert services.workplaces.get_current("РМ-0005")["location"] == "Каб. 2"


def test_import_manual_mapping(services):
    """Ручное сопоставление колонок работает вместо подписей."""
    headers = ["Col A", "Col B"]
    mapping = {"code": 0, "location": 1}
    rows = [["РМ-0001", "Каб. 101"]]
    prepared = prepare_rows("workplaces", headers, [headers] + rows,
                            services.workplaces, mapping=mapping)
    assert prepared[0].ok
    assert prepared[0].values["location"] == "Каб. 101"


def test_detect_entity_by_headers():
    """Раздел угадывается по заголовкам листа."""
    assert detect_entity(["Логин", "ФИО"]) == "users"
    assert detect_entity(["Код РМ", "Расположение"]) == "workplaces"


def test_read_sheets_xlsx(tmp_path):
    """Все листы книги читаются, а не только первый."""
    openpyxl = pytest.importorskip("openpyxl")
    path = tmp_path / "book.xlsx"
    workbook = openpyxl.Workbook()
    first = workbook.active
    first.title = "Люди"
    first.append(["Логин"]); first.append(["ivanov"])
    second = workbook.create_sheet("РМ")
    second.append(["Код РМ"]); second.append(["РМ-0001"])
    workbook.save(str(path))
    sheets = read_sheets(path)
    assert [title for title, _rows in sheets] == ["Люди", "РМ"]
    assert sheets[1][1][1][0] == "РМ-0001"


def test_dates_normalize():
    """Даты: год и ДД.ММ.ГГГГ приводятся к ISO."""
    assert normalize_date("2021", "manufacture_date", "Дата") == "2021"
    assert normalize_date("10.12.2021", "inventory_date", "Дата") == "2021-12-10"
    assert normalize_date("2021-12-10", "inventory_date", "Дата") == "2021-12-10"


def test_kit_attach_and_free(services):
    """Аксессуар в комплекте один раз; свободные — без занятых."""
    services.computers.create({"inventory_no": "PC-0001"}, "tester")
    services.monitors.create({"inventory_no": "MON-0001"}, "tester")
    services.monitors.create({"inventory_no": "MON-0002"}, "tester")
    services.kit.attach("pc", "PC-0001", "monitor", "MON-0001", "", "tester")
    parts = services.kit.parts("pc", "PC-0001")
    assert len(parts) == 1 and parts[0]["part_no"] == "MON-0001"
    free = [row["inventory_no"] for row in services.kit.free_parts("monitor")]
    assert free == ["MON-0002"]
    with pytest.raises(Exception):
        services.kit.attach("pc", "PC-0001", "monitor", "MON-0001", "", "tester")


def test_quality_finds_missing_serial(services):
    """Отчёт находит технику без серийного номера."""
    services.computers.create({"inventory_no": "PC-0001"}, "tester")
    services.computers.create({"inventory_no": "PC-0002", "serial_no": "SN1"}, "tester")
    services.computers.create({"inventory_no": "PC-0003", "serial_no": "SN1"}, "tester")
    problems = {issue["object"] for issue in services.quality.report()
                if "серийн" in issue["problem"]}
    assert "PC-0001" in problems


def test_export_workbook_and_labels(tmp_path):
    """Книга Excel с листами и страница наклеек пишутся."""
    openpyxl = pytest.importorskip("openpyxl")
    path = tmp_path / "all.xlsx"
    total = export_workbook(path, [("Лист1", [("code", "Код")], [{"code": "РМ-1"}])])
    assert total == 1 and path.exists()
    html = render_labels([{"number": "PC-0001", "title": "ПК", "serial": "S/N X"}], "Наклейки")
    assert "PC-0001" in html and "S/N X" in html


def test_values_rename_updates_records(services):
    """Переименование значения справочника меняет все записи."""
    services.computers.create({"inventory_no": "PC-0001", "cabinet": "101"}, "tester")
    services.computers.create({"inventory_no": "PC-0002", "cabinet": "101"}, "tester")
    updated = services.values_dict.rename("computers", "cabinet", "101", "101а")
    assert updated == 2
    assert services.computers.get_current("PC-0001")["cabinet"] == "101а"
