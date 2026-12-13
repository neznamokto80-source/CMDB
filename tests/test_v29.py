"""Тесты 2.9.0: одна таблица devices для всей техники."""
from __future__ import annotations


def _tables(database) -> set[str]:
    """Имена таблиц базы."""
    return {
        str(row[0])
        for row in database.query("SELECT name FROM sqlite_master WHERE type='table'")
    }


def test_devices_is_one_table(database):
    """Все виды техники лежат в одной таблице, отдельных таблиц нет."""
    tables = _tables(database)
    assert "devices" in tables
    for name in ("computers", "laptops", "printers", "monitors", "phones"):
        assert name not in tables, f"таблица {name} больше не нужна"
    columns = {
        str(row[1])
        for row in database.query("PRAGMA table_info(devices)")
    }
    assert "device_type" in columns
    for column in ("inventory_no", "model", "ip", "diagonal", "imei"):
        assert column in columns


def test_each_type_is_written_to_devices(services):
    """Создание техники любого вида попадает в devices со своим видом."""
    db = services.database
    services.computers.create({"inventory_no": "INV-PC-9001", "model": "Dell"}, "tester")
    services.printers.create(
        {"inventory_no": "INV-PR-9001", "model": "HP", "ip": "10.0.0.5"}, "tester"
    )
    services.phones.create({"inventory_no": "INV-PH-9001", "imei": "123456789012345"}, "tester")

    rows = db.query(
        "SELECT device_type, inventory_no FROM devices"
        " WHERE inventory_no LIKE 'INV-%-9001' ORDER BY inventory_no"
    )
    assert [(str(row["device_type"]), str(row["inventory_no"])) for row in rows] == [
        ("pc", "INV-PC-9001"),
        ("phone", "INV-PH-9001"),
        ("printer", "INV-PR-9001"),
    ]


def test_lists_do_not_mix_types(services):
    """Список компьютеров не показывает принтер и наоборот."""
    services.computers.create({"inventory_no": "INV-PC-9002"}, "tester")
    services.printers.create({"inventory_no": "INV-PR-9002"}, "tester")

    computers = [item["inventory_no"] for item in services.computers.list_current()]
    printers = [item["inventory_no"] for item in services.printers.list_current()]
    assert "INV-PC-9002" in computers
    assert "INV-PR-9002" not in computers
    assert "INV-PR-9002" in printers
    assert "INV-PC-9002" not in printers
    assert services.computers.count_current() == 1
    assert services.printers.count_current() == 1


def test_history_and_delete_work_by_type(services):
    """История и удаление видят только свою запись в общей таблице."""
    services.computers.create({"inventory_no": "INV-PC-9003", "model": "Dell"}, "tester")
    services.computers.update("INV-PC-9003", {"model": "HP"}, "tester")
    services.printers.create({"inventory_no": "INV-PR-9003"}, "tester")

    history = services.computers.get_history("INV-PC-9003")
    assert len(history) == 2

    services.computers.soft_delete("INV-PC-9003", "tester")
    assert services.computers.get_current("INV-PC-9003") is None
    assert services.printers.get_current("INV-PR-9003") is not None
