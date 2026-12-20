"""Тесты распознавания файла сканера в ImportDialog."""
from __future__ import annotations

import csv
from pathlib import Path

from ui.dialogs.import_dialog import ImportDialog


SCANNER_HEADERS = [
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
]


def _make_scan_csv(tmp_path: Path, rows: list[list[str]]) -> Path:
    path = tmp_path / "scan.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(SCANNER_HEADERS)
        writer.writerows(rows)
    return path


def test_scanner_file_is_recognized_and_previewed(qapp, services, tmp_path):
    services.computers.create(
        {
            "inventory_no": "PC-0001",
            "serial_no": "SN1",
            "owner": "Old",
            "cabinet": "100",
            "os": "win",
            "ip": "1.1.1.1",
            "name": "oldhost",
        },
        "tester",
    )
    path = _make_scan_csv(
        tmp_path,
        [
            ["19.12.2026", "17:44:37", "SN1", "SN1", "PC-0001", "New", "215", "linux", "12.15.16.17", "newhost"],
            ["19.12.2026", "17:45:00", "X", "X", "PC-9999", "Nobody", "1", "linux", "2.2.2.2", "ghost"],
        ],
    )

    dialog = ImportDialog(services, entity=None)
    dialog.path = path
    from utils.importer import read_sheets

    dialog.sheets = read_sheets(path)
    dialog.sheet_combo.clear()
    for index, (title, rows) in enumerate(dialog.sheets):
        dialog.sheet_combo.addItem(f"{title} ({max(0, len(rows) - 1)} строк)", index)
    dialog.sheet_combo.setCurrentIndex(0)
    dialog._reload()

    assert dialog.scanner_mode is True
    assert len(dialog.rows) == 2
    assert dialog.rows[0].ok is True
    assert dialog.rows[0].entity == "computers"
    assert "owner" in dialog.rows[0].changes
    assert dialog.rows[1].ok is False
    assert dialog.rows[1].errors
