"""Тесты 3.0: копия перед миграцией, вход по паролю, вложения, лицензии.

Проверяются пункты плана: копия БД до обновления схемы, защита от
одновременной правки, напоминания, отчёт «движение техники», вход по
логину и паролю, вложения, групповые операции и учёт лицензий.
"""
from __future__ import annotations

import secrets
from datetime import date, timedelta

import pytest

from db.connection import Database, ensure_database
from db.migrations import SCHEMA_VERSION
from services import AppServices
from services.auth_service import DEFAULT_ADMIN_LOGIN
from utils.errors import ConflictError, StaleVersionError


# --------------------------------------------------------------------- #
#  1. Копия БД перед миграцией
# --------------------------------------------------------------------- #
def test_backup_is_made_before_migration(tmp_path):
    """Перед обновлением схемы рядом с БД появляется копия."""
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    # Откатываем номер версии: следующий запуск применит миграцию заново.
    db.execute("DELETE FROM schema_version WHERE version = ?", (SCHEMA_VERSION,))
    db.close()

    ensure_database(path)

    copies = sorted((tmp_path / "backup").glob("cmdb_before_v*.db"))
    assert copies, "копия перед миграцией не создана"
    assert copies[0].stat().st_size > 0


def test_no_backup_for_new_database(tmp_path):
    """Новую базу копировать не нужно: копировать нечего."""
    path = tmp_path / "fresh.db"
    ensure_database(path)
    assert not (tmp_path / "backup").exists()


# --------------------------------------------------------------------- #
#  3. Защита от одновременной правки
# --------------------------------------------------------------------- #
def test_stale_version_is_rejected(services):
    """Вторая правка из устаревшей формы не затирает первую."""
    services.computers.create({"inventory_no": "INV-STALE-1", "model": "Dell"})
    opened = services.computers.get_current("INV-STALE-1")
    version = str(opened["valid_from"])

    services.computers.update("INV-STALE-1", {"model": "HP"})

    with pytest.raises(StaleVersionError):
        services.computers.update(
            "INV-STALE-1", {"model": "Lenovo"}, expected_valid_from=version
        )
    assert services.computers.get_current("INV-STALE-1")["model"] == "HP"


def test_fresh_version_is_saved(services):
    """С версией, которую открыл пользователь, правка проходит."""
    services.computers.create({"inventory_no": "INV-STALE-2", "model": "Dell"})
    version = str(services.computers.get_current("INV-STALE-2")["valid_from"])
    services.computers.update(
        "INV-STALE-2", {"model": "HP"}, expected_valid_from=version
    )
    assert services.computers.get_current("INV-STALE-2")["model"] == "HP"


# --------------------------------------------------------------------- #
#  5. Напоминания
# --------------------------------------------------------------------- #
def test_reminders_find_overdue_inventory(services):
    """Инвентаризации больше года — напоминание есть."""
    old = (date.today() - timedelta(days=400)).isoformat()
    services.computers.create(
        {"inventory_no": "INV-REM-1", "model": "Dell", "inventory_date": old}
    )
    items = services.reminders.collect()
    inventory = [item for item in items if item["kind"] == "inventory"]
    assert any(item["key"] == "INV-REM-1" for item in inventory)


def test_reminders_find_warranty(services):
    """Гарантия кончается через несколько дней — напоминание есть."""
    soon = (date.today() + timedelta(days=5)).isoformat()
    services.computers.create(
        {"inventory_no": "INV-REM-2", "model": "Dell", "warranty_until": soon}
    )
    items = services.reminders.collect()
    warranty = [item for item in items if item["kind"] == "warranty"]
    assert any(item["key"] == "INV-REM-2" for item in warranty)


# --------------------------------------------------------------------- #
#  10. Отчёт «движение техники»
# --------------------------------------------------------------------- #
def test_movement_report_shows_history(services):
    """После перемещения техники в отчёте есть цепочка."""
    services.workplaces.create({"code": "РМ-0001", "location": "101"})
    services.computers.create({"inventory_no": "INV-MOVE-1", "model": "Dell"})
    services.links.attach("РМ-0001", "pc", "INV-MOVE-1", user="tester")

    report = services.reports.build("movement")
    rows = [row for row in report["rows"] if row["equipment_no"] == "INV-MOVE-1"]
    assert rows
    assert rows[0]["place"] == "РМ-0001"
    assert rows[0]["to"] == "сейчас"


# --------------------------------------------------------------------- #
#  2. Вход по логину и паролю
# --------------------------------------------------------------------- #
def test_auth_bootstrap_and_login(services, monkeypatch):
    """Первая учётная запись создаётся по паролю из окружения."""
    auth = services.auth
    password = "Adm-" + secrets.token_urlsafe(18)
    monkeypatch.delenv("CMDB_ADMIN_PASSWORD", raising=False)
    assert auth.ensure_bootstrap() is False
    assert auth.has_users() is False

    monkeypatch.setenv("CMDB_ADMIN_PASSWORD", password)
    assert auth.ensure_bootstrap() is True
    assert auth.ensure_bootstrap() is False

    user = auth.authenticate(DEFAULT_ADMIN_LOGIN, password)
    assert user is not None
    assert user["role"] == "admin"
    assert auth.password_state(user)["must_change_password"] is True
    assert auth.authenticate(DEFAULT_ADMIN_LOGIN, "") is None
    assert auth.authenticate(DEFAULT_ADMIN_LOGIN, "wrong-password") is None
    assert auth.authenticate("no-such-user", password) is None


def test_auth_role_change_and_last_admin(services, monkeypatch):
    """Роль меняется в базе; последнего администратора не отключить."""
    auth = services.auth
    monkeypatch.setenv("CMDB_ADMIN_PASSWORD", "Adm-" + secrets.token_urlsafe(18))
    auth.ensure_bootstrap()
    editor_id = auth.add("ivanov", "Ed-" + secrets.token_hex(8) + "!aA1",
                         "editor")

    auth.set_role(editor_id, "viewer")
    assert auth.get(editor_id)["role"] == "viewer"

    admin = next(item for item in auth.list_users() if item["role"] == "admin")
    with pytest.raises(ConflictError):
        auth.set_active(int(admin["id"]), False)


def test_services_role_comes_from_argument(database):
    """Роль, переданная при входе, важнее config.json."""
    app = AppServices(database, user="petrov", role="viewer")
    assert app.role == "viewer"
    assert app.can_edit is False
    assert app.can_admin is False


# --------------------------------------------------------------------- #
#  6. Вложения
# --------------------------------------------------------------------- #
def test_attachment_add_list_and_remove(services, tmp_path):
    """Файл копируется рядом с базой, строка видна в списке."""
    source = tmp_path / "акт.txt"
    source.write_text("акт приёма-передачи", encoding="utf-8")

    attachment_id = services.attachments.add(
        "computers", "inv-att-1", source, caption="Акт", user="tester"
    )
    items = services.attachments.list("computers", "INV-ATT-1")
    assert len(items) == 1
    assert items[0]["caption"] == "Акт"
    path = services.attachments.path(attachment_id)
    assert path.exists()
    assert path.read_text(encoding="utf-8").startswith("акт")

    services.attachments.remove(attachment_id)
    assert services.attachments.list("computers", "INV-ATT-1") == []
    assert not path.exists()


def test_attachment_rejects_unknown_type(services, tmp_path):
    """Опасный тип файла к записи не прикладывается."""
    source = tmp_path / "virus.exe"
    source.write_bytes(b"MZ")
    with pytest.raises(Exception):
        services.attachments.add("computers", "INV-ATT-2", source)


# --------------------------------------------------------------------- #
#  9. Групповые операции
# --------------------------------------------------------------------- #
def test_bulk_place_assign_and_status(services):
    """Одна команда ставит несколько устройств на РМ и выдаёт их."""
    services.workplaces.create({"code": "РМ-0002", "location": "102"})
    services.users.create({"login": "user001", "fio": "Иванов Иван"})
    for number in ("INV-BULK-1", "INV-BULK-2"):
        services.computers.create({"inventory_no": number, "model": "Dell"})

    done, errors = services.bulk.apply(
        "computers", ["INV-BULK-1", "INV-BULK-2"], "place", "РМ-0002"
    )
    assert (done, errors) == (2, [])
    for number in ("INV-BULK-1", "INV-BULK-2"):
        assert services.computers.owner(number)["workplace_code"] == "РМ-0002"

    done, errors = services.bulk.apply(
        "computers", ["INV-BULK-1", "INV-BULK-2"], "assign", "user001"
    )
    assert (done, errors) == (2, [])
    assert services.computers.users("INV-BULK-1")[0]["user_login"] == "user001"

    done, errors = services.bulk.apply(
        "computers", ["INV-BULK-1"], "status", "storage"
    )
    assert (done, errors) == (1, [])
    assert services.computers.get_current("INV-BULK-1")["status"] == "storage"

    done, errors = services.bulk.apply(
        "computers", ["INV-BULK-1", "INV-BULK-2"], "unplace"
    )
    assert (done, errors) == (2, [])
    assert services.computers.owner("INV-BULK-1") is None


# --------------------------------------------------------------------- #
#  7. Программы и лицензии
# --------------------------------------------------------------------- #
def test_licenses_count_free_seats(services):
    """Места считаются: занятое место нельзя занять вторым устройством."""
    software_id = services.licenses.add_software("Windows 11 Pro", "Microsoft", "os")
    license_id = services.licenses.add_license(
        software_id, "XXXXX-11111", seats=1, valid_until="2030-12-31"
    )
    services.licenses.assign(license_id, "pc", "INV-LIC-1")

    item = services.licenses.licenses()[0]
    assert item["seats"] == 1
    assert item["used"] == 1
    assert item["free"] == 0
    assert item["expired"] is False

    with pytest.raises(ConflictError):
        services.licenses.assign(license_id, "pc", "INV-LIC-2")


def test_license_summary(services):
    """Сводка считает программы, лицензии и места."""
    software_id = services.licenses.add_software("Office", "Microsoft", "office")
    services.licenses.add_license(software_id, seats=5)
    stats = services.licenses.summary()
    assert stats["software"] == 1
    assert stats["licenses"] == 1
    assert stats["seats"] == 5
    assert stats["free"] == 5


def test_new_schema_tables_exist(database):
    """Схема v15: таблицы учётных записей, вложений и лицензий."""
    assert database.schema_version() == SCHEMA_VERSION
    tables = {
        str(row[0])
        for row in database.query("SELECT name FROM sqlite_master WHERE type='table'")
    }
    for name in ("app_users", "attachments", "software", "licenses", "license_devices"):
        assert name in tables
