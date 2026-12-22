"""Тесты отображения журнала истории (3.22.0)."""
from __future__ import annotations


def test_audit_summary_formats_empty_values(services, qapp):
    from ui.tabs.audit_tab import AuditTab

    services.workplaces.create(
        {"code": "RM-HIST-1", "location": "", "status": "active"}, "tester"
    )
    services.workplaces.update("RM-HIST-1", {"location": "Каб. 1"}, "tester")

    tab = AuditTab(services)
    tab.refresh()
    summaries = [row.get("summary", "") for row in tab.model.rows]
    assert any("location: — → Каб. 1" in text for text in summaries)
    assert tab.view.objectName() == "history_view"
    tab.deleteLater()


def test_audit_summary_groups_fields_in_one_record(services, qapp):
    from ui.tabs.audit_tab import AuditTab

    services.computers.create(
        {"inventory_no": "PC-HIST-1", "status": "active", "cabinet": "Каб. 1"}, "tester"
    )
    services.computers.update(
        "PC-HIST-1", {"cabinet": "Каб. 2", "model": "Dell"}, "tester"
    )

    tab = AuditTab(services)
    tab.refresh()
    summaries = [row.get("summary", "") for row in tab.model.rows]
    grouped = [text for text in summaries if "cabinet:" in text and "model:" in text]
    assert grouped, summaries
    assert all("\n" in text for text in grouped)
    tab.deleteLater()
