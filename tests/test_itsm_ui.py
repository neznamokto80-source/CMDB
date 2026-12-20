"""Тесты виджетов ITSM: вкладки карточки, список тикетов, карточка тикета."""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt5")


def test_tickets_tab_and_ticket_dialog(qapp, services):
    from ui.dialogs.ticket_dialog import TicketDialog
    from ui.tabs.tickets_tab import TicketsTab

    ticket = services.itsm.create_ticket("incident", "Проверка UI",
                                          priority="medium")
    tab = TicketsTab(services, None, None)
    try:
        assert tab.table.rowCount() == 1
        dialog = TicketDialog(services, ticket["ticket_number"], None)
        try:
            titles = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
            for expected in ("Реквизиты", "Связанные КЕ", "Ход работ",
                             "Вложения", "История версий", "Цепочка связей"):
                assert expected in titles
        finally:
            dialog.deleteLater()
    finally:
        tab.deleteLater()


def test_card_dialog_has_relations_and_tickets(qapp, services):
    from ui.dialogs.card_dialog import CardDialog

    services.computers.create({"inventory_no": "PC-UI-1", "model": "Test"})
    dialog = CardDialog(services, "computers", "PC-UI-1", None)
    try:
        titles = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
        assert "Связанные КЕ" in titles
        assert "Обращения и изменения" in titles
    finally:
        dialog.deleteLater()
