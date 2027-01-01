"""Поступления, остатки, замены и права движения картриджей."""
from __future__ import annotations

import secrets
import sqlite3

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from db.connection import Database, ensure_database
from db.migrations import SCHEMA_VERSION, apply_migrations
from services import AppServices
from services.auth_service import AuthService
from ui.tabs.cartridge_movement_tab import CartridgeMovementTab
from utils.errors import AccessDeniedError, ValidationError
from web.main import create_app
from web.security import WebSettings


def _cartridge_printer(services):
    """Создаёт принтер и привязывает к нему одну совместимую модель."""
    services.printers.create({
        "inventory_no": "PR-MOVE-1", "model": "HP LaserJet",
    })
    cartridge_id = services.maintenance.add_cartridge(
        "CF-MOVE-1", printers=["PR-MOVE-1"], user=services.user,
    )
    return int(cartridge_id)


def test_receipt_replacement_stock_and_audit(services, database):
    cartridge_id = _cartridge_printer(services)
    movement = services.cartridge_movement

    receipt_id = movement.receive(
        cartridge_id, 2, "2027-01-02", "Иванов И.И.",
        "Накладная 12", "Поставка в отдел",
    )
    first = movement.replace(
        int(database.scalar(
            "SELECT device_id FROM devices WHERE inventory_no = ?",
            ("PR-MOVE-1",),
        )),
        cartridge_id, "2027-01-03", "Петров П.П.", "Плановая замена",
    )

    assert receipt_id > 0
    assert first == {
        "replacement_id": first["replacement_id"],
        "stock_before": 2,
        "stock_after": 1,
        "low_stock": False,
    }
    stock = movement.stock()[0]
    assert (stock["total_received"], stock["total_replaced"],
            stock["stock_on_hand"]) == (2, 1, 1)
    assert movement.receipts()[0]["received_by"] == "Иванов И.И."
    replacement = movement.replacements()[0]
    assert replacement["printer_inventory_no"] == "PR-MOVE-1"
    assert replacement["replaced_by"] == "Петров П.П."

    audit = database.query(
        "SELECT table_name, action, changed_by, device_id FROM audit_log"
        " WHERE table_name IN ('cartridge_receipts', 'cartridge_replacements')"
        " ORDER BY id"
    )
    assert [row["table_name"] for row in audit] == [
        "cartridge_receipts", "cartridge_replacements",
    ]
    assert all(row["action"] == "INSERT" for row in audit)
    assert all(row["changed_by"] == services.user for row in audit)
    assert audit[1]["device_id"] == int(replacement["device_id"])


def test_zero_stock_replacement_is_recorded_and_warns(services, database):
    cartridge_id = _cartridge_printer(services)
    device_id = int(database.scalar(
        "SELECT device_id FROM devices WHERE inventory_no = ?",
        ("PR-MOVE-1",),
    ))

    result = services.cartridge_movement.replace(
        device_id, cartridge_id, "2027-01-03", "Петров П.П.",
    )

    assert result["low_stock"] is True
    assert result["stock_before"] == 0
    assert result["stock_after"] == -1
    assert services.cartridge_movement.stock()[0]["stock_on_hand"] == -1
    assert len(services.cartridge_movement.replacements()) == 1


@pytest.mark.parametrize(
    "quantity,received_at,received_by",
    [
        (0, "2027-01-02", "Иванов"),
        (-1, "2027-01-02", "Иванов"),
        (1, "02.01.2027", "Иванов"),
        (1, "2027-01-02", " "),
    ],
)
def test_invalid_receipt_is_rejected_without_writing(
    services, database, quantity, received_at, received_by,
):
    cartridge_id = _cartridge_printer(services)

    with pytest.raises(ValidationError):
        services.cartridge_movement.receive(
            cartridge_id, quantity, received_at, received_by,
        )

    assert database.scalar("SELECT COUNT(*) FROM cartridge_receipts") == 0
    assert database.scalar(
        "SELECT COUNT(*) FROM audit_log WHERE table_name = 'cartridge_receipts'"
    ) == 0


def test_incompatible_or_missing_printer_is_rejected(services, database):
    cartridge_id = _cartridge_printer(services)
    services.printers.create({
        "inventory_no": "PR-MOVE-2", "model": "Canon",
    })
    other_device = int(database.scalar(
        "SELECT device_id FROM devices WHERE inventory_no = ?",
        ("PR-MOVE-2",),
    ))

    with pytest.raises(ValidationError, match="не совместима"):
        services.cartridge_movement.replace(
            other_device, cartridge_id, "2027-01-03", "Петров",
        )
    with pytest.raises(ValidationError, match="не найден"):
        services.cartridge_movement.replace(
            999999, cartridge_id, "2027-01-03", "Петров",
        )
    assert database.scalar("SELECT COUNT(*) FROM cartridge_replacements") == 0


def test_viewer_can_read_but_cannot_add_movements(database):
    admin = AppServices(database, user="admin", role="admin")
    cartridge_id = _cartridge_printer(admin)
    viewer = AppServices(database, user="viewer", role="viewer")
    assert viewer.cartridge_movement.stock()[0]["cartridge_id"] == cartridge_id

    with pytest.raises(AccessDeniedError):
        viewer.cartridge_movement.receive(
            cartridge_id, 1, "2027-01-02", "Viewer",
        )
    with pytest.raises(AccessDeniedError):
        viewer.cartridge_movement.replace(
            int(database.scalar(
                "SELECT device_id FROM devices WHERE inventory_no = ?",
                ("PR-MOVE-1",),
            )),
            cartridge_id, "2027-01-03", "Viewer",
        )


def test_movement_tab_hides_write_forms_for_viewer(qapp, database):
    editor = AppServices(database, user="editor", role="editor")
    editor_tab = CartridgeMovementTab(editor)
    assert not editor_tab.receipt_group.isHidden()
    assert not editor_tab.replacement_group.isHidden()

    viewer = AppServices(database, user="viewer", role="viewer")
    viewer_tab = CartridgeMovementTab(viewer)
    assert viewer_tab.receipt_group.isHidden()
    assert viewer_tab.replacement_group.isHidden()
    assert viewer_tab.tables.count() == 3


def test_web_menu_cartridge_movements_has_its_own_icon():
    from web import ui

    icon_name = ui._LINK_ICONS["/cartridge-movements"]
    assert icon_name != "overview"
    assert icon_name in ui._ICON_PATHS
    link = ui._menu_link(
        "/cartridge-movements", "Движение картриджей", "/cartridge-movements"
    )
    assert ui.icon(icon_name) in link
    assert ui.icon("overview") not in link


def test_schema_v41_migration_has_a_pre_migration_backup(tmp_path):
    path = tmp_path / "old.db"
    assert ensure_database(path) is True
    conn = sqlite3.connect(path)
    try:
        conn.execute("DELETE FROM schema_version WHERE version > 39")
        conn.commit()
    finally:
        conn.close()

    assert ensure_database(path) is False
    check = Database(path)
    try:
        assert check.schema_version() == SCHEMA_VERSION == 41
        assert check.scalar("SELECT COUNT(*) FROM cartridge_receipts") == 0
        assert check.scalar("SELECT COUNT(*) FROM cartridge_replacements") == 0
    finally:
        check.close()
    backups = list((tmp_path / "backup").glob("old_before_v41_*.db"))
    assert len(backups) == 1


def test_v41_migration_adds_cartridge_history_tables():
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        conn.execute("INSERT INTO schema_version(version) VALUES (40)")

        assert apply_migrations(conn) == [41]
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name IN ('cartridge_receipts', 'cartridge_replacements')"
            )
        }
        assert tables == {"cartridge_receipts", "cartridge_replacements"}
        assert conn.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()[0] == SCHEMA_VERSION == 41
    finally:
        conn.close()


def test_v40_database_upgrades_to_v41_and_repeats_safely(tmp_path):
    """Реальная база v40 без новых таблиц и представления обновляется до v41."""
    path = tmp_path / "v40.db"
    assert ensure_database(path) is True
    seed = Database(path)
    try:
        services = AppServices(seed, user="tester", role="admin")
        services.users.create({"login": "ivanov", "fio": "Иванов Иван",
                               "status": "active"})
        services.printers.create({"inventory_no": "PRN-0001",
                                  "model": "HP LaserJet"})
        seed.execute(
            "CREATE TABLE tickets_data (row_id INTEGER PRIMARY KEY,"
            " ticket_number TEXT, requester_user_id INTEGER)"
        )
        seed.execute("INSERT INTO tickets_data VALUES (1, 'HD-00001', 1)")
    finally:
        seed.close()

    # Приводим схему к настоящей v40: убираем объекты v41 и его версию.
    conn = sqlite3.connect(path)
    try:
        conn.execute("DROP VIEW IF EXISTS v_cartridge_stock")
        conn.execute("DROP TABLE IF EXISTS cartridge_receipts")
        conn.execute("DROP TABLE IF EXISTS cartridge_replacements")
        conn.execute("DELETE FROM schema_version WHERE version > 40")
        conn.execute(
            "DELETE FROM schema_docs WHERE object_name IN"
            " ('cartridge_receipts', 'cartridge_replacements',"
            " 'v_cartridge_stock')"
        )
        conn.commit()
        assert conn.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()[0] == 40
    finally:
        conn.close()

    def snapshot() -> dict:
        con = sqlite3.connect(path)
        try:
            return {
                "users": con.execute(
                    "SELECT login, fio FROM users WHERE valid_to IS NULL"
                    " ORDER BY login"
                ).fetchall(),
                "printers": con.execute(
                    "SELECT inventory_no, model FROM devices"
                    " WHERE device_type = 'printer' AND valid_to IS NULL"
                    " ORDER BY inventory_no"
                ).fetchall(),
                "cartridges": con.execute(
                    "SELECT cartridge_id, model FROM cartridges"
                    " ORDER BY cartridge_id"
                ).fetchall(),
                "archive": con.execute(
                    "SELECT * FROM tickets_data ORDER BY row_id"
                ).fetchall(),
            }
        finally:
            con.close()

    before = snapshot()
    assert before["users"] == [("ivanov", "Иванов Иван")]
    assert before["printers"] == [("PRN-0001", "HP LaserJet")]
    assert before["archive"] == [(1, "HD-00001", 1)]

    assert ensure_database(path) is False
    check = Database(path)
    try:
        assert check.schema_version() == SCHEMA_VERSION == 41
        objects = {
            row[0] for row in check.query(
                "SELECT name FROM sqlite_master"
                " WHERE type IN ('table', 'view', 'index')"
            )
        }
        assert {"cartridge_receipts", "cartridge_replacements",
                "v_cartridge_stock"} <= objects
        assert {
            "ix_cartridge_receipts_model_date",
            "ix_cartridge_replacements_model_date",
            "ix_cartridge_replacements_device_date",
        } <= objects
        assert check.scalar("SELECT COUNT(*) FROM cartridge_receipts") == 0
        assert check.scalar("SELECT COUNT(*) FROM cartridge_replacements") == 0
        assert check.scalar("PRAGMA integrity_check") == "ok"
        docs = {
            row["object_name"] for row in check.query(
                "SELECT DISTINCT object_name FROM schema_docs"
                " WHERE object_name IN ('cartridge_receipts',"
                " 'cartridge_replacements', 'v_cartridge_stock')"
            )
        }
        assert docs == {"cartridge_receipts", "cartridge_replacements",
                        "v_cartridge_stock"}
    finally:
        check.close()
    assert snapshot() == before
    backups = list((tmp_path / "backup").glob("v40_before_v41_*.db"))
    assert len(backups) == 1

    # Повторный запуск не меняет данные и не создаёт вторую копию.
    assert ensure_database(path) is False
    assert snapshot() == before
    assert len(list((tmp_path / "backup").glob("v40_before_v41_*.db"))) == 1
    repeat = Database(path)
    try:
        assert repeat.schema_version() == 41
        assert apply_migrations(repeat.connection()) == []
        assert repeat.scalar("PRAGMA integrity_check") == "ok"
    finally:
        repeat.close()


def _web_login(client, login: str, password: str) -> str:
    response = client.post("/login", data={"login": login, "password": password})
    assert response.status_code == 303
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
        " ORDER BY created_at DESC LIMIT 1"
    )
    return str(rows[0][0])


def test_web_movement_editor_write_viewer_read_only_and_requester_denied(
    tmp_path, monkeypatch,
):
    monkeypatch.setenv("CMDB_PORTAL_ENABLED", "1")
    app = create_app(
        str(tmp_path / "web.db"),
        settings=WebSettings(secret=secrets.token_urlsafe(32), password_iterations=1000),
    )
    editor_password = "Ed-" + secrets.token_hex(8) + "!aA1"
    viewer_password = "Vi-" + secrets.token_hex(8) + "!aA1"
    auth = AuthService(app.state.database, iterations=1000)
    auth.add("editor_move", editor_password, "editor")
    auth.add("viewer_move", viewer_password, "viewer")
    with pytest.raises(ValidationError):
        auth.add("requester_move", "Rq-" + secrets.token_hex(8) + "!aA1",
                 "requester")
    assert auth.row_of("requester_move") is None

    seed = AppServices(app.state.database, user="admin", role="admin")
    cartridge_id = _cartridge_printer(seed)

    with TestClient(app, base_url="https://testserver", follow_redirects=False) as client:
        editor_token = _web_login(client, "editor_move", editor_password)
        page = client.get("/cartridge-movements")
        assert page.status_code == 200
        assert "Записать приход" in page.text
        response = client.post(
            "/cartridge-movements/receipts",
            data={
                "cartridge_id": str(cartridge_id), "quantity": "2",
                "received_at": "2027-01-02", "received_by": "Иванов",
                "basis": "Накладная", "comment": "",
            },
            headers={"x-csrf-token": editor_token},
        )
        assert response.status_code == 303

        viewer_client = TestClient(
            app, base_url="https://testserver", follow_redirects=False
        )
        viewer_token = _web_login(viewer_client, "viewer_move", viewer_password)
        viewer_page = viewer_client.get("/cartridge-movements")
        assert viewer_page.status_code == 200
        assert "Иванов" in viewer_page.text
        assert "Записать приход" not in viewer_page.text
        denied = viewer_client.post(
            "/cartridge-movements/receipts",
            data={
                "cartridge_id": str(cartridge_id), "quantity": "1",
                "received_at": "2027-01-03", "received_by": "Viewer",
            },
            headers={"x-csrf-token": viewer_token},
        )
        assert denied.status_code == 403

    assert app.state.database.scalar("SELECT COUNT(*) FROM cartridge_receipts") == 1
    assert app.state.database.scalar("SELECT COUNT(*) FROM cartridge_replacements") == 0
