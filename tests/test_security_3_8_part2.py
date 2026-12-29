"""Проверка безопасности функций 3.5–3.7: сброс пароля, учётные записи,
миграции, мягкое удаление и веб-доступ.

Каждый пункт проверяется по коду и тестом, включая негативные сценарии.
"""
from __future__ import annotations

import os
import secrets
import sqlite3

import pytest

from db.connection import Database, ensure_database
from db.migrations import SCHEMA_VERSION
from services import AppServices
from services.auth_service import AuthService
from services.web_sessions import WebSessionService
from utils.errors import AccessDeniedError, ConflictError, ValidationError

PASSWORD = "Str-" + secrets.token_hex(8) + "!aA1"
OLD_PASSWORD = "Old-" + secrets.token_hex(8) + "!aA1"
NEW_PASSWORD = "New-" + secrets.token_hex(8) + "!aA1"
OTHER_PASSWORD = "Oth-" + secrets.token_hex(8) + "!aA1"
THIRD_PASSWORD = "Thi-" + secrets.token_hex(8) + "!aA1"
VIEWER_PASSWORD = "View-" + secrets.token_hex(8) + "!aA1"
HACKED_PASSWORD = "Hack-" + secrets.token_hex(8) + "!aA1"
EDITOR_PASSWORD = "Ed-" + secrets.token_hex(8) + "!aA1"
SECRET = secrets.token_urlsafe(32)


# --------------------------------------------------------------------- #
#  Сброс пароля в программе (3.5.0, 3.6.0)
# --------------------------------------------------------------------- #
def test_admin_reset_requires_admin_forces_change_and_logs(database):
    """Сброс администратором: политика, обязательная смена, журнал, сеансы."""
    sessions = WebSessionService(database, SECRET)
    auth = AuthService(database, iterations=1000,
                       revoke_sessions=sessions.revoke_login)
    admin_id = auth.add("chief", PASSWORD, "admin")
    user_id = auth.add("ivan", OLD_PASSWORD, "editor")
    token, _row = sessions.create("ivan", role="editor")

    # Парольная политика действует: слабый временный пароль не принимается.
    with pytest.raises(ValidationError):
        auth.reset_password(user_id, "short", actor="chief")
    assert auth.authenticate("ivan", OLD_PASSWORD) is not None

    # Сброс администратором: временный пароль, обязательная смена, отзыв сеансов.
    auth.reset_password(user_id, NEW_PASSWORD, actor="chief")
    row = auth.get(user_id)
    assert int(row["must_change_password"]) == 1
    assert sessions.get(token) is None
    assert auth.authenticate("ivan", OLD_PASSWORD) is None
    user = auth.authenticate("ivan", NEW_PASSWORD)
    assert user is not None
    assert auth.password_state(user)["must_change_password"] is True
    events = [item["event_type"] for item in auth.events.list(limit=20)]
    assert "password_reset" in events

    # Запрет сброса администратором уважается.
    database.execute(
        "UPDATE app_users SET allow_admin_reset = 0 WHERE id = ?", (user_id,)
    )
    with pytest.raises(ConflictError):
        auth.reset_password(user_id, OTHER_PASSWORD, actor="chief")
    # Одноразовый сброс тоже уважает запрет.
    with pytest.raises(ConflictError):
        auth.reset_password_once(user_id, actor="chief")
    # Последний администратор не остаётся без защиты: его можно сбросить.
    assert auth.reset_password_once(admin_id, actor="chief") != ""


def test_keyword_reset_policy_logs_and_revokes_sessions(database):
    """Сброс по ключевому слову: без входа, политика, журнал, отзыв сеансов."""
    sessions = WebSessionService(database, SECRET)
    auth = AuthService(database, iterations=1000,
                       revoke_sessions=sessions.revoke_login)
    auth.add("ivan", OLD_PASSWORD, "editor", reset_keyword="word123")
    token, _row = sessions.create("ivan", role="editor")

    with pytest.raises(ValidationError):
        auth.reset_password_by_keyword("ivan", "word123", "short")
    assert auth.authenticate("ivan", OLD_PASSWORD) is not None

    auth.reset_password_by_keyword("ivan", "word123", NEW_PASSWORD)
    assert sessions.get(token) is None
    assert auth.authenticate("ivan", OLD_PASSWORD) is None
    assert auth.authenticate("ivan", NEW_PASSWORD) is not None
    events = [item["event_type"] for item in auth.events.list(limit=20)]
    assert "password_reset" in events
    # Пароль выбран самим пользователем: принудительная смена не нужна.
    row = auth.row_of("ivan")
    assert int(row["must_change_password"]) == 0


def test_own_password_change_revokes_web_sessions(database):
    """Смена пароля в программе отзывает остальные веб-сеансы."""
    sessions = WebSessionService(database, SECRET)
    auth = AuthService(database, iterations=1000,
                       revoke_sessions=sessions.revoke_login)
    auth.add("ivan", OLD_PASSWORD, "editor")
    first, _row = sessions.create("ivan", role="editor")
    second, _row = sessions.create("ivan", role="editor")

    auth.change_own_password("ivan", OLD_PASSWORD, NEW_PASSWORD)

    assert sessions.get(first) is None
    assert sessions.get(second) is None
    assert auth.authenticate("ivan", NEW_PASSWORD) is not None


def test_keyword_reset_forbids_recent_passwords(database):
    """Сброс по ключевому слову не принимает последние три пароля."""
    auth = AuthService(database, iterations=1000)
    auth.add("ivan", OLD_PASSWORD, "editor", reset_keyword="word123")
    with pytest.raises(ValidationError):
        auth.reset_password_by_keyword("ivan", "word123", OLD_PASSWORD)
    assert auth.authenticate("ivan", OLD_PASSWORD) is not None

    auth.reset_password_by_keyword("ivan", "word123", NEW_PASSWORD)
    with pytest.raises(ValidationError):
        auth.reset_password_by_keyword("ivan", "word123", OLD_PASSWORD)
    assert auth.authenticate("ivan", NEW_PASSWORD) is not None
    # Совсем новый пароль принимается.
    auth.reset_password_by_keyword("ivan", "word123", THIRD_PASSWORD)
    assert auth.authenticate("ivan", THIRD_PASSWORD) is not None


def test_keyword_reset_message_does_not_reveal_login(database):
    """Ответ при отсутствии ключевого слова не отличается от неверного входа."""
    auth = AuthService(database, iterations=1000)
    auth.add("ivan", OLD_PASSWORD, "editor")
    with pytest.raises(ValidationError) as missing:
        auth.reset_password_by_keyword("nobody", "word123", NEW_PASSWORD)
    with pytest.raises(ValidationError) as no_keyword:
        auth.reset_password_by_keyword("ivan", "word123", NEW_PASSWORD)
    assert str(missing.value) == str(no_keyword.value)
    assert "Ключевое слово не задано" not in str(no_keyword.value)
    assert "Неверный логин или ключевое слово" in str(no_keyword.value)
    assert int(auth.row_of("ivan")["failed_count"]) == 1
    assert auth.authenticate("ivan", OLD_PASSWORD) is not None


def test_concurrent_wrong_keywords_lock_account(database):
    """Одновременные неверные слова не теряют попытки и блокируют вход."""
    from concurrent.futures import ThreadPoolExecutor

    auth = AuthService(database, iterations=1000)
    auth.add("ivan", OLD_PASSWORD, "editor", reset_keyword="word123")

    def attempt(_index: int) -> None:
        try:
            auth.reset_password_by_keyword("ivan", "wrong", NEW_PASSWORD)
        except ValidationError:
            pass
        finally:
            database.close()

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(attempt, range(10)))
    row = auth.row_of("ivan")
    assert auth.is_locked(row) is True


def test_wrong_keyword_locks_account_after_five_attempts(database):
    """Неверное ключевое слово считается как неверный пароль: блокировка."""
    auth = AuthService(database, iterations=1000)
    auth.add("ivan", OLD_PASSWORD, "editor", reset_keyword="word123")
    for _ in range(5):
        with pytest.raises(ValidationError):
            auth.reset_password_by_keyword("ivan", "wrong", NEW_PASSWORD)
    row = auth.row_of("ivan")
    assert auth.is_locked(row) is True
    # Даже верное слово не работает, пока идёт блокировка.
    with pytest.raises(ValidationError):
        auth.reset_password_by_keyword("ivan", "word123", NEW_PASSWORD)
    events = [item["event_type"] for item in auth.events.list(limit=50)]
    assert "locked" in events


def test_dictionary_changes_require_admin(database):
    """Справочники: просмотр и редактор не могут менять значения."""
    admin = AppServices(database, user="chief", role="admin")
    admin.values_dict.add_code("model", "Dell", ["pc"])
    target = next(
        item for item in admin.values_dict.items_by_code("model")
        if item["value"] == "Dell"
    )
    for role in ("viewer", "editor"):
        app = AppServices(database, user=role, role=role)
        with pytest.raises(AccessDeniedError):
            app.values_dict.add_code("model", "HP", ["pc"])
        with pytest.raises(AccessDeniedError):
            app.values_dict.update_code("model", int(target["value_id"]), "Dell-2")
        with pytest.raises(AccessDeniedError):
            app.values_dict.rename_code("model", "Dell", "Dell-3")
        with pytest.raises(AccessDeniedError):
            app.values_dict.delete_code("model", "Dell")
        with pytest.raises(AccessDeniedError):
            app.values_dict.delete_code_by_id("model", int(target["value_id"]))
    values = admin.values_dict.values("model")
    assert "Dell" in values
    assert "HP" not in values
    assert "Dell-2" not in values


def test_cartridge_changes_require_admin(database):
    """Картриджи: просмотр и редактор не могут менять справочник."""
    admin = AppServices(database, user="chief", role="admin")
    cartridge_id = admin.maintenance.add_cartridge("CF283A")
    for role in ("viewer", "editor"):
        app = AppServices(database, user=role, role=role)
        with pytest.raises(AccessDeniedError):
            app.maintenance.add_cartridge("CF999A")
        with pytest.raises(AccessDeniedError):
            app.maintenance.update_cartridge(cartridge_id, "CF283B")
        with pytest.raises(AccessDeniedError):
            app.maintenance.set_cartridge_printers(cartridge_id, [])
        with pytest.raises(AccessDeniedError):
            app.maintenance.set_printer_cartridges("PR-1", ["CF283A"])
        with pytest.raises(AccessDeniedError):
            app.maintenance.delete_cartridge(cartridge_id)
    models = [item["model"] for item in admin.maintenance.cartridges()]
    assert "CF283A" in models
    assert "CF999A" not in models
    assert "CF283B" not in models


# --------------------------------------------------------------------- #
#  Редактирование пользователей (3.6.0)
# --------------------------------------------------------------------- #
def test_last_admin_is_protected(database):
    """Последнего администратора нельзя снять, отключить или удалить."""
    auth = AuthService(database, iterations=1000)
    admin_id = auth.add("chief", PASSWORD, "admin")
    with pytest.raises(ConflictError):
        auth.set_role(admin_id, "editor", actor="chief")
    with pytest.raises(ConflictError):
        auth.set_active(admin_id, False, actor="chief")
    with pytest.raises(ConflictError):
        auth.delete(admin_id, actor="chief", actor_id=0)
    assert auth.get(admin_id)["role"] == "admin"
    assert int(auth.get(admin_id)["is_active"]) == 1

    # Со вторым администратором снять роль можно.
    second = auth.add("chief2", PASSWORD, "admin")
    auth.set_role(admin_id, "editor", actor="chief2")
    assert auth.get(admin_id)["role"] == "editor"
    assert auth.get(second)["role"] == "admin"


def test_update_user_without_reset_flag_keeps_permission(database):
    """Правка ФИО без явного флага не включает разрешение сброса."""
    auth = AuthService(database, iterations=1000)
    auth.add("chief", PASSWORD, "admin")
    user_id = auth.add("ivan", OLD_PASSWORD, "editor",
                        allow_admin_reset=False)
    auth.update_user(user_id, full_name="Иванов Иван", role="editor")
    assert int(auth.get(user_id)["allow_admin_reset"]) == 0
    auth.update_user(user_id, full_name="Иванов Иван", allow_admin_reset=True)
    assert int(auth.get(user_id)["allow_admin_reset"]) == 1
    auth.update_user(user_id, full_name="Иванов Иван", allow_admin_reset=False)
    assert int(auth.get(user_id)["allow_admin_reset"]) == 0


def test_login_cannot_be_changed_and_role_update_keeps_login(database):
    auth = AuthService(database, iterations=1000)
    auth.add("chief", PASSWORD, "admin")
    user_id = auth.add("ivan", OLD_PASSWORD, "viewer")
    auth.update_user(user_id, full_name="Иванов Иван", role="editor",
                     actor="chief")
    row = auth.get(user_id)
    assert row["login"] == "ivan"
    assert row["role"] == "editor"
    # Функции смены логина в сервисе нет.
    assert not hasattr(auth, "set_login")


# --------------------------------------------------------------------- #
#  Миграции до 21 и до 22
# --------------------------------------------------------------------- #
def test_backup_before_v22_migration(tmp_path):
    """Перед миграцией до v22 создаётся копия файла БД."""
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    services = AppServices(db, user="tester")
    services.computers.create({"inventory_no": "INV-1", "model": "Dell"})
    db.execute("DELETE FROM schema_version WHERE version = ?",
               (SCHEMA_VERSION,))
    db.execute(
        "DROP TRIGGER IF EXISTS trg_auth_events_no_update"
    )
    db.close()

    ensure_database(path)

    copies = sorted((tmp_path / "backup").glob("cmdb_before_v*.db"))
    assert copies, "копия перед миграцией не создана"
    backup = sqlite3.connect(str(copies[0]))
    try:
        version = backup.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()[0]
        count = backup.execute(
            "SELECT COUNT(*) FROM computers WHERE valid_to IS NULL"
        ).fetchone()[0]
    finally:
        backup.close()
    assert int(version) == SCHEMA_VERSION - 1
    assert int(count) == 1


def test_failed_migration_keeps_old_version_and_retries(tmp_path, monkeypatch):
    """Сбой миграции посередине: версия не растёт, копия есть, запуск повторяется."""
    import db.migrations as migrations

    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    db.execute("DELETE FROM schema_version WHERE version = ?",
               (SCHEMA_VERSION,))
    db.execute("DROP TRIGGER IF EXISTS trg_login_attempts_no_update")
    db.close()

    def broken(_conn):
        raise sqlite3.OperationalError("сбой миграции")

    monkeypatch.setitem(migrations.MIGRATIONS, SCHEMA_VERSION, broken)
    with pytest.raises(Exception):
        ensure_database(path)
    assert sorted((tmp_path / "backup").glob("cmdb_before_v*.db"))

    monkeypatch.undo()
    ensure_database(path)
    db = Database(path)
    try:
        assert db.schema_version() == SCHEMA_VERSION
    finally:
        db.close()


# --------------------------------------------------------------------- #
#  Мягкое удаление (3.7.0)
# --------------------------------------------------------------------- #
def test_soft_deleted_dictionary_value_keeps_old_links(services):
    """Удалённое значение справочника остаётся в старых записях."""
    services.computers.create({"inventory_no": "INV-1", "model": "Dell"})
    assert services.values_dict.delete_code("model", "Dell") is True
    assert "Dell" not in services.values_dict.values("model")
    card = services.computers.get_current("INV-1")
    assert card is not None and card["model"] == "Dell"
    row = services.database.query_one(
        "SELECT valid_to FROM attr_model WHERE value_text = 'Dell'"
    )
    assert row is not None and row["valid_to"] is not None


def test_soft_deleted_cartridge_keeps_printer_link(services):
    """Удалённая модель картриджа не рвёт старую связь с принтером."""
    cartridge_id = services.maintenance.add_cartridge("CF283A")
    services.printers.create({
        "inventory_no": "PR-1", "model": "HP", "cartridge_model": "CF283A"
    })
    services.maintenance.set_printer_cartridges("PR-1", ["CF283A"])
    assert services.maintenance.delete_cartridge(
        cartridge_id, user="tester"
    ) is True
    models = [item["model"] for item in services.maintenance.cartridges()]
    assert "CF283A" not in models
    # Связь принтера с моделью осталась: карточка принтера показывает модель.
    printer = services.printers.get_current("PR-1")
    assert printer is not None and printer["cartridge_model"] == "CF283A"
    links = services.database.query(
        "SELECT COUNT(*) AS total FROM printer_cartridges pc"
        " JOIN devices_data d ON d.device_id = pc.device_id"
        "   AND d.valid_to IS NULL"
        " JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id"
        " WHERE inv.value_text = 'PR-1'"
    )
    assert int(links[0]["total"]) == 1


# --------------------------------------------------------------------- #
#  Веб-версия: роли, CSRF на новых формах
# --------------------------------------------------------------------- #
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402


def _client(tmp_path) -> TestClient:
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url="https://testserver",
                      follow_redirects=False)


def _token(client: TestClient, login: str) -> str:
    rows = client.app.state.database.query(
        "SELECT csrf_token FROM web_sessions WHERE revoked = 0 AND login = ?"
        " ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (login,),
    )
    return str(rows[0][0]) if rows else ""


def _login(client: TestClient, login: str, password: str) -> None:
    assert client.post("/login", data={"login": login, "password": password}
                       ).status_code == 303


def test_viewer_cannot_reset_password_via_accounts_endpoint(tmp_path):
    """P0: обычный пользователь не меняет пароль в обход старого пароля."""
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    viewer_id = auth.add("guest", VIEWER_PASSWORD, "viewer")
    admin_id = auth.add("chief", PASSWORD, "admin")
    _login(client, "guest", VIEWER_PASSWORD)
    token = _token(client, "guest")

    response = client.post(
        f"/accounts/{viewer_id}/password",
        data={"password": HACKED_PASSWORD, "csrf_token": token},
    )
    assert response.status_code == 403
    assert auth.authenticate("guest", VIEWER_PASSWORD) is not None
    assert auth.authenticate("guest", HACKED_PASSWORD) is None

    response = client.post(
        f"/accounts/{admin_id}/password",
        data={"password": HACKED_PASSWORD, "csrf_token": token},
    )
    assert response.status_code == 403
    assert auth.authenticate("chief", PASSWORD) is not None


def test_web_admin_password_reset_forces_change_and_revokes_session(tmp_path):
    """Веб-сброс администратором: обязательная смена и отзыв сеансов."""
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    viewer_id = auth.add("guest", VIEWER_PASSWORD, "viewer")
    # Администратор из bootstrap: задаём постоянный пароль через вход.
    _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    admin_token = _token(client, "admin")
    assert client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": admin_token,
    }).status_code == 303
    admin_token = _token(client, "admin")

    viewer = TestClient(client.app, base_url="https://testserver",
                        follow_redirects=False)
    _login(viewer, "guest", VIEWER_PASSWORD)
    assert viewer.get("/search").status_code == 200

    weak = client.post(
        f"/accounts/{viewer_id}/password",
        data={"password": "short", "csrf_token": admin_token},
    )
    assert weak.status_code == 303
    assert "error=" in weak.headers.get("location", "")
    assert auth.authenticate("guest", VIEWER_PASSWORD) is not None

    response = client.post(
        f"/accounts/{viewer_id}/password",
        data={"password": NEW_PASSWORD, "csrf_token": admin_token},
    )
    assert response.status_code == 303
    assert viewer.get("/search").status_code == 303
    assert viewer.get("/search").headers.get("location") == "/login"
    assert int(auth.row_of("guest")["must_change_password"]) == 1
    events = [item["event_type"] for item in auth.events.list(limit=20)]
    assert "password_reset" in events


def test_web_account_events_record_actor(tmp_path):
    """Веб-маршруты учётных записей пишут автора события, а не system."""
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    token = _token(client, "admin")
    assert client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": token,
    }).status_code == 303
    token = _token(client, "admin")

    assert client.post("/accounts", data={
        "login": "newbie", "password": NEW_PASSWORD, "role": "viewer",
        "csrf_token": token,
    }).status_code == 303
    created = next(
        item for item in auth.events.list(limit=50)
        if item["event_type"] == "account_created" and item["target"] == "newbie"
    )
    assert created["actor"] == "admin"

    user_id = int(auth.row_of("newbie")["id"])
    assert client.post(f"/accounts/{user_id}/role", data={
        "role": "editor", "department": "ИТ", "csrf_token": token,
    }).status_code == 303
    changed = next(
        item for item in auth.events.list(limit=50)
        if item["event_type"] == "role_changed" and item["target"] == "newbie"
    )
    assert changed["actor"] == "admin"


def test_editor_cannot_change_roles_or_delete_via_web(tmp_path):
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    admin_id = auth.add("chief", PASSWORD, "admin")
    editor_id = auth.add("boss", EDITOR_PASSWORD, "editor")
    AppServices(database, user="setup").workplaces.create(
        {"code": "РМ-1", "location": "101"}
    )
    _login(client, "boss", EDITOR_PASSWORD)
    token = _token(client, "boss")
    for url, data in (
        (f"/accounts/{admin_id}/role", {"role": "viewer"}),
        (f"/accounts/{editor_id}/role", {"role": "admin"}),
        ("/accounts", {"login": "x", "password": NEW_PASSWORD,
                       "role": "admin"}),
        ("/entity/workplaces/РМ-1/delete", {}),
    ):
        payload = dict(data, csrf_token=token)
        assert client.post(url, data=payload).status_code == 403, url
    # Логин не изменился, роль не повышена.
    assert auth.get(editor_id)["role"] == "editor"
    assert auth.get(admin_id)["role"] == "admin"


def test_new_forms_require_csrf_token(tmp_path):
    """CSRF действует на новых формах 3.5–3.7: пароль, ключевое слово, учётные записи."""
    client = _client(tmp_path)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    viewer_id = auth.add("guest", VIEWER_PASSWORD, "viewer")
    _login(client, "admin", os.environ["CMDB_ADMIN_PASSWORD"])
    token = _token(client, "admin")
    assert client.post("/password", data={
        "new_password": PASSWORD, "repeat_password": PASSWORD,
        "csrf_token": token,
    }).status_code == 303
    assert "name='csrf_token'" in client.get("/password").text
    token = _token(client, "admin")
    for url, data in (
        ("/keyword", {"keyword": "word123"}),
        ("/password", {"new_password": NEW_PASSWORD,
                       "repeat_password": NEW_PASSWORD}),
        ("/accounts", {"login": "newbie", "password": NEW_PASSWORD,
                       "role": "viewer"}),
        (f"/accounts/{viewer_id}/password", {"password": NEW_PASSWORD}),
    ):
        assert client.post(url, data=data).status_code == 403, url
        assert client.post(
            url, data=dict(data, csrf_token="foreign-token")
        ).status_code == 403, url
