"""
Веб-версия CMDB: FastAPI поверх базы приложения.

Веб-версия и программа работают с одним файлом SQLite и одними таблицами:
техника, пользователи, рабочие места, история версий, журнал. Отдельного
учёта нет. Работать можно либо в программе, либо в браузере — база одна.

Оформление и набор полей взяты у программы: тема, боковое меню, карточка
фильтров, форма записи из `utils/fields.py`.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
)

from repositories.filter_state import FilterStateRepository
from services import AppServices
from services.auth_service import AuthService, check_password
from services.inventory_service import RESULT_LABELS
from services.report_service import REPORTS, REPORT_LABELS
from utils.documents import inventory_protocol
from utils.errors import CmdbError, StaleVersionError
from utils.timeutil import to_local_text
from utils.fields import FIELDS
from utils.validators import STATUS_LABELS
from web import forms
from web.db import database_path, ensure_admin, open_database
from web.ui import (
    INVENTORY_SCRIPT,
    Table,
    card,
    chip,
    error_block,
    esc,
    layout,
    login_layout,
    render_table,
)

# Запуск как файла: python web/main.py. Тогда корень проекта нужен в sys.path.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

#: Секрет подписи сеанса. В боевом режиме задаётся переменной окружения.
SECRET = os.environ.get("CMDB_WEB_SECRET", "change-me-please")
COOKIE_NAME = "cmdb_session"
#: Сколько живёт сеанс, секунд (8 часов).
SESSION_TTL = 8 * 3600
#: Ключ управления сервером для запуска с другого компьютера.
ADMIN_TOKEN = os.environ.get("CMDB_WEB_ADMIN_TOKEN", "")

#: Роли.
ROLES = ("admin", "editor", "viewer")
ROLE_LABELS = {
    "admin": "Администратор",
    "editor": "Редактор",
    "viewer": "Просмотр",
}
#: Вид техники → сущность приложения.
ENTITY_BY_TYPE = {
    "pc": "computers",
    "laptop": "laptops",
    "printer": "printers",
    "monitor": "monitors",
    "phone": "phones",
}
TYPE_BY_ENTITY = {value: key for key, value in ENTITY_BY_TYPE.items()}
#: Колонки таблицы списка: первые подходящие из набора полей.
LIST_PRIORITY = (
    "name", "fio", "login", "code", "position", "department", "model",
    "serial_no", "owner", "location", "phone", "email", "cabinet", "status",
)
#: Сколько строк показывать за раз.
PAGE_SIZE = 500


# --------------------------------------------------------------------- #
#  Сеанс
# --------------------------------------------------------------------- #
def _sign(payload: str) -> str:
    return hmac.new(
        SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def make_session(login: str) -> str:
    """Подписанный сеанс: логин и время окончания."""
    expires = int(time.time()) + SESSION_TTL
    payload = f"{login}|{expires}"
    return f"{payload}|{_sign(payload)}"


def read_session(token: str | None) -> str | None:
    """Логин из сеанса или None, если подпись неверна или срок истёк."""
    if not token:
        return None
    parts = str(token).split("|")
    if len(parts) != 3:
        return None
    login, expires, signature = parts
    payload = f"{login}|{expires}"
    if not hmac.compare_digest(signature, _sign(payload)):
        return None
    try:
        if int(expires) < int(time.time()):
            return None
    except ValueError:
        return None
    return login


# --------------------------------------------------------------------- #
#  Доступ
# --------------------------------------------------------------------- #
def account_by_login(database, login: str) -> dict | None:
    row = database.query_one(
        "SELECT * FROM app_users WHERE login = ? AND is_active = 1",
        (str(login).strip().lower(),),
    )
    return dict(row) if row else None


def current_account(request: Request) -> dict | None:
    """Учётная запись текущего запроса."""
    login = read_session(request.cookies.get(COOKIE_NAME))
    if login is None:
        return None
    database = request.app.state.database
    account = account_by_login(database, login)
    if account is not None:
        account["db_label"] = str(request.app.state.db_path.name)
    return account


def department_scope(account: dict) -> str | None:
    """Подразделение, которым ограничен пользователь. None — видит всё."""
    if account.get("role") == "admin":
        return None
    return str(account.get("department") or "")


def can_edit(account: dict) -> bool:
    return str(account.get("role")) in ("admin", "editor")


def services_for(request: Request, account: dict) -> AppServices:
    """Сервисы приложения от имени текущего пользователя."""
    return AppServices(
        request.app.state.database,
        user=str(account["login"]),
        role=str(account["role"]),
    )


def _fio_list(database, scope: str | None) -> list[str] | None:
    if scope is None:
        return None
    rows = database.query(
        "SELECT fio FROM users WHERE valid_to IS NULL"
        " AND IFNULL(department, '') = ?",
        (scope,),
    )
    return [str(row["fio"]).strip() for row in rows if row["fio"]]


def _login_list(database, scope: str | None) -> list[str] | None:
    if scope is None:
        return None
    rows = database.query(
        "SELECT login FROM users WHERE valid_to IS NULL"
        " AND IFNULL(department, '') = ?",
        (scope,),
    )
    return [str(row["login"]) for row in rows]


def scope_sql(database, entity: str, scope: str | None) -> tuple[str, list]:
    """Условие видимости записей для подразделения учётной записи."""
    if scope is None:
        return "", []
    if entity == "users":
        return " AND IFNULL(department, '') = ?", [scope]
    if entity == "workplaces":
        logins = _login_list(database, scope) or []
        if not logins:
            return " AND IFNULL(TRIM(user_login), '') = ''", []
        marks = ",".join("?" for _ in logins)
        return (
            f" AND (IFNULL(TRIM(user_login), '') = '' OR user_login IN ({marks}))",
            list(logins),
        )
    names = _fio_list(database, scope) or []
    if not names:
        return " AND IFNULL(TRIM(owner), '') = ''", []
    marks = ",".join("?" for _ in names)
    return (
        f" AND (IFNULL(TRIM(owner), '') = '' OR owner IN ({marks}))",
        list(names),
    )


# --------------------------------------------------------------------- #
#  Общие помощники страниц
# --------------------------------------------------------------------- #
def _page(request: Request, account: dict, title: str, body: str,
          active: str = "", subtitle: str = "", status: int = 200):
    return HTMLResponse(
        layout(title, account, body, active, subtitle), status_code=status
    )


def _denied(account: dict, title: str = "Нет прав"):
    return HTMLResponse(
        layout(title, account,
               "<div class='card'>Роль «просмотр» не меняет данные. "
               "Обратитесь к администратору.</div>"),
        status_code=403,
    )


def _login_or_none(request: Request):
    return current_account(request)


def _login_redirect() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


# --------------------------------------------------------------------- #
#  Приложение
# --------------------------------------------------------------------- #
def create_app(path: str | None = None) -> FastAPI:
    """Собирает приложение. path — файл базы приложения (для проверки)."""
    application = FastAPI(title="CMDB web", docs_url=None, redoc_url=None)
    database = open_database(path)
    ensure_admin(database)
    application.state.database = database
    application.state.db_path = database_path(path)
    application.state.auth = AuthService(database)

    # ------------------------------------------------------------------ #
    #  Служебные
    # ------------------------------------------------------------------ #
    @application.get("/health")
    def health() -> JSONResponse:
        return JSONResponse(
            {
                "ok": True,
                "database": str(application.state.db_path),
                "schema_version": database.schema_version(),
                "counts": database.stats(),
            }
        )

    @application.post("/api/server/stop")
    async def server_stop(request: Request):
        """Останавливает сервер: только программа, по ключу."""
        token = ""
        try:
            token = str(request.headers.get("x-cmdb-token") or "")
        except Exception:  # noqa: BLE001 - заголовка может не быть
            token = ""
        # Останавливает сервер только программа: она присылает ключ.
        # Из браузера остановка недоступна даже администратору.
        allowed = bool(
            ADMIN_TOKEN and token and hmac.compare_digest(token, ADMIN_TOKEN)
        )
        if not allowed:
            return JSONResponse({"detail": "Нет прав"}, status_code=403)

        def stop() -> None:
            time.sleep(0.3)
            try:
                database.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:  # noqa: BLE001 - выходим в любом случае
                pass
            os._exit(0)

        threading.Thread(target=stop, daemon=True).start()
        return JSONResponse({"ok": True, "message": "Сервер останавливается"})

    # ------------------------------------------------------------------ #
    #  Вход
    # ------------------------------------------------------------------ #
    @application.get("/login", response_class=HTMLResponse)
    def login_form(request: Request, next: str = ""):
        if current_account(request) is not None:
            return RedirectResponse("/search", status_code=303)
        return HTMLResponse(login_layout(_login_body(next_url=next)))

    @application.post("/login")
    async def login(request: Request):
        form = await request.form()
        login_text = str(form.get("login") or "").strip().lower()
        password = str(form.get("password") or "")
        next_url = str(form.get("next") or "")
        account = account_by_login(database, login_text)
        if account is None or not check_password(
            password, account["password_salt"], account["password_hash"]
        ):
            return HTMLResponse(
                login_layout(_login_body("Неверный логин или пароль.",
                                        next_url)),
                status_code=401,
            )
        response = RedirectResponse(
            next_url if next_url.startswith("/") else "/search",
            status_code=303,
        )
        response.set_cookie(
            COOKIE_NAME, make_session(login_text), httponly=True,
            samesite="lax", max_age=SESSION_TTL,
        )
        return response

    @application.post("/logout")
    def logout():
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE_NAME)
        return response

    @application.get("/", response_class=HTMLResponse)
    def root(request: Request):
        if current_account(request) is None:
            return RedirectResponse("/login", status_code=303)
        return RedirectResponse("/search", status_code=303)

    # ------------------------------------------------------------------ #
    #  Поиск
    # ------------------------------------------------------------------ #
    @application.get("/search", response_class=HTMLResponse)
    def search_page(request: Request, q: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        text = str(q or "").strip()
        results = []
        if text:
            results = _search(database, account, text)
        rows = []
        for item in results:
            rows.append([
                f"<a href='/entity/{esc(item['entity'])}/"
                f"{esc(item['key'])}'>{esc(item['key'])}</a>",
                esc(item["entity_label"]),
                esc(item.get("title")),
                esc(item.get("extra")),
            ])
        sheet = Table(
            ["Ключ", "Раздел", "Название", "Подробности"], rows,
            foot=f"Найдено: {len(results)}",
            empty="Наберите строку и нажмите «Найти»." if not text
            else "Ничего не найдено.",
        )
        body = (
            "<form method='get' action='/search'><div class='panel'>"
            "<div class='title'>Поиск по всей базе</div>"
            "<div class='filters'>"
            "<div><label>Строка поиска</label>"
            f"<input name='q' value='{esc(text)}' autofocus "
            "placeholder='номер, ФИО, модель, серийный номер, кабинет'></div>"
            "</div><div class='actions'>"
            "<button class='btn btn-primary'>Найти</button></div></div></form>"
            + render_table(sheet)
        )
        return _page(request, account, "Поиск", body, "/search",
                     "Ищет по технике, пользователям и рабочим местам.")

    # ------------------------------------------------------------------ #
    #  Списки сущностей
    # ------------------------------------------------------------------ #
    @application.get("/entity/{entity}", response_class=HTMLResponse)
    def entity_list(request: Request, entity: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        values = forms.filter_values(request.query_params)
        # Условия помнятся в базе: раздел плюс логин.
        state = FilterStateRepository(database)
        login = str(account.get("login") or "")
        reset = str(request.query_params.get("reset") or "") in ("1", "true")
        if reset:
            state.clear(entity, login)
            values = {}
        elif values:
            state.save(entity, login, values)
        else:
            values = state.get(entity, login)
        rows = _entity_rows(database, account, entity, values)
        return _page(
            request, account, forms.entity_label(entity) + "ы",
            _list_body(database, entity, rows, values, account),
            f"/entity/{entity}",
            "Список, фильтры и переход в карточку записи.",
        )

    # ------------------------------------------------------------------ #
    #  Карточка записи
    # ------------------------------------------------------------------ #
    @application.get("/entity/{entity}/{key}", response_class=HTMLResponse)
    def entity_card(request: Request, entity: str, key: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        record = _record(database, account, entity, key)
        if record is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        return _page(
            request, account,
            f"{forms.entity_label(entity)} {record.get(forms.key_field(entity))}",
            _card_body(request, account, entity, record),
            f"/entity/{entity}",
            "Данные записи, история версий и вложения.",
        )

    @application.post("/entity/{entity}")
    async def entity_create(request: Request, entity: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        choices = forms.form_fields(database, entity)
        form = await request.form()
        values = forms.parse_form(form, choices)
        key_name = forms.key_field(entity)
        key = str(values.get(key_name) or "").strip().upper()
        if not key:
            return _page(
                request, account, "Новая запись",
                error_block("Укажите номер записи.")
                + forms.form_html(f"/entity/{entity}",
                                  _with_values(choices, values),
                                  submit="Сохранить"),
                f"/entity/{entity}", status=400,
            )
        try:
            services_for(request, account).entity_service(entity).create(
                values, str(account["login"])
            )
        except CmdbError as exc:
            return _page(
                request, account, "Новая запись",
                error_block(str(exc))
                + forms.form_html(f"/entity/{entity}",
                                  _with_values(choices, values),
                                  submit="Сохранить"),
                f"/entity/{entity}", status=400,
            )
        return RedirectResponse(f"/entity/{entity}/{key}", status_code=303)

    @application.get("/entity/{entity}/new/form", response_class=HTMLResponse)
    def entity_new_form(request: Request, entity: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        choices = forms.form_fields(database, entity)
        return _page(
            request, account, "Новая запись: " + forms.entity_label(entity),
            error_block("")
            + forms.form_html(f"/entity/{entity}", choices, submit="Создать"),
            f"/entity/{entity}",
            "Пустые поля можно не заполнять: их проверит программа.",
        )

    @application.post("/entity/{entity}/{key}")
    async def entity_update(request: Request, entity: str, key: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        record = _record(database, account, entity, key)
        if record is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        form = await request.form()
        choices = _edit_fields(database, entity, record)
        values = forms.parse_form(form, choices)
        values.pop(forms.key_field(entity), None)
        expected = str(form.get("version") or "")
        action = f"/entity/{entity}/{record[forms.key_field(entity)]}"
        try:
            services_for(request, account).entity_service(entity).update(
                str(record[forms.key_field(entity)]), values,
                str(account["login"]), expected_valid_from=expected or None,
            )
        except StaleVersionError:
            fresh = _record(database, account, entity, key) or record
            return _page(
                request, account, "Запись изменилась",
                error_block("Запись изменил другой пользователь. Проверьте "
                            "текущие значения и сохраните снова.")
                + forms.form_html(action, _edit_fields(database, entity, fresh)),
                f"/entity/{entity}", status=409,
            )
        except CmdbError as exc:
            return _page(
                request, account, "Не сохранено",
                error_block(str(exc))
                + forms.form_html(action, choices),
                f"/entity/{entity}", status=400,
            )
        return RedirectResponse(action, status_code=303)

    @application.post("/entity/{entity}/{key}/delete")
    def entity_delete(request: Request, entity: str, key: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        record = _record(database, account, entity, key)
        if record is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        try:
            services_for(request, account).entity_service(entity).soft_delete(
                str(record[forms.key_field(entity)]), str(account["login"])
            )
        except CmdbError as exc:
            return HTMLResponse(f"Не удалось удалить: {esc(str(exc))}",
                                status_code=400)
        return RedirectResponse(f"/entity/{entity}", status_code=303)

    # ------------------------------------------------------------------ #
    #  История и откат версии
    # ------------------------------------------------------------------ #
    @application.get("/entity/{entity}/{key}/history", response_class=HTMLResponse)
    def entity_history(request: Request, entity: str, key: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        record = _record(database, account, entity, key)
        if record is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        service = services_for(request, account).entity_service(entity)
        rows = []
        for version in service.get_history(str(record[forms.key_field(entity)])):
            actual = not version.get("valid_to")
            restore = ""
            if can_edit(account) and not actual:
                restore = (
                    f"<form method='post' action='/entity/{entity}/"
                    f"{esc(record[forms.key_field(entity)])}/restore'>"
                    f"<input type='hidden' name='version' "
                    f"value='{esc(version.get('valid_from'))}'>"
                    "<button class='btn btn-ghost'>Вернуть</button></form>"
                )
            rows.append([
                esc(version.get("valid_from")),
                esc(version.get("valid_to") or "сейчас"),
                esc(version.get("status")),
                esc(version.get("model") or version.get("name")),
                esc(version.get("owner") or version.get("fio")),
                esc(version.get("cabinet") or version.get("location")),
                esc(version.get("created_by")),
                restore,
            ])
        sheet = Table(
            ["Действует с", "Действует по", "Статус", "Название / модель",
             "ФИО", "Кабинет", "Кто изменил", ""],
            rows, foot=f"Версий: {len(rows)}. Свежие сверху.",
            empty="Версий нет.",
        )
        return _page(
            request, account,
            f"История: {record[forms.key_field(entity)]}",
            "<p class='actions'>"
            f"<a class='btn btn-ghost' href='/entity/{entity}/"
            f"{esc(record[forms.key_field(entity)])}'>К записи</a></p>"
            + render_table(sheet),
            f"/entity/{entity}",
            "Каждая правка — новая версия. Старую версию можно вернуть.",
        )

    @application.post("/entity/{entity}/{key}/restore")
    async def entity_restore(request: Request, entity: str, key: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        record = _record(database, account, entity, key)
        if record is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        form = await request.form()
        moment = str(form.get("version") or "")
        service = services_for(request, account).entity_service(entity)
        key_name = forms.key_field(entity)
        version = next(
            (item for item in service.get_history(str(record[key_name]))
             if str(item.get("valid_from")) == moment),
            None,
        )
        if version is None:
            return HTMLResponse("Версия не найдена", status_code=404)
        changes = {
            name: version.get(name)
            for name in version.keys()
            if name in {item.name for item in FIELDS[entity]} and name != key_name
        }
        try:
            service.update(str(record[key_name]), changes,
                           str(account["login"]))
        except CmdbError as exc:
            return HTMLResponse(f"Версия не возвращена: {esc(str(exc))}",
                                status_code=400)
        return RedirectResponse(f"/entity/{entity}/{record[key_name]}/history",
                                status_code=303)

    # ------------------------------------------------------------------ #
    #  Вложения
    # ------------------------------------------------------------------ #
    @application.post("/entity/{entity}/{key}/attach")
    async def attach_upload(request: Request, entity: str, key: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        record = _record(database, account, entity, key)
        if record is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        form = await request.form()
        upload = form.get("file")
        caption = str(form.get("caption") or "")
        if upload is None or not getattr(upload, "filename", ""):
            return RedirectResponse(
                f"/entity/{entity}/{record[forms.key_field(entity)]}",
                status_code=303,
            )
        suffix = Path(str(upload.filename)).suffix
        handle, temp_name = tempfile.mkstemp(suffix=suffix)
        os.close(handle)
        try:
            with open(temp_name, "wb") as target:
                shutil.copyfileobj(upload.file, target)
            services_for(request, account).attachments.add(
                entity, str(record[forms.key_field(entity)]), temp_name,
                caption, str(account["login"]),
            )
        except CmdbError:
            pass  # причину покажет список вложений
        except OSError:
            pass
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
        return RedirectResponse(
            f"/entity/{entity}/{record[forms.key_field(entity)]}",
            status_code=303,
        )

    @application.get("/attachment/{attachment_id}")
    def attach_download(request: Request, attachment_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        service = services_for(request, account).attachments
        try:
            path = service.path(int(attachment_id))
        except CmdbError as exc:
            return HTMLResponse(esc(str(exc)), status_code=404)
        return FileResponse(str(path), filename=path.name)

    # ------------------------------------------------------------------ #
    #  Отчёты
    # ------------------------------------------------------------------ #
    @application.get("/reports", response_class=HTMLResponse)
    def reports_page(request: Request, name: str = "summary", days: int = 30):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        report_name = name if name in REPORT_LABELS else "summary"
        days = max(0, min(int(days or 30), 3650))
        report = services_for(request, account).reports.build(report_name, days)
        columns = [label for _, label in report.get("columns", [])]
        keys = [key for key, _ in report.get("columns", [])]
        rows = []
        for item in report.get("rows", []):
            row = []
            for key in keys:
                value = item.get(key) if isinstance(item, dict) else ""
                row.append(esc(value))
            rows.append(row)
        options = "".join(
            f"<option value='{esc(value)}'"
            f"{' selected' if value == report_name else ''}>{esc(label)}</option>"
            for value, label in REPORTS
        )
        body = (
            "<form method='get' action='/reports'><div class='panel'>"
            "<div class='title'>Отчёт</div><div class='filters'>"
            f"<div><label>Вид отчёта</label><select name='name'>{options}"
            "</select></div>"
            "<div><label>Срок, дней</label>"
            f"<input name='days' value='{days}'></div></div>"
            "<div class='actions'><button class='btn btn-primary'>Построить"
            "</button></div></div></form>"
            + render_table(Table(columns or ["Отчёт"], rows,
                                 foot=f"Строк: {len(rows)}"))
        )
        return _page(request, account, report.get("title", "Отчёты"), body,
                     "/reports", "Срезы данных: только чтение.")

    # ------------------------------------------------------------------ #
    #  Напоминания
    # ------------------------------------------------------------------ #
    @application.get("/reminders", response_class=HTMLResponse)
    def reminders_page(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        items = services_for(request, account).reminders.collect()
        rows = []
        for item in items:
            entity = str(item.get("entity") or "")
            key = str(item.get("key") or "")
            rows.append([
                esc(item.get("kind_label")),
                f"<a href='/entity/{esc(entity)}/{esc(key)}'>{esc(key)}</a>",
                esc(item.get("object")),
                esc(item.get("detail")),
                esc(item.get("deadline")),
            ])
        sheet = Table(
            ["Вид", "Ключ", "Объект", "Что", "Срок"], rows,
            foot=f"Напоминаний: {len(rows)}",
        )
        return _page(request, account, "Напоминания", render_table(sheet),
                     "/reminders", "Гарантия, ТО и инвентаризация: сроки.")

    # ------------------------------------------------------------------ #
    #  Инвентаризация
    # ------------------------------------------------------------------ #
    @application.get("/inventory", response_class=HTMLResponse)
    def inventory_page(request: Request, session: int = 0, error: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        service = services_for(request, account).inventory
        sessions = service.sessions()
        current = service.current()
        session_id = int(session or 0)
        if not session_id:
            session_id = int(current["session_id"]) if current else (
                int(sessions[0]["session_id"]) if sessions else 0
            )
        session_row = _session_row(database, session_id) if session_id else None
        if session_row is None:
            session_id = 0
        items: list[dict] = []
        totals = {"ok": 0, "missing": 0, "extra": 0, "total": 0}
        checked: list[dict] = []
        if session_id:
            items = service.expected(session_id)
            totals = service.totals(session_id)
            checked = service.checked_rows(session_id)
        body = (
            _inventory_body(
                session_row, sessions, items, totals, checked,
                can_edit(account), error,
            )
            + INVENTORY_SCRIPT
        )
        return _page(
            request, account, "Инвентаризация", body, "/inventory",
            "Отметьте технику: найдите запись по номеру или QR-коду.",
        )

    @application.post("/inventory/start")
    async def inventory_start(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        title = str(form.get("title") or "Инвентаризация")
        scope = str(form.get("scope") or "")
        next_url = str(form.get("next") or "").strip()
        try:
            session_id = services_for(request, account).inventory.start(
                title, scope
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/inventory?error={exc}", status_code=303
            )
        if next_url.startswith("/i/"):
            return RedirectResponse(next_url, status_code=303)
        return RedirectResponse(
            f"/inventory?session={session_id}", status_code=303
        )

    @application.get("/inventory/{session_id}", response_class=HTMLResponse)
    def inventory_session(request: Request, session_id: int):
        return RedirectResponse(f"/inventory?session={session_id}",
                                status_code=303)

    @application.post("/inventory/{session_id}/close")
    def inventory_close(request: Request, session_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        try:
            services_for(request, account).inventory.close(int(session_id))
        except CmdbError as exc:
            return RedirectResponse(
                f"/inventory?session={session_id}&error={exc}", status_code=303
            )
        return RedirectResponse(f"/inventory?session={session_id}",
                                status_code=303)

    @application.post("/inventory/{session_id}/mark")
    async def inventory_mark(request: Request, session_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        service = services_for(request, account).inventory
        try:
            service.mark(
                int(session_id),
                str(form.get("equipment_type") or ""),
                str(form.get("equipment_no") or ""),
                str(form.get("result") or "ok"),
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/inventory?session={session_id}&error={exc}", status_code=303
            )
        return RedirectResponse(f"/inventory?session={session_id}",
                                status_code=303)

    @application.post("/inventory/{session_id}/scan")
    async def inventory_scan(request: Request, session_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        code = str(form.get("code") or "")
        service = services_for(request, account).inventory
        found = service.mark_by_code(int(session_id), code)
        if found is None:
            message = f"Номер «{code}» не найден. Отметьте его как лишнее."
            return RedirectResponse(
                f"/inventory?session={session_id}&error={message}",
                status_code=303,
            )
        return RedirectResponse(f"/inventory?session={session_id}",
                                status_code=303)

    @application.post("/inventory/{session_id}/unmark")
    async def inventory_unmark(request: Request, session_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        services_for(request, account).inventory.unmark(
            int(session_id),
            str(form.get("equipment_type") or ""),
            str(form.get("equipment_no") or ""),
        )
        return RedirectResponse(f"/inventory?session={session_id}",
                                status_code=303)

    @application.get("/inventory/{session_id}/protocol",
                     response_class=HTMLResponse)
    def inventory_protocol_page(request: Request, session_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        session_row = _session_row(database, int(session_id))
        if session_row is None:
            return HTMLResponse("Проверка не найдена", status_code=404)
        service = services_for(request, account).inventory
        return HTMLResponse(inventory_protocol(
            str(session_row["title"]),
            to_local_text(str(session_row["started_at"] or "")),
            service.checked_rows(int(session_id)),
            service.totals(int(session_id)),
        ))

    @application.get("/i/{code}", response_class=HTMLResponse)
    def item_page(request: Request, code: str, done: str = "",
                  error: str = ""):
        account = _login_or_none(request)
        if account is None:
            return RedirectResponse(
                f"/login?next=/i/{code}", status_code=303
            )
        service = services_for(request, account).inventory
        found = service.find_by_code(code)
        if found is None:
            return HTMLResponse(
                layout(
                    "Номер не найден", account,
                    error_block(f"Номер «{code}» не найден среди техники.")
                    + "<p class='actions'><a class='btn btn-ghost' "
                    "href='/inventory'>К инвентаризации</a></p>",
                ),
                status_code=404,
            )
        current = service.current()
        mark_label = ""
        if current is not None:
            mark = database.query_one(
                "SELECT result, checked_at FROM inventory_checks"
                " WHERE session_id = ? AND equipment_type = ?"
                " AND equipment_no = ?",
                (int(current["session_id"]), str(found["equipment_type"]),
                 str(found["equipment_no"])),
            )
            if mark is not None:
                mark_label = RESULT_LABELS.get(str(mark["result"]), "")
        body = _item_body(
            found, current, can_edit(account), done, error, mark_label,
        ) + INVENTORY_SCRIPT
        return _page(
            request, account,
            f"{found['type_label']} {found['equipment_no']}",
            body, "/inventory", "Отметьте запись: найдено или не найдено.",
        )

    @application.post("/i/{code}/mark")
    async def item_mark(request: Request, code: str):
        account = _login_or_none(request)
        if account is None:
            return RedirectResponse(
                f"/login?next=/i/{code}", status_code=303
            )
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        result = str(form.get("result") or "ok")
        service = services_for(request, account).inventory
        current = service.current()
        if current is None:
            return RedirectResponse(
                f"/i/{code}?error=Сначала откройте проверку", status_code=303
            )
        found = service.mark_by_code(
            int(current["session_id"]), code, result
        )
        if found is None:
            return RedirectResponse(f"/i/{code}?error=Номер не найден",
                                    status_code=303)
        return RedirectResponse(f"/i/{code}?done=1", status_code=303)

    @application.post("/i/{code}/start")
    async def item_start(request: Request, code: str):
        account = _login_or_none(request)
        if account is None:
            return RedirectResponse(
                f"/login?next=/i/{code}", status_code=303
            )
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        services_for(request, account).inventory.start(
            str(form.get("title") or f"Инвентаризация {code}"),
            str(form.get("scope") or ""),
        )
        return RedirectResponse(f"/i/{code}", status_code=303)

    # ------------------------------------------------------------------ #
    #  Программы и лицензии
    # ------------------------------------------------------------------ #
    @application.get("/software", response_class=HTMLResponse)
    def software_page(request: Request, error: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        services = services_for(request, account)
        software = services.licenses.software()
        licenses = services.licenses.licenses()
        software_rows = [
            [
                esc(item.get("name")),
                esc(item.get("vendor")),
                esc(item.get("kind_label")),
                esc(item.get("licenses")),
            ]
            for item in software
        ]
        license_rows = [
            [
                esc(item.get("software")),
                esc(item.get("license_key")),
                esc(item.get("seats")),
                esc(item.get("used")),
                esc(item.get("free")),
                esc(item.get("valid_until")),
                chip("истекла", "danger") if item.get("expired")
                else chip("действует", "ok"),
            ]
            for item in licenses
        ]
        form = ""
        if can_edit(account):
            names = [(str(item.get("name")), str(item.get("name")))
                     for item in software]
            datalist = "".join(
                f"<option value='{esc(value)}'></option>" for value, _ in names
            )
            form = (
                "<div class='card'><div class='title'>Добавить</div>"
                "<div class='grid'>"
                "<form method='post' action='/software' class='card'>"
                "<label>Программа</label>"
                "<input name='name' required list='software_names'>"
                f"<datalist id='software_names'>{datalist}</datalist>"
                "<label>Издатель</label><input name='vendor'>"
                "<label>Вид</label><select name='kind'>"
                "<option value='os'>Операционная система</option>"
                "<option value='office'>Офисный пакет</option>"
                "<option value='antivirus'>Антивирус</option>"
                "<option value='utility'>Служебная программа</option>"
                "<option value='other'>Другое</option></select>"
                "<div class='actions'><button class='btn btn-primary'>"
                "Добавить программу</button></div></form>"
                "<form method='post' action='/licenses' class='card'>"
                "<label>Программа</label><select name='software_id'>"
                + "".join(
                    f"<option value='{item['software_id']}'>"
                    f"{esc(item.get('name'))}</option>"
                    for item in software
                )
                + "</select><label>Ключ</label><input name='license_key'>"
                "<label>Мест</label><input name='seats' value='1'>"
                "<label>Действует до</label><input name='valid_until' "
                "placeholder='ГГГГ-ММ-ДД'>"
                "<div class='actions'><button class='btn btn-primary'>"
                "Добавить лицензию</button></div></form>"
                "</div></div>"
            )
        body = (
            error_block(error)
            + render_table(Table(["Программа", "Издатель", "Вид", "Лицензий"],
                                 software_rows,
                                 foot=f"Программ: {len(software_rows)}"))
            + "<h2>Лицензии</h2>"
            + render_table(Table(
                ["Программа", "Ключ", "Мест", "Занято", "Свободно", "До", "Срок"],
                license_rows, (2, 3, 4), foot=f"Лицензий: {len(license_rows)}"))
            + form
        )
        return _page(request, account, "Программы и лицензии", body,
                     "/software", "Справочник программ и учёт мест.")

    @application.post("/software")
    async def software_add(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        services = services_for(request, account)
        try:
            services.licenses.add_software(
                str(form.get("name") or ""), str(form.get("vendor") or ""),
                str(form.get("kind") or "other"),
                str(form.get("notes") or ""), str(account["login"]),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/software?error={str(exc)}", status_code=303)
        return RedirectResponse("/software", status_code=303)

    @application.post("/licenses")
    async def license_add(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        services = services_for(request, account)
        try:
            services.licenses.add_license(
                int(str(form.get("software_id") or 0)),
                str(form.get("license_key") or ""),
                int(str(form.get("seats") or 1)),
                str(form.get("valid_until") or ""),
                str(form.get("purchase_date") or ""),
                str(form.get("notes") or ""), str(account["login"]),
            )
        except (CmdbError, ValueError) as exc:
            return RedirectResponse(f"/software?error={str(exc)}", status_code=303)
        return RedirectResponse("/software", status_code=303)

    # ------------------------------------------------------------------ #
    #  Журнал
    # ------------------------------------------------------------------ #
    @application.get("/audit", response_class=HTMLResponse)
    def audit_page(request: Request, q: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        sql = (
            "SELECT changed_at, changed_by, action, table_name, business_key,"
            " details FROM audit_log WHERE 1=1"
        )
        params: list = []
        if account.get("role") != "admin":
            sql += " AND changed_by = ?"
            params.append(str(account["login"]))
        text = str(q or "").strip()
        if text:
            sql += " AND (business_key LIKE ? OR details LIKE ?)"
            params.extend([f"%{text}%", f"%{text}%"])
        sql += " ORDER BY id DESC LIMIT 500"
        rows = [
            [
                esc(row["changed_at"]),
                esc(row["changed_by"]),
                esc(row["action"]),
                esc(row["table_name"]),
                esc(row["business_key"]),
                esc(row["details"]),
            ]
            for row in database.query(sql, tuple(params))
        ]
        body = (
            "<form method='get' action='/audit'><div class='panel'>"
            "<div class='title'>Фильтр журнала</div><div class='filters'>"
            "<div><label>Ключ или изменение</label>"
            f"<input name='q' value='{esc(text)}'></div></div>"
            "<div class='actions'><button class='btn btn-primary'>Показать"
            "</button></div></div></form>"
            + render_table(Table(
                ["Когда", "Кто", "Действие", "Таблица", "Ключ", "Изменения"],
                rows, foot=f"Показано: {len(rows)} (последние 500)"))
        )
        return _page(request, account, "Журнал изменений", body, "/audit",
                     "Кто, что и когда изменил.")

    # ------------------------------------------------------------------ #
    #  Учётные записи
    # ------------------------------------------------------------------ #
    @application.get("/accounts", response_class=HTMLResponse)
    def accounts_page(request: Request, error: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        auth: AuthService = application.state.auth
        users = auth.list_users()
        # У list_users нет хеша пароля: отдельно смотрим, задан ли пароль.
        has_password = {
            int(row["id"]): bool(row["password_hash"])
            for row in database.query(
                "SELECT id, password_hash FROM app_users"
            )
        }
        rows = []
        for item in users:
            rows.append([
                esc(item["login"]),
                esc(item["full_name"]),
                esc(item["department"]),
                esc(ROLE_LABELS.get(str(item["role"]), str(item["role"]))),
                chip("задан" if has_password.get(int(item["id"])) else "не задан",
                     "ok" if has_password.get(int(item["id"])) else "warn"),
                esc("да" if item["is_active"] else "нет"),
                f"<form method='post' action='/accounts/{item['id']}/role'>"
                "<select name='role'>"
                + "".join(
                    f"<option value='{role}'"
                    f"{' selected' if item['role'] == role else ''}>"
                    f"{ROLE_LABELS[role]}</option>"
                    for role in ROLES
                )
                + f"</select><input name='department' value='"
                f"{esc(item['department'] or '')}' placeholder='подразделение'>"
                "<button class='btn btn-ghost'>Сохранить</button></form>",
                f"<form method='post' action='/accounts/{item['id']}/password'>"
                "<input name='password' type='password' placeholder='новый пароль'>"
                "<button class='btn btn-ghost'>Пароль</button></form>",
            ])
        body = (
            error_block(error)
            + "<div class='card'><div class='title'>Новая учётная запись</div>"
            "<form method='post' action='/accounts'><div class='grid'>"
            "<div><label>Логин</label><input name='login'></div>"
            "<div><label>Пароль</label><input name='password' type='password'>"
            "</div>"
            "<div><label>ФИО</label><input name='full_name'></div>"
            "<div><label>Подразделение</label>"
            "<input name='department'></div>"
            "<div><label>Роль</label><select name='role'>"
            + "".join(f"<option value='{role}'>{ROLE_LABELS[role]}</option>"
                      for role in ROLES)
            + "</select></div></div><div class='actions'>"
            "<button class='btn btn-primary'>Добавить</button></div></form></div>"
            + render_table(Table(
                ["Логин", "ФИО", "Подразделение", "Роль", "Пароль", "Вход",
                 "", ""], rows, foot="Логин один для браузера и программы."))
        )
        return _page(request, account, "Учётные записи", body, "/accounts",
                     "Роли, подразделения и пароли.")

    @application.post("/accounts")
    async def account_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        auth: AuthService = application.state.auth
        form = await request.form()
        try:
            auth.add(
                str(form.get("login") or ""), str(form.get("password") or ""),
                str(form.get("role") or "viewer"),
                str(form.get("full_name") or ""),
                str(form.get("department") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/role")
    async def account_role(request: Request, account_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        auth: AuthService = application.state.auth
        form = await request.form()
        role = str(form.get("role") or "")
        department = str(form.get("department") or "").strip()
        try:
            auth.set_role(int(account_id), role)
            database.execute(
                "UPDATE app_users SET department = ? WHERE id = ?",
                (department or None, int(account_id)),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/password")
    async def account_password(request: Request, account_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin" and int(account_id) != int(account["id"]):
            return _denied(account)
        auth: AuthService = application.state.auth
        form = await request.form()
        try:
            auth.set_password(int(account_id), str(form.get("password") or ""))
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    # ------------------------------------------------------------------ #
    #  Веб-сервер: состояние и остановка
    # ------------------------------------------------------------------ #
    @application.get("/server", response_class=HTMLResponse)
    def server_page(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        stats = database.stats()
        counts = " · ".join(
            f"{key}: {value}" for key, value in sorted(stats.items())
        )
        body = (
            card("Сервер работает",
                 f"<p>Адрес: <b>{esc(request.base_url)}</b></p>"
                 f"<p>База: <code>{esc(application.state.db_path)}</code></p>"
                 f"<p>Схема: v{esc(database.schema_version())}</p>"
                 f"<p class='muted'>{esc(counts)}</p>")
            + card("Запуск и остановка",
                   "<p>Сервер запускает и останавливает только программа: "
                   "«Файл → Веб-сервер…». Там же запуск на другом "
                   "компьютере и кнопка «Открыть в браузере».</p>"
                   "<p class='muted'>Из браузера остановить сервер нельзя: "
                   "все управление — из программы.</p>")
        )
        return _page(request, account, "Веб-сервер", body, "/server",
                     "Состояние сервера веб-версии.")

    # ------------------------------------------------------------------ #
    #  API
    # ------------------------------------------------------------------ #
    @application.get("/api/devices")
    def api_devices(request: Request):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        condition, params = scope_sql(database, "computers", department_scope(account))
        rows = [
            dict(row) for row in database.query(
                "SELECT * FROM devices WHERE valid_to IS NULL" + condition
                + " ORDER BY inventory_no", tuple(params))
        ]
        return JSONResponse({"items": rows, "count": len(rows)})

    return application


# --------------------------------------------------------------------- #
#  Данные страниц
# --------------------------------------------------------------------- #
def _login_body(error: str = "", next_url: str = "") -> str:
    return (
        "<div class='login'><h1>Вход в CMDB</h1>"
        + error_block(error)
        + "<form method='post' action='/login'>"
        + (f"<input type='hidden' name='next' value='{esc(next_url)}'>"
           if next_url else "")
        + "<label>Логин</label><input name='login' autofocus>"
        "<label>Пароль</label><input name='password' type='password'>"
        "<div class='actions'><button class='btn btn-primary' "
        "style='width:100%'>Войти</button></div></form>"
        "<p class='hint'>Первый вход: логин <b>admin</b>, поле пароля пустое. "
        "После входа задайте пароль. Логин один для браузера и программы.</p>"
        "</div>"
    )


def _search(database, account: dict, text: str) -> list[dict]:
    """Поиск по технике, пользователям и рабочим местам."""
    like = f"%{text}%"
    results: list[dict] = []
    condition, params = scope_sql(database, "computers",
                                  department_scope(account))
    device_rows = database.query(
        "SELECT inventory_no, device_type, model, name, owner, cabinet,"
        " serial_no FROM devices WHERE valid_to IS NULL" + condition
        + " AND (inventory_no LIKE ? OR model LIKE ? OR name LIKE ?"
        " OR serial_no LIKE ? OR owner LIKE ? OR cabinet LIKE ?)"
        " ORDER BY inventory_no LIMIT 200",
        tuple(params) + (like, like, like, like, like, like),
    )
    for row in device_rows:
        entity = ENTITY_BY_TYPE.get(str(row["device_type"]), "computers")
        results.append({
            "entity": entity,
            "key": str(row["inventory_no"]),
            "entity_label": forms.entity_label(entity),
            "title": str(row["model"] or row["name"] or ""),
            "extra": " · ".join(
                str(part) for part in
                (row["serial_no"], row["owner"], row["cabinet"]) if part
            ),
        })
    user_condition, user_params = scope_sql(database, "users",
                                           department_scope(account))
    for row in database.query(
        "SELECT login, fio, position, department, cabinet FROM users"
        " WHERE valid_to IS NULL" + user_condition
        + " AND (login LIKE ? OR fio LIKE ? OR position LIKE ?"
        " OR department LIKE ?) ORDER BY login LIMIT 200",
        tuple(user_params) + (like, like, like, like),
    ):
        results.append({
            "entity": "users",
            "key": str(row["login"]),
            "entity_label": "Пользователь",
            "title": str(row["fio"] or ""),
            "extra": " · ".join(
                str(part) for part in
                (row["position"], row["department"], row["cabinet"]) if part
            ),
        })
    for row in database.query(
        "SELECT code, location, user_login FROM workplaces"
        " WHERE valid_to IS NULL AND (code LIKE ? OR location LIKE ?"
        " OR user_login LIKE ?) ORDER BY code LIMIT 200",
        (like, like, like),
    ):
        results.append({
            "entity": "workplaces",
            "key": str(row["code"]),
            "entity_label": "Рабочее место",
            "title": str(row["location"] or ""),
            "extra": str(row["user_login"] or ""),
        })
    return results


def _entity_rows(database, account: dict, entity: str,
                 values: dict[str, str]) -> list[dict]:
    """Строки списка: фильтр по каждому заполненному полю."""
    sql = f"SELECT * FROM {forms.view_name(entity)} WHERE valid_to IS NULL"
    params: list = []
    condition, scope_params = scope_sql(database, entity,
                                        department_scope(account))
    sql += condition
    params.extend(scope_params)
    for name, text in values.items():
        if name not in {item.name for item in FIELDS.get(entity, ())}:
            continue
        sql += f" AND IFNULL(CAST({name} AS TEXT), '') LIKE ?"
        params.append(f"%{text}%")
    sql += f" ORDER BY {forms.key_field(entity)} LIMIT {PAGE_SIZE}"
    return [dict(row) for row in database.query(sql, tuple(params))]


def _list_body(database, entity: str, rows: list[dict], values: dict,
               account: dict) -> str:
    """Фильтры, кнопки действий и таблица списка."""
    fields = {item.name for item in FIELDS.get(entity, ())}
    names = [name for name in LIST_PRIORITY if name in fields]
    if not names:
        names = sorted(fields)
    columns = ["Ключ"] + [_label(entity, name) for name in names]
    key_name = forms.key_field(entity)
    table_rows = []
    for row in rows:
        key = str(row.get(key_name) or "")
        cells = [f"<a href='/entity/{entity}/{esc(key)}'>{esc(key)}</a>"]
        for name in names:
            cells.append(esc(_value_text(name, row.get(name))))
        table_rows.append(cells)
    actions = ""
    if can_edit(account):
        actions = (
            f"<a class='btn btn-primary' href='/entity/{entity}/new/form'>"
            "Добавить</a>"
        )
    condition, params = scope_sql(database, entity,
                                  department_scope(account))
    return (
        forms.filter_html(f"/entity/{entity}",
                          forms.filter_fields(database, entity,
                                              department_scope(account),
                                              condition, tuple(params)),
                          values, key=entity)
        + f"<p class='actions'>{actions}</p>"
        + render_table(Table(columns, table_rows,
                             foot=f"Строк: {len(rows)}. Фильтры ищут по "
                                  "части значения."))
    )


def _value_text(name: str, value) -> str:
    """Значение для таблицы: статус — подписью, как в программе."""
    if name == "status" and value:
        return STATUS_LABELS.get(str(value), str(value))
    return "" if value is None else str(value)


def _label(entity: str, name: str) -> str:
    for item in FIELDS.get(entity, ()):
        if item.name == name:
            return item.label
    return name


def _record(database, account: dict, entity: str, key: str) -> dict | None:
    """Актуальная запись по ключу с учётом прав подразделения."""
    key_name = forms.key_field(entity)
    condition, params = scope_sql(database, entity, department_scope(account))
    # Ключ ищется без учёта регистра: номера в разных базах записаны по-разному.
    row = database.query_one(
        f"SELECT * FROM {forms.view_name(entity)}"
        f" WHERE {key_name} = ? COLLATE NOCASE AND valid_to IS NULL" + condition,
        tuple([str(key).strip()] + list(params)),
    )
    return dict(row) if row else None


def _edit_fields(database, entity: str, record: dict) -> list[forms.Choice]:
    """Поля формы правки: ключ не меняется."""
    key_name = forms.key_field(entity)
    return [
        choice for choice in forms.form_fields(database, entity, record)
        if choice.name != key_name
    ]


def _with_values(choices: list[forms.Choice], values: dict) -> list[forms.Choice]:
    result = []
    for choice in choices:
        item = forms.Choice(
            name=choice.name, label=choice.label, options=choice.options,
            kind=choice.kind, required=choice.required, hint=choice.hint,
            value="" if values.get(choice.name) is None
            else str(values.get(choice.name)),
        )
        result.append(item)
    return result


def _card_body(request: Request, account: dict, entity: str,
               record: dict) -> str:
    """Карточка: форма, история и вложения."""
    database = request.app.state.database
    key = str(record[forms.key_field(entity)])
    parts = []
    if can_edit(account):
        parts.append(forms.form_html(
            f"/entity/{entity}/{key}",
            _edit_fields(database, entity, record),
            hidden={"version": record.get("valid_from") or ""},
        ))
        if account.get("role") == "admin":
            parts.append(
                f"<form method='post' action='/entity/{entity}/{key}/delete'"
                " onsubmit=\"return confirm('Удалить запись? Она останется в "
                "истории.')\">"
                "<button class='btn btn-danger'>Удалить запись</button></form>"
            )
    else:
        rows = [[esc(_label(entity, item.name)),
                 esc(_value_text(item.name, record.get(item.name)))]
                for item in FIELDS[entity]]
        parts.append(render_table(Table(["Поле", "Значение"], rows)))
    attachments = services_for(request, account).attachments.list(entity, key)
    attach_rows = [
        [
            f"<a href='/attachment/{item['attachment_id']}'>"
            f"{esc(item['file_name'])}</a>",
            esc(item.get("caption")),
            esc(_size(item.get("size"))),
            esc(item.get("created_by")),
            esc(item.get("created_at")),
        ]
        for item in attachments
    ]
    upload = ""
    if can_edit(account):
        upload = (
            f"<form method='post' action='/entity/{entity}/{key}/attach'"
            " enctype='multipart/form-data' class='actions'>"
            "<input type='file' name='file' style='max-width:320px'>"
            "<input name='caption' placeholder='подпись' style='max-width:220px'>"
            "<button class='btn btn-primary'>Приложить</button></form>"
        )
    parts.append(
        "<h2>Вложения</h2>"
        + render_table(Table(["Файл", "Подпись", "Размер", "Кто",
                              "Когда"], attach_rows, empty="Вложений нет."))
        + upload
    )
    parts.append(
        "<p class='actions'>"
        f"<a class='btn btn-ghost' href='/entity/{entity}/{key}/history'>"
        "История версий</a>"
        f"<a class='btn btn-ghost' href='/entity/{entity}'>К списку</a></p>"
    )
    return "".join(parts)


def _size(value) -> str:
    try:
        size = int(value or 0)
    except (TypeError, ValueError):
        return ""
    if size < 1024:
        return f"{size} Б"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} КБ"
    return f"{size / (1024 * 1024):.1f} МБ"


def _session_row(database, session_id: int) -> dict | None:
    """Одна проверка по номеру."""
    if not int(session_id or 0):
        return None
    row = database.query_one(
        "SELECT session_id, title, scope, started_at, closed_at, created_by"
        " FROM inventory_sessions WHERE session_id = ?",
        (int(session_id),),
    )
    return dict(row) if row else None


def _inventory_body(session_row, sessions: list[dict], items: list[dict],
                    totals: dict, checked: list[dict], editable: bool,
                    error: str = "") -> str:
    """Раздел «Инвентаризация»: проверка, отметки и итоги."""
    parts = [error_block(error)]
    session_id = int(session_row["session_id"]) if session_row else 0
    active = bool(session_row) and not session_row.get("closed_at")

    if session_row is not None:
        started = to_local_text(str(session_row.get("started_at") or ""))
        state = chip("идёт", "ok") if active else chip("закрыта")
        scope = str(session_row.get("scope") or "")
        actions = (
            f"<p class='actions'>"
            f"<a class='btn btn-ghost' href='/inventory/{session_id}/protocol'"
            " target='_blank'>Протокол</a>"
        )
        if active and editable:
            actions += (
                f"<form method='post' action='/inventory/{session_id}/close'"
                " onsubmit=\"return confirm('Закрыть проверку? Отметки "
                "сохранятся.')\">"
                "<button class='btn btn-ghost'>Закрыть проверку</button></form>"
            )
        actions += "</p>"
        parts.append(card(
            f"Проверка #{session_id} {state}",
            f"<p><b>{esc(session_row.get('title'))}</b></p>"
            f"<p class='muted'>Начата: {esc(started)}"
            + (f" · область: {esc(scope)}" if scope else "")
            + f"</p>{actions}",
        ))

    if editable:
        parts.append(
            "<details class='panel' open><summary>"
            "<span class='title'>Новая проверка</span>"
            "<span class='toggle-hint'></span></summary>"
            "<form method='post' action='/inventory/start'>"
            "<div class='grid'>"
            "<div><label>Название</label>"
            "<input name='title' value='Инвентаризация'></div>"
            "<div><label>Область: «cabinet:101» или код РМ. Пусто — вся "
            "база</label><input name='scope'></div></div>"
            "<div class='actions'><button class='btn btn-primary'>"
            "Открыть проверку</button></div></form></details>"
        )

    if session_id and active and editable:
        parts.append(
            "<div class='panel'><div class='title'>Отметить по номеру или "
            "QR-коду</div>"
            f"<form id='scan-form' method='post' "
            f"action='/inventory/{session_id}/scan' class='actions offline-queue'>"
            "<input id='scan-code' name='code' autofocus "
            "placeholder='Номер или QR-код' style='max-width:340px'>"
            "<button class='btn btn-primary'>Найдено</button>"
            "<button type='button' class='btn btn-ghost' id='scan-open'>"
            "Сканер камерой</button></form>"
            "<div id='scanner' class='scanner'>"
            "<video id='scan-video' playsinline muted></video>"
            "<p id='scan-status' class='muted'></p>"
            "<button type='button' id='scan-stop' class='btn btn-ghost'>"
            "Остановить камеру</button></div>"
            "<p id='queue-note' class='queue-note' hidden></p>"
            "<p class='muted'>Камера работает по https:// или на localhost. "
            "Нет сети — отметки ждут в браузере.</p></div>"
        )

    if session_row is not None:
        parts.append(card(
            "Итоги",
            f"<p>В списке: <b>{len(items)}</b> · Найдено: "
            f"<b>{totals.get('ok', 0)}</b> · Не найдено: "
            f"<b>{totals.get('missing', 0)}</b> · Лишнее: "
            f"<b>{totals.get('extra', 0)}</b> · Отмечено: "
            f"<b>{totals.get('total', 0)}</b></p>",
        ))

    if session_id and items:
        rows = []
        for item in items:
            mark = str(item.get("result_label") or "—")
            cells = [
                esc(mark),
                esc(item.get("type_label")),
                f"<a href='/i/{quote(str(item.get('inventory_no')), safe='')}'>"
                f"{esc(item.get('inventory_no'))}</a>",
                esc(item.get("model")),
                esc(item.get("cabinet")),
                esc(item.get("workplace_code")),
            ]
            if active and editable:
                base = (
                    f"<form method='post' action='/inventory/{session_id}/mark'"
                    " class='actions offline-queue'>"
                    f"<input type='hidden' name='equipment_type' "
                    f"value='{esc(item.get('equipment_type'))}'>"
                    f"<input type='hidden' name='equipment_no' "
                    f"value='{esc(item.get('inventory_no'))}'>"
                )
                cells.append(
                    base + "<button class='btn btn-ghost' name='result' "
                    "value='ok'>Найдено</button>"
                    "<button class='btn btn-ghost' name='result' "
                    "value='missing'>Нет</button>"
                    "<button class='btn btn-ghost' name='result' "
                    "value='extra'>Лишнее</button></form>"
                )
            rows.append(cells)
        columns = ["Отметка", "Тип", "Номер", "Модель", "Кабинет", "РМ"]
        if active and editable:
            columns.append("")
        parts.append(render_table(Table(
            columns, rows, foot=f"Техника проверки: {len(items)}."
        )))

    if checked:
        checked_rows = [
            [
                esc(item.get("result_label")),
                esc(item.get("type_label")),
                esc(item.get("equipment_no")),
                esc(item.get("workplace_code")),
                esc(to_local_text(str(item.get("checked_at") or ""))),
                esc(item.get("checked_by")),
            ]
            for item in checked
        ]
        parts.append("<h2>Отметки</h2>"
                     + render_table(Table(
                         ["Отметка", "Тип", "Номер", "РМ", "Когда", "Кто"],
                         checked_rows, foot=f"Отмечено: {len(checked)}.")))

    if sessions:
        session_rows = [
            [
                f"<a href='/inventory?session={item['session_id']}'>"
                f"{esc(item['session_id'])}</a>",
                esc(item.get("title")),
                esc(to_local_text(str(item.get("started_at") or ""))),
                esc(to_local_text(str(item.get("closed_at") or "")))
                if item.get("closed_at") else chip("идёт", "ok"),
                esc(item.get("checked")),
            ]
            for item in sessions
        ]
        parts.append("<h2>Проверки</h2>"
                     + render_table(Table(
                         ["№", "Название", "Начата", "Закрыта", "Отмечено"],
                         session_rows, foot=f"Проверок: {len(sessions)}.")))
    return "".join(parts)


def _item_body(found: dict, current: dict | None, editable: bool,
               done: str = "", error: str = "",
               mark_label: str = "") -> str:
    """Страница отметки одной единицы: /i/{code}."""
    code = str(found.get("equipment_no") or "")
    status = str(found.get("status") or "")
    info = (
        f"<p><b>{esc(found.get('type_label'))} {esc(code)}</b></p>"
        f"<p>{esc(found.get('model'))}</p>"
        f"<p class='muted'>Кабинет: {esc(found.get('cabinet') or '—')}"
        f" · Статус: {esc(STATUS_LABELS.get(status, status) or '—')}</p>"
    )
    parts = [error_block(error)]
    if done or mark_label:
        text = f"Уже отмечено: {mark_label}" if mark_label else "Отметка сохранена"
        parts.append(chip(text, "ok"))
    parts.append(card("Запись", info))
    if current is None:
        parts.append(card(
            "Инвентаризация не открыта",
            "<p>Идёт ли инвентаризация? Откройте проверку и отметьте "
            "запись.</p>"
            + (f"<form method='post' action='/i/{quote(code, safe='')}/start'>"
               "<div class='grid'><div><label>Название</label>"
               "<input name='title' value='Инвентаризация'></div>"
               "<div><label>Область: кабинет (cabinet:101) или код РМ. "
               "Пусто — вся база</label><input name='scope'></div></div>"
               "<div class='actions'><button class='btn btn-primary'>"
               "Открыть проверку</button></div></form>"
               if editable else
               "<p class='muted'>Роль «просмотр» не может открыть проверку.</p>"),
        ))
    else:
        session_id = int(current["session_id"])
        parts.append(card(
            f"Проверка #{session_id}: {current.get('title')}",
            (f"<div class='mark-big'>"
             f"<form method='post' class='offline-queue' "
             f"action='/i/{quote(code, safe='')}/mark'>"
             "<input type='hidden' name='result' value='ok'>"
             "<button class='btn btn-primary'>Найдено</button></form>"
             f"<form method='post' class='offline-queue' "
             f"action='/i/{quote(code, safe='')}/mark'>"
             "<input type='hidden' name='result' value='missing'>"
             "<button class='btn btn-danger'>Не найдено</button></form>"
             "</div>"
             if editable else
             "<p class='muted'>Роль «просмотр» только смотрит данные.</p>")
            + f"<p class='actions'><a class='btn btn-ghost' "
            f"href='/inventory?session={session_id}'>К проверке</a></p>"
            + "<p id='queue-note' class='queue-note' hidden></p>",
        ))
    return "".join(parts)


class _Server:
    """Приложение для uvicorn: база открывается при старте, не при импорте."""

    def __init__(self) -> None:
        self._app = None

    async def __call__(self, scope, receive, send):
        if self._app is None:
            self._app = create_app()
        await self._app(scope, receive, send)


#: Точка входа uvicorn: `python -m uvicorn web.main:app`.
app = _Server()


if __name__ == "__main__":
    import uvicorn

    _host, _port = "127.0.0.1", 8000
    _args = sys.argv[1:]
    if "--host" in _args:
        _host = _args[_args.index("--host") + 1]
    if "--port" in _args:
        _port = int(_args[_args.index("--port") + 1])
    print(f"Веб-версия CMDB: http://{_host}:{_port}/")
    uvicorn.run("web.main:app", host=_host, port=_port)


__all__ = [
    "app",
    "create_app",
    "make_session",
    "read_session",
    "department_scope",
    "ENTITY_BY_TYPE",
]
