"""Тесты памяти фильтров: условия хранятся в базе по разделу и логину."""
from __future__ import annotations

from repositories.filter_state import FilterStateRepository
from services import AppServices
from ui.tabs.computers_tab import ComputersTab


def test_repository_saves_and_clears(database):
    """Условия записываются в таблицу и стираются."""
    repo = FilterStateRepository(database)
    repo.save("computers", "tester", {"status": "active", "ram_gb": "16"})
    assert repo.get("computers", "tester") == {"status": "active",
                                               "ram_gb": "16"}
    repo.save("computers", "tester", {})
    assert repo.get("computers", "tester") == {}


def test_tab_remembers_filters(qapp, database):
    """Вкладка запоминает условия и возвращает их при следующем открытии."""
    services = AppServices(database, user="tester", table_limit=50)
    services.computers.create({"inventory_no": "INV-M1", "ram_gb": 8})
    services.computers.create({"inventory_no": "INV-M2", "ram_gb": 32})

    tab = ComputersTab(services, None)
    tab.filters.set_collapsed(False)
    tab.filters.set_values({"ram_gb": "16"})

    saved = FilterStateRepository(database).get("computers", "tester")
    assert saved == {"ram_gb": "16"}

    again = ComputersTab(services, None)
    assert again.filters.values() == {"ram_gb": "16"}
    assert again.proxy.rowCount() == 0

    again.filters.reset()
    assert FilterStateRepository(database).get("computers", "tester") == {}
