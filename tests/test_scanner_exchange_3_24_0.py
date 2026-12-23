"""Тесты двустороннего обмена с Android-сканером (.cmdb.json)."""

from pathlib import Path

import pytest

from utils.scanner_exchange import FORMAT_NAME, FORMAT_VERSION


def _one_device(services):
    services.computers.create(
        {
            "inventory_no": "PC-1",
            "serial_no": "SN-1",
            "os": "Windows",
            "mac": "aa-bb-cc-dd-ee-ff",
            "manufacture_date": "2025-12",
        }
    )
    data = services.scanner_exchange.export()
    assert len(data["devices"]) == 1
    return data, data["devices"][0]


def test_scanner_exchange_export_format_and_file(services, tmp_path):
    data, dev = _one_device(services)
    assert data["format"] == FORMAT_NAME
    assert data["version"] == FORMAT_VERSION
    assert "exported_at" in data
    assert dev["inventory_no"] == "PC-1"
    assert dev["serial_no"] == "SN-1"
    assert dev["mac"] == "AA:BB:CC:DD:EE:FF"
    assert dev["manufacture_date"] == "2025-12"
    assert dev["id"] is not None
    assert dev["valid_from"] is not None
    assert "users" in data["dictionaries"]
    assert "rooms" in data["dictionaries"]
    assert "departments" in data["dictionaries"]
    assert "models" in data["dictionaries"]

    path = tmp_path / "out.cmdb.json"
    result = services.scanner_exchange.export(path)
    assert Path(result["path"]).exists()
    assert result["devices"] == 1


def test_scanner_exchange_import_updates_by_id(services):
    data, dev = _one_device(services)
    dev["os"] = "Linux"
    result = services.scanner_exchange.import_data(data)
    assert result["updated"] == 1
    assert result["created"] == 0
    assert services.computers.get_current("PC-1")["os"] == "Linux"


def test_scanner_exchange_import_updates_by_serial_without_id(services):
    data, dev = _one_device(services)
    dev.pop("id", None)
    dev["os"] = "Linux"
    result = services.scanner_exchange.import_data(data)
    assert result["updated"] == 1
    assert services.computers.get_current("PC-1")["os"] == "Linux"


def test_scanner_exchange_import_adds_new_device(services):
    data, dev = _one_device(services)
    new_dev = dict(dev)
    new_dev["id"] = None
    new_dev["inventory_no"] = "PC-2"
    new_dev["serial_no"] = "SN-2"
    new_dev["os"] = "Windows 11"
    data["devices"] = [new_dev]
    result = services.scanner_exchange.import_data(data)
    assert result["created"] == 1
    assert services.computers.get_current("PC-2") is not None
    assert services.computers.get_current("PC-2")["os"] == "Windows 11"


def test_scanner_exchange_import_no_duplicates(services):
    data, dev = _one_device(services)
    new_dev = dict(dev)
    new_dev["id"] = None
    new_dev["inventory_no"] = "PC-2"
    new_dev["serial_no"] = "SN-2"
    data["devices"] = [new_dev]

    first = services.scanner_exchange.import_data(data)
    assert first["created"] == 1

    second = services.scanner_exchange.import_data(data)
    assert second["created"] == 0
    assert second["unchanged"] == 1
    assert len(services.computers.list_current()) == 2


def test_scanner_exchange_import_conflict_detected(services):
    data, dev = _one_device(services)
    # Меняем запись в CMDB после выгрузки.
    services.computers.update("PC-1", {"os": "Windows 10"})
    # И меняем ту же запись в импортируемом файле.
    dev["os"] = "Linux"
    result = services.scanner_exchange.import_data(data)
    assert result["updated"] == 0
    assert len(result["conflicts"]) == 1
    conflict = result["conflicts"][0]
    assert conflict["inventory_no"] == "PC-1"
    assert "os" in conflict["fields"]
    assert conflict["ours"]["os"] == "Windows 10"
    assert conflict["theirs"]["os"] == "Linux"
    # По умолчанию ничего не затёрто.
    assert services.computers.get_current("PC-1")["os"] == "Windows 10"


def test_scanner_exchange_import_conflict_resolution_theirs(services):
    data, dev = _one_device(services)
    services.computers.update("PC-1", {"os": "Windows 10"})
    dev["os"] = "Linux"
    first = services.scanner_exchange.import_data(data)
    assert first["conflicts"]

    resolved = services.scanner_exchange.import_data(
        data, resolutions={"PC-1": "theirs"}
    )
    assert resolved["updated"] == 1
    assert services.computers.get_current("PC-1")["os"] == "Linux"


def test_scanner_exchange_import_conflict_resolution_ours(services):
    data, dev = _one_device(services)
    services.computers.update("PC-1", {"os": "Windows 10"})
    dev["os"] = "Linux"
    resolved = services.scanner_exchange.import_data(
        data, resolutions={"PC-1": "ours"}
    )
    assert resolved["updated"] == 0
    assert services.computers.get_current("PC-1")["os"] == "Windows 10"


def test_scanner_exchange_empty_values_do_not_overwrite(services):
    data, dev = _one_device(services)
    # Пустое значение в файле не должно затереть заполненное поле.
    dev["os"] = ""
    dev["ip"] = "10.0.0.5"
    result = services.scanner_exchange.import_data(data)
    assert result["updated"] == 1
    current = services.computers.get_current("PC-1")
    assert current["os"] == "Windows"
    assert current["ip"] == "10.0.0.5"


def test_scanner_exchange_import_from_file(services, tmp_path):
    data, dev = _one_device(services)
    dev["os"] = "Linux"
    path = tmp_path / "in.cmdb.json"
    path.write_text(
        __import__("json").dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    result = services.scanner_exchange.import_from_file(path)
    assert result["updated"] == 1
    assert services.computers.get_current("PC-1")["os"] == "Linux"
