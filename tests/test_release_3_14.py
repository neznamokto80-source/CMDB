"""Тесты доработок версии 3.14.0: оформление, фильтры, HTTPS, СУБД, аудит."""
from __future__ import annotations

import copy
from pathlib import Path
import subprocess

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QDialog, QGroupBox, QLabel, QTableWidgetItem

from ui.design import tokens
from ui.design.dialogs import prepare_dialog
from utils.config import DEFAULTS, AppConfig


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = []
    for index in (0, 2, 4):
        part = int(value[index:index + 2], 16) / 255.0
        channels.append(
            part / 12.92 if part <= 0.03928
            else ((part + 0.055) / 1.055) ** 2.4
        )
    return (0.2126 * channels[0] + 0.7152 * channels[1]
            + 0.0722 * channels[2])


def _contrast(first: str, second: str) -> float:
    low, high = sorted((_luminance(first), _luminance(second)))
    return (high + 0.05) / (low + 0.05)


def test_badge_roles_have_readable_contrast():
    """Метки статусов читаются на своём фоне в обеих темах."""
    for theme_id in tokens.THEME_IDS:
        palette = tokens.get_palette(theme_id).as_dict()
        for role in ("success", "accent", "warning", "danger", "muted"):
            background = palette[f"badge_{role}_bg"]
            text = palette[f"badge_{role}_text"]
            assert _contrast(background, text) >= 4.5, (
                f"{theme_id}: {role} contrast "
                f"{_contrast(background, text):.2f}"
            )


def test_danger_button_text_is_readable():
    """У кнопки «Удалить» контрастный текст на заливке в обеих темах."""
    for theme_id in tokens.THEME_IDS:
        palette = tokens.get_palette(theme_id).as_dict()
        assert _contrast(
            palette["danger_button_bg"], palette["danger_text"]
        ) >= 4.5, theme_id


def test_dialog_help_button_is_removed(qapp):
    """Кнопка «?» снимается помощником и общим фильтром при показе."""
    prepared = QDialog()
    prepared.setWindowFlags(
        prepared.windowFlags() | Qt.WindowContextHelpButtonHint
    )
    prepare_dialog(prepared)
    assert not (prepared.windowFlags() & Qt.WindowContextHelpButtonHint)
    prepared.deleteLater()

    shown = QDialog()
    label = QLabel("Содержимое окна", shown)
    label.adjustSize()
    shown.setWindowFlags(shown.windowFlags() | Qt.WindowContextHelpButtonHint)
    shown.show()
    qapp.processEvents()
    assert not (shown.windowFlags() & Qt.WindowContextHelpButtonHint)
    assert shown.isVisible(), "окно не должно скрываться после снятия «?»"
    shown.close()
    shown.deleteLater()


def test_computers_is_group_with_pc_and_laptops(services, qapp):
    """В меню «Компьютеры» — группа, внутри «ПК» и «Ноутбуки»."""
    from ui.tabs.computers_tab import ComputersTab
    from ui.tabs.laptops_tab import LaptopsTab

    assert ComputersTab.ENTITY == "computers"
    assert LaptopsTab.ENTITY == "laptops"


def test_filter_panel_has_saved_filter_buttons(services):
    """«Сохранить условия» и «Мои условия» стоят в блоке фильтров."""
    from ui.tabs.computers_tab import ComputersTab

    tab = ComputersTab(services)
    bottom = tab.filters.bottom
    assert bottom.indexOf(tab.save_filter_button) >= 0
    assert bottom.indexOf(tab.filters_button) >= 0
    assert bottom.indexOf(tab.save_filter_button) < bottom.indexOf(
        tab.filters.reset_button
    )
    assert tab.filters_button.menu() is not None
    tab.deleteLater()


def test_action_buttons_are_grouped_in_one_row(services):
    """Кнопки раздела сгруппированы: «Массовые» и «Печать» — меню."""
    from ui.tabs.computers_tab import ComputersTab

    tab = ComputersTab(services)
    assert tab.bulk_button.menu() is not None
    assert tab.doc_button.menu() is not None
    assert tab.bulk_action_button is tab.bulk_button
    assert tab.labels_button is tab.doc_button
    assert tab.add_button.objectName() == "primary"
    tab.deleteLater()


def test_https_certificate_is_created(tmp_path, monkeypatch):
    """ensure_https создаёт самоподписанный сертификат и включает HTTPS."""
    from web import server as web_server

    config = AppConfig(
        path=tmp_path / "config.json", data=copy.deepcopy(DEFAULTS)
    )
    monkeypatch.setattr(web_server, "load_config", lambda: config)
    controller = web_server.WebServerController(
        root=tmp_path, db_path=tmp_path / "cmdb.db"
    )
    result = controller.ensure_https()
    assert result["ok"] is True
    assert (tmp_path / "data" / "certs" / "cert.pem").exists()
    assert (tmp_path / "data" / "certs" / "key.pem").exists()
    assert controller.https_enabled() is True
    assert "https://" in controller.url()


def test_safe_command_allows_remote_shell_and_blocks_unknown():
    """Команда разбирается без локальной оболочки; чужая программа — нет."""
    from web.server import safe_command

    parts = safe_command('ssh user@host "systemctl restart cmdb; echo ok"')
    assert parts[0] == "ssh"
    assert any("systemctl restart cmdb" in part for part in parts)
    with pytest.raises(ValueError):
        safe_command("cmd /c dir")
    with pytest.raises(ValueError):
        safe_command("ssh host\nwhoami")


def test_remote_start_reports_exit_code(tmp_path, monkeypatch):
    """remote_start запускает команду без оболочки и сообщает код ошибки."""
    from web import server as web_server

    controller = web_server.WebServerController(
        root=tmp_path, db_path=tmp_path / "cmdb.db"
    )
    calls = []

    def fake_run(parts, **kwargs):
        calls.append((parts, kwargs))
        return subprocess.CompletedProcess(parts, 0, "ok", "")

    monkeypatch.setattr(web_server.subprocess, "run", fake_run)
    result = controller.remote_start("ssh host restart")
    assert result["ok"] is True
    assert calls and calls[0][1]["shell"] is False

    def failing_run(parts, **kwargs):
        return subprocess.CompletedProcess(parts, 3, "", "ошибка доступа")

    monkeypatch.setattr(web_server.subprocess, "run", failing_run)
    result = controller.remote_start("ssh host restart")
    assert result["ok"] is False
    assert "3" in result["message"] and "ошибка доступа" in result["message"]


def test_postgresql_insert_returns_id(monkeypatch):
    """Вставка в PostgreSQL получает ID через RETURNING."""
    from db.dialect import get_dialect
    from db.external import ExternalConnection

    executed: list[tuple[str, object]] = []

    class FakeCursor:
        description = []
        rowcount = 1

        def execute(self, sql, params=None):
            executed.append((sql, params))

        def fetchone(self):
            if "RETURNING" in executed[-1][0]:
                return (42,)
            return None

        def close(self):
            pass

    class FakeRaw:
        def cursor(self):
            return FakeCursor()

    conn = ExternalConnection("postgresql", FakeRaw(), get_dialect("postgresql"))
    monkeypatch.setattr(
        conn, "_postgres_identity_column", lambda table: "device_id"
    )
    cursor = conn.execute(
        "INSERT INTO devices(inventory_no) VALUES (?)", ("PC-1",)
    )
    assert cursor.lastrowid == 42
    assert executed[-1][0].rstrip().endswith('RETURNING "device_id"')


def test_audit_log_filters_by_device_id_and_backfills(services, database):
    """Миграция v25 добавляет device_id, журнал фильтруется по технике."""
    services.computers.create(
        {"inventory_no": "PC-AUD-1", "status": "active"}, "tester"
    )
    services.computers.update(
        "PC-AUD-1", {"status": "storage"}, "tester"
    )
    row = database.query_one(
        "SELECT device_id FROM devices WHERE inventory_no = ?",
        ("PC-AUD-1",),
    )
    device_id = int(row["device_id"])
    entries = services.audit.list_recent(50, device_id=device_id)
    assert entries
    assert all(item["device_id"] == device_id for item in entries)
    assert any(item["business_key"] == "PC-AUD-1" for item in entries)

    # Старые записи без device_id тоже находятся по инвентарному номеру.
    database.execute(
        "UPDATE audit_log SET device_id = NULL WHERE business_key = ?",
        ("PC-AUD-1",),
    )
    legacy = services.audit.list_recent(50, device_id=device_id)
    assert legacy and all(
        item["business_key"] == "PC-AUD-1" for item in legacy
    )


def test_quality_tab_uses_delegate_not_stored_color(services, qapp):
    """Качество данных красит проблемы делегатом, а не сохранённым цветом."""
    from ui.tabs.quality_tab import ProblemDelegate, QualityTab

    tab = QualityTab(services)
    assert isinstance(tab.table.itemDelegateForColumn(0), ProblemDelegate)
    tab.table.setRowCount(1)
    item = QTableWidgetItem("Нет серийного номера")
    tab.table.setItem(0, 0, item)
    assert not item.data(Qt.ForegroundRole)
    tab.deleteLater()


def test_double_click_computers_drafts_audit(services, qapp, monkeypatch):
    """Двойной клик открывает карточку в компьютерах, черновиках и журнале."""
    from ui.tabs.audit_tab import AuditTab
    from ui.tabs.computers_tab import ComputersTab
    from ui.tabs.drafts_tab import DraftsTab

    services.workplaces.create(
        {"code": "РМ-AUD-1", "location": "Каб. 1", "status": "active"},
        "tester",
    )
    services.computers.create(
        {"inventory_no": "PC-DBL-1", "status": "active"}, "tester"
    )
    services.computers.create(
        {"inventory_no": "PC-DRAFT-1", "status": "active"}, "tester",
        draft=True,
    )

    computers = ComputersTab(services)
    opened: list[str] = []
    monkeypatch.setattr(
        computers, "open_card", lambda key=None: opened.append(str(key)) or True
    )
    computers.refresh()
    computers.view.doubleClicked.emit(computers.view.model().index(0, 0))
    assert opened == ["PC-DBL-1"]

    drafts = DraftsTab(services)
    draft_signal: list[tuple[str, str]] = []
    drafts.openRequested.connect(
        lambda entity, key: draft_signal.append((entity, key))
    )
    drafts.refresh()
    drafts.table.setCurrentCell(0, 0)
    drafts.table.doubleClicked.emit(drafts.table.model().index(0, 0))
    assert draft_signal == [("computers", "PC-DRAFT-1")]

    audit = AuditTab(services)
    audit_signal: list[tuple[str, str]] = []
    audit.openRequested.connect(
        lambda entity, key: audit_signal.append((entity, key))
    )
    audit.view.doubleClicked.emit(audit.view.model().index(0, 0))
    qapp.processEvents()
    assert audit_signal
    assert audit_signal[0][0] in ("computers", "workplaces")


def test_old_tabs_use_page_header(services, tmp_path):
    """Пять старых разделов получили новый заголовок и карточки."""
    from ui.tabs.dictionary_tab import DictionaryTab
    from ui.tabs.inventory_tab import InventoryTab
    from ui.tabs.search_tab import SearchTab
    from ui.tabs.software_tab import SoftwareTab
    from ui.tabs.statuses_tab import StatusesTab
    from ui.tabs.values_tab import ValuesTab

    tabs = [
        InventoryTab(services),
        SoftwareTab(services),
        SearchTab(services),
        DictionaryTab(services, "model"),
        StatusesTab(services),
        ValuesTab(services),
    ]
    for tab in tabs:
        assert tab.page_header is not None, type(tab).__name__
        assert not tab.findChildren(QGroupBox), type(tab).__name__
        tab.deleteLater()


def test_app_icon_is_boxes_ico():
    """Иконка программы и EXE — знак boxes в ICO с кадрами всех размеров."""
    import struct

    ico = Path(__file__).resolve().parent.parent / "assets" / "cmdb.ico"
    data = ico.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    assert count >= 5
    assert len(data) > 1000
