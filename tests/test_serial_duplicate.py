from __future__ import annotations

import pytest

from db.connection import Database, ensure_database
from services import AppServices


@pytest.fixture()
def services(tmp_path):
    path = tmp_path / "t.db"
    ensure_database(path)
    db = Database(path)
    yield AppServices(db, user="tester", lenient_codes=False)
    db.close()


def test_duplicate_serial_is_rejected(services):
    services.computers.create(
        {"inventory_no": "PC-1", "serial_no": "SN-1", "status": "active"},
        "tester",
    )
    with pytest.raises(Exception):
        services.computers.create(
            {"inventory_no": "PC-2", "serial_no": "SN-1", "status": "active"},
            "tester",
        )


def test_duplicate_serial_case_insensitive(services):
    services.computers.create(
        {"inventory_no": "PC-1", "serial_no": "AbC", "status": "active"},
        "tester",
    )
    with pytest.raises(Exception):
        services.computers.create(
            {"inventory_no": "PC-2", "serial_no": "  abc  ", "status": "active"},
            "tester",
        )
