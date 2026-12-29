"""Тесты доработок 3.24.0: модели, MAC-адрес, импорт сканера, картриджи."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook

from db.connection import Database, ensure_database
from db.migrations import SCHEMA_VERSION
from services import AppServices
from services.model_service import ModelService
from utils.errors import AccessDeniedError, ValidationError
from utils.fields import FIELDS
from utils.importer import (
    SCANNER_HEADERS,
    is_scanner_file,
    map_columns,
    prepare_scanner_rows,
    read_table,
)
from utils.validators import validate_mac, warranty_until_from


def _make_xlsx(path: Path, rows: list[list], broken_dimension: bool = False) -> Path:
    """Создаёт xlsx; при broken_dimension ставит dimension=\"A1\"."""
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    if broken_dimension:
        with zipfile.ZipFile(path, "r") as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        xml_name = "xl/worksheets/sheet1.xml"
        xml = files[xml_name].decode("utf-8")
        xml = re.sub(
            r'<dimension ref="[^"]*"\s*/>',
            '<dimension ref="A1"/>',
            xml,
            count=1,
        )
        files[xml_name] = xml.encode("utf-8")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
    return path


def _scanner_headers(with_mac: bool = True) -> list[str]:
    headers = list(SCANNER_HEADERS)
    if with_mac:
        headers.append("MAC-адрес")
    return headers


def _scanner_row(headers: list[str], mac: str = "aa-bb-cc-dd-ee-ff") -> list[str]:
    values = {
        "Дата": "23.12.2026",
        "Время": "10:00:00",
        "Сканированный код": "CODE-1",
        "Серийный номер": "SN-100",
        "Инвентарный номер": "PC-100",
        "Ответственный": "Иванов Иван",
        "Кабинет": "101",
        "ОС": "Windows 11",
        "IP": "10.0.0.15",
        "Имя хоста": "PC-100",
        "MAC-адрес": mac,
    }
    return [values.get(header, "") for header in headers]


# --------------------------------------------------------------------------- #
#  1. Импорт xlsx с битым dimension
# --------------------------------------------------------------------------- #
def test_xlsx_broken_dimension_reads_all_columns(tmp_path):
    """Файл с dimension=\"A1\" читается целиком, а не одной колонкой."""
    headers = _scanner_headers(with_mac=True)
    path = _make_xlsx(
        tmp_path / "scanner.xlsx",
        [headers, _scanner_row(headers)],
        broken_dimension=True,
    )
    rows = read_table(path)
    assert len(rows) == 2
    assert list(rows[0]) == headers
    assert len(rows[0]) == 11
    assert rows[1][3] == "SN-100"
    assert rows[1][4] == "PC-100"
    assert rows[1][-1] == "aa-bb-cc-dd-ee-ff"
    assert is_scanner_file(rows[0]) is True


def test_scanner_detection_ten_headers_and_optional_mac(tmp_path):
    """Сканер распознаётся по 10 заголовкам, MAC-адрес необязателен."""
    old_headers = list(SCANNER_HEADERS)
    new_headers = _scanner_headers(with_mac=True)
    assert is_scanner_file(old_headers) is True
    assert is_scanner_file(new_headers) is True
    assert is_scanner_file(old_headers + ["Лишняя колонка"]) is False
    assert is_scanner_file(old_headers[:-1]) is False

    # Обычное сопоставление полей видит все колонки файла.
    path = _make_xlsx(
        tmp_path / "normal.xlsx",
        [
            ["Инвентарный №", "Модель", "MAC-адрес", "Производитель"],
            ["PC-200", "Dell OptiPlex", "AA:BB:CC:DD:EE:FF", "Dell"],
        ],
    )
    rows = read_table(path)
    mapping = map_columns("computers", rows[0])
    assert mapping["inventory_no"] == 0
    assert mapping["model"] == 1
    assert mapping["mac"] == 2
    assert len(rows[0]) == 4

    # Отсутствие MAC-адреса в старом экспорте не мешает импорту.
    old_path = _make_xlsx(
        tmp_path / "old_scanner.xlsx",
        [old_headers, _scanner_row(old_headers)],
    )
    old_rows = read_table(old_path)
    assert is_scanner_file(old_rows[0]) is True


# --------------------------------------------------------------------------- #
#  2. MAC-адрес
# --------------------------------------------------------------------------- #
def test_mac_validation_normalizes_and_rejects():
    assert validate_mac("aa-bb-cc-dd-ee-ff") == "AA:BB:CC:DD:EE:FF"
    assert validate_mac(" AA:BB:CC:DD:EE:FF ") == "AA:BB:CC:DD:EE:FF"
    assert validate_mac("") is None
    for bad in ("AA:BB:CC:DD:EE", "AA:BB:CC:DD:EE:GG", "AA-BB-CC-DD-EE-FF-00"):
        with pytest.raises(ValidationError):
            validate_mac(bad)


def test_mac_stored_in_device_card_table_and_search(database, services):
    """MAC хранится единообразно, виден в карточке и ищется в любом виде."""
    services.computers.create({
        "inventory_no": "PC-300", "model": "Dell",
        "mac": "aa-bb-cc-dd-ee-ff",
    })
    row = services.computers.get_current("PC-300")
    assert row["mac"] == "AA:BB:CC:DD:EE:FF"
    # В отчётах и карточке поле mac есть.
    columns = [column.header for column in __import__(
        "ui.models.computers_model", fromlist=["ComputersModel"]
    ).ComputersModel.COLUMNS]
    assert "MAC-адрес" in columns
    for query in ("AA:BB:CC:DD:EE:FF", "aa-bb-cc-dd-ee-ff", "aabbccddeeff"):
        found = services.search.search(query, "computers")
        assert [item["key"] for item in found] == ["PC-300"], query
    assert "MAC AA:BB:CC:DD:EE:FF" in services.search.search(
        "AA:BB", "computers"
    )[0]["details"]


def test_mac_imported_from_scanner_optional_column(services):
    services.computers.create({
        "inventory_no": "PC-100", "serial_no": "SN-100", "os": "",
    })
    headers = _scanner_headers(with_mac=True)
    rows = [headers, _scanner_row(headers, mac="11-22-33-44-55-66")]
    prepared = prepare_scanner_rows(headers, rows, services)
    assert len(prepared) == 1
    assert prepared[0].action == "update"
    assert prepared[0].changes.get("mac") == "11:22:33:44:55:66"

    # Без колонки MAC-адреса импорт тоже проходит.
    old_headers = _scanner_headers(with_mac=False)
    old_rows = [old_headers, _scanner_row(old_headers)]
    prepared_old = prepare_scanner_rows(old_headers, old_rows, services)
    assert len(prepared_old) == 1
    assert prepared_old[0].action == "update"
    assert "mac" not in prepared_old[0].changes

    # Неверный MAC не проходит проверку строки.
    bad_rows = [headers, _scanner_row(headers, mac="zz:zz:zz:zz:zz:zz")]
    bad = prepare_scanner_rows(headers, bad_rows, services)
    assert bad[0].action == "error"
    assert bad[0].errors


def test_mac_field_exists_for_all_equipment():
    for entity in ("computers", "laptops", "printers", "monitors", "phones"):
        field = next(item for item in FIELDS[entity] if item.name == "mac")
        assert field.label == "MAC-адрес"
        assert field.kind == "mac"


# --------------------------------------------------------------------------- #
#  3. Справочник моделей
# --------------------------------------------------------------------------- #
def test_model_catalog_crud_warranty_and_uniqueness(services):
    model_id = services.models.add_model(
        "Dell OptiPlex 7010", "pc",
        cpu="Intel Core i5", disk_gb=512,
        manufacture_date="12.2025", warranty_months=24,
    )
    item = services.models.get_model(model_id)
    assert item["model"] == "Dell OptiPlex 7010"
    assert item["device_type"] == "pc"
    assert item["cpu"] == "Intel Core i5"
    assert item["disk_gb"] == 512
    assert item["manufacture_date"] == "2025-12"
    assert item["warranty_months"] == 24
    assert item["warranty_until"] == "2027-12-01"

    # Срок гарантии по умолчанию — 12 месяцев.
    default_id = services.models.add_model("HP ProBook 450", "laptop", diagonal=15.6)
    default = services.models.get_model(default_id)
    assert default["warranty_months"] == 12

    # Модель уникальна без учёта регистра.
    with pytest.raises(ValidationError):
        services.models.add_model("dell optiplex 7010", "pc")
    with pytest.raises(ValidationError):
        services.models.add_model("", "pc")
    with pytest.raises(ValidationError):
        services.models.add_model("Плохой тип", "unknown")
    with pytest.raises(ValidationError):
        services.models.add_model("Плохой диск", "pc", disk_gb=-5)

    assert services.models.update_model(
        model_id, "Dell OptiPlex 7010 SFF", "pc",
        cpu="Intel Core i7", disk_gb=1024,
        manufacture_date="2026-01", warranty_months=12,
    ) is True
    updated = services.models.get_model(model_id)
    assert updated["model"] == "Dell OptiPlex 7010 SFF"
    assert updated["disk_gb"] == 1024
    assert updated["warranty_until"] == "2027-01-01"
    assert any(item["model"] == "HP ProBook 450" for item in
               services.models.list_models(device_type="laptop"))
    assert services.models.model_names("laptops") == ["HP ProBook 450"]

    # Мягкое удаление: модель скрыта, но имя можно занять снова.
    assert services.models.delete_model(model_id) is True
    assert services.models.get_model(model_id) is None
    services.models.add_model("Dell OptiPlex 7010 SFF", "pc")

    # Изменения справочника попадают в журнал действий.
    rows = services.database.query(
        "SELECT * FROM audit_log WHERE table_name = 'device_models'"
    )
    assert rows
    assert {str(row["action"]) for row in rows} >= {"CREATE", "UPDATE", "DELETE"}


def test_warranty_date_calculation():
    assert warranty_until_from("2026-12", 12) == "2027-12-01"
    assert warranty_until_from("2026-12", 0) == "2026-12-01"
    assert warranty_until_from("2025", 12) == "2026-01-01"
    assert warranty_until_from("", 12) is None
    assert warranty_until_from("2026-13", 12) is None


def test_model_autofill_does_not_overwrite_manual_values():
    """Пустые поля заполняются, заполненные вручную остаются."""
    model = {
        "model": "ThinkPad T14", "device_type": "laptop",
        "diagonal": 14.0, "cpu": "Intel Core i7", "disk_gb": 512,
        "manufacture_date": "2025-06", "warranty_months": 24,
    }
    columns = ("model", "diagonal", "cpu", "disk_gb",
               "manufacture_date", "warranty_until", "ram_gb")
    empty_device = {
        "model": "ThinkPad T14", "diagonal": None, "cpu": None,
        "disk_gb": None, "manufacture_date": None, "warranty_until": None,
        "ram_gb": None,
    }
    changes = ModelService.device_changes(model, empty_device, columns)
    assert changes == {
        "diagonal": 14.0,
        "cpu": "Intel Core i7",
        "disk_gb": 512,
        "manufacture_date": "2025-06",
        "warranty_until": "2027-06-01",
    }

    manual_device = {
        "model": "ThinkPad T14", "diagonal": 14.0, "cpu": "Ручной процессор",
        "disk_gb": 256, "manufacture_date": "2024-01",
        "warranty_until": "2025-01-01", "ram_gb": 16,
    }
    assert ModelService.device_changes(model, manual_device, columns) == {}

    # Частично заполненная карточка: гарантия считается от даты устройства.
    partial = {
        "model": "ThinkPad T14", "diagonal": None, "cpu": "Свой",
        "disk_gb": None, "manufacture_date": "2024-02",
        "warranty_until": None, "ram_gb": None,
    }
    changes = ModelService.device_changes(model, partial, columns)
    assert "cpu" not in changes and "manufacture_date" not in changes
    assert changes["diagonal"] == 14.0
    assert changes["disk_gb"] == 512
    assert changes["warranty_until"] == "2026-02-01"


# --------------------------------------------------------------------------- #
#  4. Заполнение уже созданных устройств
# --------------------------------------------------------------------------- #
def test_fill_old_devices_by_models_report_history_and_audit(services, database):
    services.models.add_model(
        "Dell OptiPlex 7010", "pc", cpu="i5", disk_gb=512,
        manufacture_date="2025-12", warranty_months=12,
    )
    services.models.add_model(
        "Dell P2419H", "monitor", diagonal=23.8,
        manufacture_date="2024-03", warranty_months=36,
    )
    services.computers.create({
        "inventory_no": "PC-1", "model": "Dell OptiPlex 7010",
        "cpu": "", "disk_gb": None, "manufacture_date": "",
        "warranty_until": "",
    })
    services.computers.create({
        "inventory_no": "PC-2", "model": "Dell OptiPlex 7010",
        "cpu": "Ручной", "disk_gb": 256, "manufacture_date": "2020-01",
        "warranty_until": "2021-01-01",
    })
    services.computers.create({
        "inventory_no": "PC-3", "model": "Неизвестная модель",
    })
    services.monitors.create({
        "inventory_no": "MON-1", "model": "Dell P2419H", "diagonal": None,
        "manufacture_date": "", "warranty_until": "",
    })

    before_versions = int(database.scalar(
        "SELECT COUNT(*) FROM devices_data WHERE device_id ="
        " (SELECT device_id FROM devices WHERE inventory_no = 'PC-1')"
    ))
    before_audit = int(database.scalar(
        "SELECT COUNT(*) FROM audit_log WHERE business_key = 'PC-1'"
    ))

    report = services.models.fill_devices_from_models()
    assert report["checked"] == 4
    assert report["updated"] == 2
    assert report["errors"] == []
    assert report["fields"]["cpu"] == 1
    assert report["fields"]["disk_gb"] == 1
    assert report["fields"]["manufacture_date"] == 2
    assert report["fields"]["warranty_until"] == 2
    assert report["fields"]["diagonal"] == 1
    assert {row["inventory_no"] for row in report["rows"]} == {"PC-1", "MON-1"}

    pc1 = services.computers.get_current("PC-1")
    assert pc1["cpu"] == "i5"
    assert pc1["disk_gb"] == 512
    assert pc1["manufacture_date"] == "2025-12"
    assert pc1["warranty_until"] == "2026-12-01"
    pc2 = services.computers.get_current("PC-2")
    assert pc2["cpu"] == "Ручной"
    assert pc2["disk_gb"] == 256
    assert pc2["manufacture_date"] == "2020-01"
    assert pc2["warranty_until"] == "2021-01-01"
    assert services.computers.get_current("PC-3")["cpu"] is None
    mon1 = services.monitors.get_current("MON-1")
    assert mon1["diagonal"] == 23.8
    assert mon1["warranty_until"] == "2027-03-01"

    # История SCD2 и аудит в той же операции.
    after_versions = int(database.scalar(
        "SELECT COUNT(*) FROM devices_data WHERE device_id ="
        " (SELECT device_id FROM devices WHERE inventory_no = 'PC-1')"
    ))
    after_audit = int(database.scalar(
        "SELECT COUNT(*) FROM audit_log WHERE business_key = 'PC-1'"
    ))
    assert after_versions == before_versions + 1
    assert after_audit > before_audit
    assert database.scalar(
        "SELECT COUNT(*) FROM audit_log WHERE business_key = 'PC-1'"
        " AND action = 'UPDATE'"
    )

    # Повторный запуск ничего не меняет: заполненное не трогается.
    again = services.models.fill_devices_from_models()
    assert again["updated"] == 0
    assert again["fields"] == {}
    assert services.computers.get_current("PC-2")["cpu"] == "Ручной"


# --------------------------------------------------------------------------- #
#  5. Принтеры и картриджи в обе стороны
# --------------------------------------------------------------------------- #
def test_printer_and_cartridges_both_directions_without_duplicates(services, database):
    model_id = services.models.add_model(
        "HP LaserJet M404", "printer",
        manufacture_date="2025-01", warranty_months=12,
        cartridges=["HP 58A", "HP 58X"],
    )
    model = services.models.get_model(model_id)
    assert model["cartridges"] == ["HP 58A", "HP 58X"]

    services.printers.create({
        "inventory_no": "PRN-1", "model": "HP LaserJet M404",
    })
    linked = services.maintenance.cartridge_models("printer", "PRN-1")
    assert linked == ["HP 58A", "HP 58X"]

    # Сохранение принтера с той же моделью не создаёт дублей.
    services.printers.update("PRN-1", {"model": "HP LaserJet M404"})
    assert services.maintenance.cartridge_models("printer", "PRN-1") == [
        "HP 58A", "HP 58X"
    ]
    assert int(database.scalar(
        "SELECT COUNT(*) FROM printer_cartridges"
    )) == 2

    # Добавление совместимого картриджа модели подтягивает его принтерам.
    services.models.update_model(
        model_id, "HP LaserJet M404", "printer",
        manufacture_date="2025-01", warranty_months=12,
        cartridges=["HP 58A", "HP 58X", "HP 58Y"],
    )
    assert services.maintenance.cartridge_models("printer", "PRN-1") == [
        "HP 58A", "HP 58X", "HP 58Y"
    ]
    # Новый принтер этой модели сразу получает все совместимые картриджи.
    services.printers.create({
        "inventory_no": "PRN-2", "model": "HP LaserJet M404",
    })
    assert services.maintenance.cartridge_models("printer", "PRN-2") == [
        "HP 58A", "HP 58X", "HP 58Y"
    ]
    assert int(database.scalar(
        "SELECT COUNT(*) FROM printer_cartridges"
    )) == 6

    # Обратная сторона: картридж видит принтеры и привязывается к ним.
    cartridge = services.maintenance.add_cartridge(
        "HP 58Z", "", "Новый картридж", user="tester",
        printers=["PRN-1"],
    )
    assert cartridge
    cartridge_id = int(database.scalar(
        "SELECT cartridge_id FROM cartridges WHERE model = 'HP 58Z'"
    ))
    printers = services.maintenance.cartridge_printers(cartridge_id)
    assert {item["inventory_no"] for item in printers} == {"PRN-1"}

    services.maintenance.update_cartridge(
        cartridge_id, "HP 58Z", "", "Новый картридж",
        user="tester", printers=["PRN-1", "PRN-2"],
    )
    printers = services.maintenance.cartridge_printers(cartridge_id)
    assert {item["inventory_no"] for item in printers} == {"PRN-1", "PRN-2"}
    # Повторная привязка того же принтера не дублирует связь.
    services.maintenance.update_cartridge(
        cartridge_id, "HP 58Z", "", "Новый картридж",
        user="tester", printers=["PRN-1", "PRN-2", "PRN-1"],
    )
    count = int(database.scalar(
        "SELECT COUNT(*) FROM printer_cartridges WHERE cartridge_id = ?",
        (cartridge_id,),
    ))
    assert count == 2


def test_printer_model_cartridges_created_from_model_side(services):
    model_id = services.models.add_model(
        "Canon i-SENSYS LBP6030", "printer",
        cartridges=["Canon 725"],
    )
    services.printers.create({
        "inventory_no": "PRN-3", "model": "Canon i-SENSYS LBP6030",
    })
    assert services.models.compatible_cartridges(model_id) == ["Canon 725"]
    assert services.models.compatible_cartridges_for_model(
        "canon i-sensys lbp6030"
    ) == ["Canon 725"]
    assert services.maintenance.cartridge_models("printer", "PRN-3") == [
        "Canon 725"
    ]


# --------------------------------------------------------------------------- #
#  Права
# --------------------------------------------------------------------------- #
def test_model_rights_admin_editor_viewer(database, services):
    admin = services
    editor = AppServices(database, user="editor", role="editor")
    viewer = AppServices(database, user="viewer", role="viewer")

    model_id = admin.models.add_model("Dell Latitude 5540", "laptop", cpu="i5")
    assert admin.models.get_model(model_id)

    with pytest.raises(AccessDeniedError):
        editor.models.add_model("Запрещённая модель", "laptop")
    with pytest.raises(AccessDeniedError):
        editor.models.update_model(model_id, "Dell Latitude 5540", "laptop")
    with pytest.raises(AccessDeniedError):
        editor.models.delete_model(model_id)
    with pytest.raises(AccessDeniedError):
        editor.models.set_compatible_cartridges(model_id, [])
    with pytest.raises(AccessDeniedError):
        viewer.models.add_model("Ещё модель", "laptop")

    # Заполнение устройств доступно редактору, но не просмотру.
    admin.laptops.create({
        "inventory_no": "LT-500", "model": "Dell Latitude 5540",
    })
    with pytest.raises(AccessDeniedError):
        viewer.models.fill_devices_from_models()
    report = editor.models.fill_devices_from_models()
    assert report["updated"] == 1


# --------------------------------------------------------------------------- #
#  Миграции на копии базы
# --------------------------------------------------------------------------- #
def test_migration_v36_v37_on_copy_keeps_data_and_normalizes_mac(tmp_path):
    path = tmp_path / "old.db"
    ensure_database(path)
    database = Database(path)
    try:
        row = database.query_one(
            "SELECT id FROM attr_mac WHERE value_text = 'AA:BB:CC:DD:EE:FF'"
        )
        if row is None:
            database.execute(
                "INSERT INTO attr_mac(value_text, valid_from, valid_to,"
                " created_by, comment) VALUES (?, ?, NULL, 'tester', '')",
                ("AA:BB:CC:DD:EE:FF",
                 "2026-01-01T00:00:00.000000Z"),
            )
            normalized_id = int(database.scalar(
                "SELECT id FROM attr_mac WHERE value_text = 'AA:BB:CC:DD:EE:FF'"
            ))
        else:
            normalized_id = int(row["id"])
        database.execute(
            "INSERT INTO attr_mac(value_text, valid_from, valid_to,"
            " created_by, comment) VALUES (?, ?, NULL, 'tester', '')",
            ("aa-bb-cc-dd-ee-ff", "2026-01-01T00:00:00.000000Z"),
        )
        old_id = int(database.scalar(
            "SELECT id FROM attr_mac WHERE value_text = 'aa-bb-cc-dd-ee-ff'"
        ))
        # Принтер с «грязным» MAC, записанный до миграции.
        database.execute(
            "INSERT INTO attr_inv_no(value_text, valid_from, valid_to,"
            " created_by, comment) VALUES ('PRN-OLD',"
            " '2026-01-01T00:00:00.000000Z', NULL, 'tester', '')"
        )
        inv_id = int(database.scalar(
            "SELECT id FROM attr_inv_no WHERE value_text = 'PRN-OLD'"
        ))
        database.execute(
            "INSERT INTO devices_data(device_id, device_type,"
            " inventory_no_attr_id, mac_attr_id, status, is_draft,"
            " valid_from, created_by) VALUES (1, 'printer', ?, ?,"
            " 'active', 0, '2026-01-01T00:00:00.000000Z', 'tester')",
            (inv_id, old_id),
        )
        # Приводим базу к состоянию до 3.24.0.
        database.execute("DROP TABLE IF EXISTS device_model_cartridges")
        database.execute("DROP TABLE IF EXISTS device_models")
        database.execute("DELETE FROM schema_version WHERE version >= 36")
    finally:
        database.close()

    ensure_database(path)
    database = Database(path)
    try:
        assert database.schema_version() == SCHEMA_VERSION
        versions = {
            int(row["version"]) for row in database.query(
                "SELECT version FROM schema_version"
            )
        }
        assert {36, 37} <= versions
        tables = {
            str(row[0]) for row in database.query(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert {"device_models", "device_model_cartridges"} <= tables
        assert database.scalar(
            "SELECT value_text FROM attr_mac WHERE id = ?", (old_id,)
        ) is None or database.query_one(
            "SELECT valid_to FROM attr_mac WHERE id = ?", (old_id,)
        )["valid_to"] is not None
        assert database.scalar(
            "SELECT mac_attr_id FROM devices_data WHERE device_id = 1"
        ) == normalized_id
        assert database.scalar(
            "SELECT COUNT(*) FROM devices_data WHERE device_id = 1"
        ) == 1
    finally:
        database.close()

    copies = list(tmp_path.joinpath("backup").glob(f"old_before_v{SCHEMA_VERSION}_*.db"))
    assert copies, "перед миграцией обязательна копия базы"


def test_schema_has_new_tables_and_index(services):
    database = services.database
    assert database.schema_version() == SCHEMA_VERSION
    tables = {
        str(row[0]) for row in database.query(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert "device_models" in tables
    assert "device_model_cartridges" in tables
    indexes = {
        str(row[0]) for row in database.query(
            "SELECT name FROM sqlite_master WHERE type='index'"
        )
    }
    assert "ux_device_models_active" in indexes
