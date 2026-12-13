"""
Веб-версия CMDB: FastAPI поверх базы приложения.

Веб-версия и программа работают с одним файлом SQLite и одними таблицами:
техника, пользователи, рабочие места, история версий, журнал. Отдельного
учёта нет. Работать можно либо в программе, либо в браузере — база одна.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import os
import sys
import time
from pathlib import Path
from typing import Any

# Запуск как файла: python web/main.py. Тогда корень проекта нужен в sys.path.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from services import AppServices
from services.auth_service import AuthService, check_password
from utils.errors import CmdbError, StaleVersionError
from web.db import database_path, ensure_admin, open_database

#: Секрет подписи сеанса. В боевом режиме задаётся переменной окружения.
SECRET = os.environ.get("CMDB_WEB_SECRET", "change-me-please")
COOKIE_NAME = "cmdb_session"
#: Сколько живёт сеанс, секунд (8 часов).
SESSION_TTL = 8 * 3600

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
#: Вид техники: значение и подпись.
DEVICE_TYPES = (
    ("pc", "ПК"),
    ("laptop", "Ноутбук"),
    ("printer", "Принтер"),
    ("monitor", "Монитор"),
    ("phone", "Телефон"),
)
#: Поля техники, которые правит веб-форма.
DEVICE_FIELDS = ("model", "serial_no", "ip", "owner", "cabinet", "status", "comment")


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
    return account_by_login(request.app.state.database, login)


def department_scope(account: dict) -> str | None:
    """Подразделение, которым ограничен пользователь. None — видит всё.

    Администратор видит всю базу. Редактор и просмотр видят пользователей
    своего подразделения и технику, у которой ответственный из этого
    подразделения; техника без ответственного видна всем.
    """
    if account.get("role") == "admin":
        return None
    return str(account.get("department") or "")


def can_edit(account: dict) -> bool:
    return str(account.get("role")) in ("admin", "editor")


def visible_owners(database, scope: str | None) -> list[str] | None:
    """ФИО пользователей подразделения. None — ограничения нет."""
    if scope is None:
        return None
    rows = database.query(
        "SELECT fio FROM users WHERE valid_to IS NULL"
        " AND IFNULL(department, '') = ?",
        (scope,),
    )
    return [str(row["fio"]).strip() for row in rows if row["fio"]]


def services_for(request: Request, account: dict) -> AppServices:
    """Сервисы приложения от имени текущего пользователя."""
    return AppServices(
        request.app.state.database,
        user=str(account["login"]),
        role=str(account["role"]),
    )


# --------------------------------------------------------------------- #
#  Страницы
# --------------------------------------------------------------------- #
STYLE = """
body{font-family:system-ui,Segoe UI,Arial,sans-serif;margin:0;background:#eff1f5;color:#4c4f69}
header{background:#1e1e2e;color:#cdd6f4;padding:10px 20px;display:flex;gap:18px;align-items:center}
header a{color:#89b4fa;text-decoration:none}
main{padding:20px;max-width:1200px;margin:0 auto}
table{border-collapse:collapse;width:100%;background:#fff}
th,td{border:1px solid #ccd0da;padding:6px 10px;text-align:left;font-size:14px}
th{background:#e6e9ef}
input,select,textarea{padding:5px;margin:2px 0}
button{padding:6px 14px;border:0;border-radius:4px;background:#1e66f5;color:#fff;cursor:pointer}
.hint{color:#6c6f85;font-size:13px}
.error{color:#d20f39;font-weight:600}
nav{margin-bottom:14px}
form.inline{display:inline}
"""


def escape(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def page(title: str, body: str, account: dict | None = None) -> str:
    """Каркас страницы с меню по роли."""
    menu = ""
    if account is not None:
        links = [
            "<a href='/devices'>Техника</a>",
            "<a href='/users'>Пользователи</a>",
            "<a href='/workplaces'>Рабочие места</a>",
        ]
        if account.get("role") == "admin":
            links.append("<a href='/accounts'>Учётные записи</a>")
        links.append("<a href='/audit'>Журнал</a>")
        menu = (
            "<header><strong>CMDB</strong>"
            + "".join(links)
            + f"<span style='margin-left:auto'>{escape(account['login'])} "
            f"({escape(account['role'])})</span>"
            "<form class='inline' method='post' action='/logout'>"
            "<button>Выйти</button></form></header>"
        )
    return (
        "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
        f"<title>{escape(title)}</title><style>{STYLE}</style></head><body>"
        f"{menu}<main><h1>{escape(title)}</h1>{body}</main></body></html>"
    )


def login_page(error: str = "") -> str:
    body = (
        (f"<p class='error'>{escape(error)}</p>" if error else "")
        + "<form method='post' action='/login'>"
        "<label>Логин<br><input name='login' autofocus></label><br>"
        "<label>Пароль<br><input name='password' type='password'></label><br><br>"
        "<button>Войти</button></form>"
        "<p class='hint'>Первый вход: логин <b>admin</b>, поле пароля пустое. "
        "После входа задайте пароль. Логин один для браузера и для программы: "
        "база общая.</p>"
    )
    return page("Вход", body)


def devices_page(account: dict, rows: list[dict], search: str) -> str:
    cells = "".join(
        "<tr>"
        f"<td><a href='/devices/{escape(row['inventory_no'])}/edit'>"
        f"{escape(row['inventory_no'])}</a></td>"
        f"<td>{escape(row['device_type'])}</td>"
        f"<td>{escape(row['model'])}</td>"
        f"<td>{escape(row['serial_no'])}</td>"
        f"<td>{escape(row['status'])}</td>"
        f"<td>{escape(row['cabinet'])}</td>"
        f"<td>{escape(row['owner'])}</td>"
        f"<td>{escape(row['updated_by'])}</td>"
        "</tr>"
        for row in rows
    )
    scope = department_scope(account)
    hint = (
        "Видно всё: роль администратора."
        if scope is None
        else f"Видно подразделение «{escape(scope) or 'без подразделения'}» и технику без ответственного."
    )
    body = (
        "<p class='hint'>База приложения: техника, пользователи и история "
        "здесь те же, что в программе.</p>"
        f"<p class='hint'>{hint}</p>"
        "<form method='get' action='/devices'>"
        f"<input name='q' value='{escape(search)}' placeholder='номер, модель или серийный номер'>"
        "<button>Найти</button></form>"
        + (
            "<nav><a href='/devices/new'>Добавить технику</a></nav>"
            if can_edit(account)
            else ""
        )
        + "<table><tr><th>Номер</th><th>Вид</th><th>Модель</th><th>Серийный №</th>"
        "<th>Статус</th><th>Кабинет</th><th>Ответственный</th>"
        f"<th>Кто изменил</th></tr>{cells}</table>"
    )
    return page("Техника", body, account)


def device_form(account: dict, item: dict | None, action: str,
                error: str = "", users: list[dict] | None = None,
                title: str = "Техника") -> str:
    item = item or {}
    selected_type = TYPE_BY_ENTITY.get(str(item.get("entity") or ""), "pc")
    options = "".join(
        f"<option value='{value}'"
        f"{' selected' if selected_type == value else ''}>{label}</option>"
        for value, label in DEVICE_TYPES
    )
    owner = str(item.get("owner") or "")
    user_options = "<option value=''></option>" + "".join(
        f"<option value='{escape(row['fio'])}'"
        f"{' selected' if str(row['fio']) == owner else ''}>"
        f"{escape(row['fio'])} ({escape(row['login'])})</option>"
        for row in (users or [])
        if row.get("fio")
    )
    key_field = (
        f"<p><label>Инвентарный номер<br>"
        f"<input name='inventory_no' value='{escape(item.get('inventory_no'))}'></label></p>"
        if not item.get("inventory_no")
        else f"<p><b>{escape(item.get('inventory_no'))}</b> "
        f"<a href='/history/{escape(item.get('inventory_no'))}'>история</a></p>"
    )
    body = (
        (f"<p class='error'>{escape(error)}</p>" if error else "")
        + f"<form method='post' action='{escape(action)}'>"
        f"<input type='hidden' name='version' value='{escape(item.get('valid_from') or '')}'>"
        f"<input type='hidden' name='entity' value='{escape(item.get('entity') or '')}'>"
        + key_field
        + (
            "<p><label>Вид техники<br>"
            f"<select name='device_type'>{options}</select></label></p>"
            if not item.get("inventory_no")
            else f"<p class='hint'>Вид техники: {escape(selected_type)} — вид не меняется правкой.</p>"
        )
        + f"<p><label>Модель<br><input name='model' value='{escape(item.get('model'))}'>"
        "</label></p>"
        f"<p><label>Серийный номер<br><input name='serial_no' "
        f"value='{escape(item.get('serial_no'))}'></label></p>"
        f"<p><label>IP-адрес<br><input name='ip' value='{escape(item.get('ip'))}'>"
        "</label></p>"
        f"<p><label>Ответственный<br><select name='owner'>{user_options}</select></label></p>"
        f"<p><label>Кабинет<br><input name='cabinet' "
        f"value='{escape(item.get('cabinet'))}'></label></p>"
        f"<p><label>Статус<br><input name='status' "
        f"value='{escape(item.get('status') or 'active')}'></label></p>"
        f"<p><label>Комментарий<br><textarea name='comment' rows='3' cols='40'>"
        f"{escape(item.get('comment'))}</textarea></label></p>"
        "<button>Сохранить</button></form>"
        "<p class='hint'>Ответственный выбирается из справочника пользователей. "
        "Если запись изменил другой человек, сохранение остановится.</p>"
    )
    return page(title, body, account)


def users_page(account: dict, rows: list[dict], error: str = "") -> str:
    cells = "".join(
        "<tr>"
        f"<td>{escape(row['login'])}</td>"
        f"<td>{escape(row['fio'])}</td>"
        f"<td>{escape(row['position'])}</td>"
        f"<td>{escape(row['department'])}</td>"
        f"<td>{escape(row['phone'])}</td>"
        f"<td>{escape(row['email'])}</td>"
        "</tr>"
        for row in rows
    )
    form = ""
    if can_edit(account):
        form = (
            "<h2>Новый пользователь</h2>"
            "<form method='post' action='/users'>"
            "<input name='login' placeholder='логин'> "
            "<input name='fio' placeholder='ФИО'> "
            "<input name='position' placeholder='должность'> "
            "<input name='department' placeholder='подразделение'> "
            "<button>Добавить</button></form>"
        )
    body = (
        (f"<p class='error'>{escape(error)}</p>" if error else "")
        + "<table><tr><th>Логин</th><th>ФИО</th><th>Должность</th>"
        f"<th>Подразделение</th><th>Телефон</th><th>Почта</th></tr>{cells}</table>{form}"
    )
    return page("Пользователи", body, account)


def workplaces_page(account: dict, rows: list[dict]) -> str:
    cells = "".join(
        "<tr>"
        f"<td>{escape(row['code'])}</td>"
        f"<td>{escape(row['location'])}</td>"
        f"<td>{escape(row['user_login'])}</td>"
        "</tr>"
        for row in rows
    )
    form = ""
    if can_edit(account):
        form = (
            "<h2>Новое рабочее место</h2>"
            "<form method='post' action='/workplaces'>"
            "<input name='code' placeholder='код, например РМ-0001'> "
            "<input name='location' placeholder='кабинет'> "
            "<input name='user_login' placeholder='логин ответственного'> "
            "<button>Добавить</button></form>"
        )
    body = (
        "<table><tr><th>Код</th><th>Кабинет</th><th>Ответственный</th></tr>"
        f"{cells}</table>{form}"
    )
    return page("Рабочие места", body, account)


def history_page(account: dict, key: str, rows: list[dict]) -> str:
    cells = "".join(
        "<tr>"
        f"<td>{escape(row.get('valid_from'))}</td>"
        f"<td>{escape(row.get('valid_to') or 'сейчас')}</td>"
        f"<td>{escape(row.get('status'))}</td>"
        f"<td>{escape(row.get('model'))}</td>"
        f"<td>{escape(row.get('serial_no'))}</td>"
        f"<td>{escape(row.get('cabinet'))}</td>"
        f"<td>{escape(row.get('owner'))}</td>"
        f"<td>{escape(row.get('created_by'))}</td>"
        "</tr>"
        for row in rows
    )
    body = (
        f"<p class='hint'>Все версии записи «{escape(key)}». Свежие сверху. "
        "Вернуть старую версию можно в программе: «История → Вернуть эту версию».</p>"
        "<table><tr><th>Действует с</th><th>Действует по</th><th>Статус</th>"
        "<th>Модель</th><th>Серийный №</th><th>Кабинет</th>"
        f"<th>Ответственный</th><th>Кто изменил</th></tr>{cells}</table>"
    )
    return page(f"История: {key}", body, account)


def accounts_page(account: dict, rows: list[dict], error: str = "") -> str:
    cells = "".join(
        "<tr>"
        f"<td>{escape(row['login'])}</td>"
        f"<td>{escape(row['full_name'])}</td>"
        f"<td>{escape(row['department'])}</td>"
        f"<td>{escape(ROLE_LABELS.get(str(row['role']), str(row['role'])))}</td>"
        f"<td>{'задан' if row['password_hash'] else 'не задан'}</td>"
        f"<td>{'да' if row['is_active'] else 'нет'}</td>"
        "<td><form class='inline' method='post' "
        f"action='/accounts/{row['id']}/role'>"
        "<select name='role'>"
        + "".join(
            f"<option value='{role}'"
            f"{' selected' if row['role'] == role else ''}>"
            f"{ROLE_LABELS[role]}</option>"
            for role in ROLES
        )
        + "</select><input name='department' "
        f"value='{escape(row['department'] or '')}' placeholder='подразделение'>"
        "<button>Сохранить</button></form></td>"
        "<td><form class='inline' method='post' "
        f"action='/accounts/{row['id']}/password'>"
        "<input name='password' type='password' placeholder='новый пароль'>"
        "<button>Пароль</button></form></td>"
        "</tr>"
        for row in rows
    )
    body = (
        (f"<p class='error'>{escape(error)}</p>" if error else "")
        + "<p class='hint'>Логин один для браузера и для программы. "
        "Пустой пароль значит «вход без пароля»: так приходит первый admin.</p>"
        "<form method='post' action='/accounts'>"
        "<input name='login' placeholder='логин'> "
        "<input name='password' type='password' placeholder='пароль'> "
        "<input name='full_name' placeholder='ФИО'> "
        "<input name='department' placeholder='подразделение'> "
        "<select name='role'>"
        + "".join(f"<option value='{role}'>{ROLE_LABELS[role]}</option>"
                  for role in ROLES)
        + "</select><button>Добавить</button></form>"
        "<table><tr><th>Логин</th><th>ФИО</th><th>Подразделение</th>"
        "<th>Роль</th><th>Пароль</th><th>Вход</th><th></th><th></th></tr>"
        f"{cells}</table>"
    )
    return page("Учётные записи", body, account)


def audit_page(account: dict, rows: list[dict]) -> str:
    cells = "".join(
        "<tr>"
        f"<td>{escape(row['moment'])}</td>"
        f"<td>{escape(row['user_login'])}</td>"
        f"<td>{escape(row['action'])}</td>"
        f"<td>{escape(row['entity'])}</td>"
        f"<td>{escape(row['entity_key'])}</td>"
        f"<td>{escape(row['details'])}</td>"
        "</tr>"
        for row in rows
    )
    body = (
        "<p class='hint'>Журнал приложения: кто, что и когда изменил.</p>"
        "<table><tr><th>Когда</th><th>Кто</th><th>Что</th><th>Таблица</th>"
        f"<th>Ключ</th><th>Изменения</th></tr>{cells}</table>"
    )
    return page("Журнал изменений", body, account)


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

    def guest_or_login(_request: Request):
        return HTMLResponse(login_page())

    def require(request: Request):
        """Текущая учётная запись или ответ со страницей входа."""
        return current_account(request)

    # ------------------------------------------------------------------ #
    #  Служебные
    # ------------------------------------------------------------------ #
    @application.get("/health")
    def health() -> JSONResponse:
        stats = database.stats()
        return JSONResponse(
            {
                "ok": True,
                "database": str(application.state.db_path),
                "schema_version": database.schema_version(),
                "counts": stats,
            }
        )

    # ------------------------------------------------------------------ #
    #  Вход
    # ------------------------------------------------------------------ #
    @application.get("/login", response_class=HTMLResponse)
    def login_form(request: Request):
        if current_account(request) is not None:
            return RedirectResponse("/devices", status_code=303)
        return HTMLResponse(login_page())

    @application.post("/login")
    async def login(request: Request):
        form = await request.form()
        login_text = str(form.get("login") or "").strip().lower()
        password = str(form.get("password") or "")
        account = account_by_login(database, login_text)
        if account is None or not check_password(
            password, account["password_salt"], account["password_hash"]
        ):
            return HTMLResponse(login_page("Неверный логин или пароль."),
                                status_code=401)
        response = RedirectResponse("/devices", status_code=303)
        response.set_cookie(
            COOKIE_NAME,
            make_session(login_text),
            httponly=True,
            samesite="lax",
            max_age=SESSION_TTL,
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
        return RedirectResponse("/devices", status_code=303)

    # ------------------------------------------------------------------ #
    #  Техника
    # ------------------------------------------------------------------ #
    @application.get("/devices", response_class=HTMLResponse)
    def devices_list(request: Request, q: str = ""):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        sql = "SELECT * FROM devices WHERE valid_to IS NULL"
        params: list = []
        owners = visible_owners(database, department_scope(account))
        if owners is not None:
            if owners:
                placeholders = ",".join("?" for _ in owners)
                sql += (
                    " AND (owner IS NULL OR TRIM(owner) = ''"
                    f" OR owner IN ({placeholders}))"
                )
                params.extend(owners)
            else:
                sql += " AND (owner IS NULL OR TRIM(owner) = '')"
        text = str(q or "").strip()
        if text:
            sql += " AND (inventory_no LIKE ? OR model LIKE ? OR serial_no LIKE ?)"
            params.extend([f"%{text}%", f"%{text}%", f"%{text}%"])
        sql += " ORDER BY inventory_no"
        rows = [dict(row) for row in database.query(sql, tuple(params))]
        for row in rows:
            row["updated_by"] = str(row.get("created_by") or "")
        return HTMLResponse(devices_page(account, rows, text))

    @application.get("/devices/new", response_class=HTMLResponse)
    def device_new(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if not can_edit(account):
            return HTMLResponse(page("Нет прав", "<p>Роль «просмотр» не меняет "
                                     "данные.</p>", account), status_code=403)
        users = [dict(row) for row in database.query(
            "SELECT login, fio, department FROM users WHERE valid_to IS NULL"
            " ORDER BY fio")]
        return HTMLResponse(
            device_form(account, None, "/devices", users=users,
                        title="Новая техника")
        )

    @application.post("/devices")
    async def device_create(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if not can_edit(account):
            return HTMLResponse("Нет прав", status_code=403)
        form = await request.form()
        data = _device_values(form)
        data["inventory_no"] = str(form.get("inventory_no") or "").strip()
        device_type = str(form.get("device_type") or "pc")
        entity = ENTITY_BY_TYPE.get(device_type, "computers")
        data["device_type"] = device_type
        users = [dict(row) for row in database.query(
            "SELECT login, fio, department FROM users WHERE valid_to IS NULL"
            " ORDER BY fio")]
        if not data["inventory_no"]:
            return HTMLResponse(
                device_form(account, data, "/devices", "Нужен инвентарный номер.",
                            users, "Новая техника"),
                status_code=400,
            )
        try:
            services_for(request, account).entity_service(entity).create(
                data, str(account["login"])
            )
        except CmdbError as exc:
            return HTMLResponse(
                device_form(account, data, "/devices", str(exc), users,
                            "Новая техника"),
                status_code=400,
            )
        return RedirectResponse("/devices", status_code=303)

    @application.get("/devices/{key}/edit", response_class=HTMLResponse)
    def device_edit(request: Request, key: str):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        item = _device(database, key)
        if item is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        if not _device_visible(database, account, item):
            return HTMLResponse("Запись другого подразделения", status_code=403)
        users = [dict(row) for row in database.query(
            "SELECT login, fio, department FROM users WHERE valid_to IS NULL"
            " ORDER BY fio")]
        return HTMLResponse(
            device_form(account, item, f"/devices/{item['inventory_no']}",
                        users=users, title=f"Техника {item['inventory_no']}")
        )

    @application.post("/devices/{key}")
    async def device_update(request: Request, key: str):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if not can_edit(account):
            return HTMLResponse("Нет прав", status_code=403)
        item = _device(database, key)
        if item is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        if not _device_visible(database, account, item):
            return HTMLResponse("Запись другого подразделения", status_code=403)
        form = await request.form()
        data = _device_values(form)
        expected = str(form.get("version") or "")
        users = [dict(row) for row in database.query(
            "SELECT login, fio, department FROM users WHERE valid_to IS NULL"
            " ORDER BY fio")]
        entity = str(item.get("entity") or "computers")
        try:
            services_for(request, account).entity_service(entity).update(
                str(item["inventory_no"]),
                data,
                str(account["login"]),
                expected_valid_from=expected or None,
            )
        except StaleVersionError:
            fresh = _device(database, key) or item
            return HTMLResponse(
                device_form(
                    account, fresh, f"/devices/{fresh['inventory_no']}",
                    "Запись изменил другой пользователь. Показаны текущие "
                    "значения: проверьте их и сохраните снова.",
                    users, f"Техника {fresh['inventory_no']}",
                ),
                status_code=409,
            )
        except CmdbError as exc:
            return HTMLResponse(
                device_form(account, item, f"/devices/{item['inventory_no']}",
                            str(exc), users,
                            f"Техника {item['inventory_no']}"),
                status_code=400,
            )
        return RedirectResponse("/devices", status_code=303)

    @application.post("/devices/{key}/delete")
    def device_delete(request: Request, key: str):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if account.get("role") != "admin":
            return HTMLResponse("Удаляет только администратор", status_code=403)
        item = _device(database, key)
        if item is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        try:
            services_for(request, account).entity_service(
                str(item["entity"])
            ).soft_delete(str(item["inventory_no"]), str(account["login"]))
        except CmdbError as exc:
            return HTMLResponse(f"Не удалось удалить: {escape(str(exc))}",
                                status_code=400)
        return RedirectResponse("/devices", status_code=303)

    @application.get("/history/{key}", response_class=HTMLResponse)
    def device_history(request: Request, key: str):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        item = _device(database, key)
        if item is None:
            return HTMLResponse("Запись не найдена", status_code=404)
        if not _device_visible(database, account, item):
            return HTMLResponse("Запись другого подразделения", status_code=403)
        rows = services_for(request, account).entity_service(
            str(item["entity"])
        ).get_history(str(item["inventory_no"]))
        return HTMLResponse(
            history_page(account, str(item["inventory_no"]), rows)
        )

    # ------------------------------------------------------------------ #
    #  Пользователи и рабочие места
    # ------------------------------------------------------------------ #
    @application.get("/users", response_class=HTMLResponse)
    def users_list(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        sql = "SELECT * FROM users WHERE valid_to IS NULL"
        params: tuple = ()
        scope = department_scope(account)
        if scope is not None:
            sql += " AND IFNULL(department, '') = ?"
            params = (scope,)
        sql += " ORDER BY login"
        rows = [dict(row) for row in database.query(sql, params)]
        return HTMLResponse(users_page(account, rows))

    @application.post("/users")
    async def user_create(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if not can_edit(account):
            return HTMLResponse("Нет прав", status_code=403)
        form = await request.form()
        login_text = str(form.get("login") or "").strip()
        data = {
            "login": login_text,
            "fio": str(form.get("fio") or "").strip(),
            "position": str(form.get("position") or "").strip(),
            "department": str(form.get("department") or "").strip(),
        }
        if not login_text:
            rows = [dict(row) for row in database.query(
                "SELECT * FROM users WHERE valid_to IS NULL ORDER BY login")]
            return HTMLResponse(
                users_page(account, rows, "Укажите логин."), status_code=400
            )
        try:
            services_for(request, account).users.create(data, str(account["login"]))
        except CmdbError as exc:
            rows = [dict(row) for row in database.query(
                "SELECT * FROM users WHERE valid_to IS NULL ORDER BY login")]
            return HTMLResponse(
                users_page(account, rows, str(exc)), status_code=400
            )
        return RedirectResponse("/users", status_code=303)

    @application.get("/workplaces", response_class=HTMLResponse)
    def workplaces_list(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        rows = [dict(row) for row in database.query(
            "SELECT * FROM workplaces WHERE valid_to IS NULL ORDER BY code")]
        return HTMLResponse(workplaces_page(account, rows))

    @application.post("/workplaces")
    async def workplace_create(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if not can_edit(account):
            return HTMLResponse("Нет прав", status_code=403)
        form = await request.form()
        data = {
            "code": str(form.get("code") or "").strip(),
            "location": str(form.get("location") or "").strip(),
            "user_login": str(form.get("user_login") or "").strip(),
        }
        if data["code"]:
            try:
                services_for(request, account).workplaces.create(
                    data, str(account["login"])
                )
            except CmdbError:
                pass  # ошибку покажет список после обновления
        return RedirectResponse("/workplaces", status_code=303)

    # ------------------------------------------------------------------ #
    #  Учётные записи
    # ------------------------------------------------------------------ #
    @application.get("/accounts", response_class=HTMLResponse)
    def accounts_list(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if account.get("role") != "admin":
            return HTMLResponse(page("Нет прав", "<p>Учётные записи ведёт "
                                     "администратор.</p>", account),
                                status_code=403)
        auth: AuthService = application.state.auth
        return HTMLResponse(accounts_page(account, auth.list_users()))

    @application.post("/accounts")
    async def account_create(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if account.get("role") != "admin":
            return HTMLResponse("Нет прав", status_code=403)
        auth: AuthService = application.state.auth
        form = await request.form()
        login_text = str(form.get("login") or "").strip()
        password = str(form.get("password") or "")
        role = str(form.get("role") or "viewer")
        full_name = str(form.get("full_name") or "").strip()
        department = str(form.get("department") or "").strip()
        try:
            auth.add(login_text, password, role, full_name, department)
        except CmdbError as exc:
            return HTMLResponse(
                accounts_page(account, auth.list_users(), str(exc)),
                status_code=400,
            )
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/role")
    async def account_role(request: Request, account_id: int):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if account.get("role") != "admin":
            return HTMLResponse("Нет прав", status_code=403)
        auth: AuthService = application.state.auth
        form = await request.form()
        role = str(form.get("role") or "")
        department = str(form.get("department") or "").strip()
        try:
            auth.set_role(int(account_id), role)
            if department:
                database.execute(
                    "UPDATE app_users SET department = ? WHERE id = ?",
                    (department, int(account_id)),
                )
            else:
                database.execute(
                    "UPDATE app_users SET department = NULL WHERE id = ?",
                    (int(account_id),),
                )
        except CmdbError as exc:
            return HTMLResponse(
                accounts_page(account, auth.list_users(), str(exc)),
                status_code=400,
            )
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/password")
    async def account_password(request: Request, account_id: int):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        if account.get("role") != "admin" and int(account_id) != int(account["id"]):
            return HTMLResponse("Нет прав", status_code=403)
        auth: AuthService = application.state.auth
        form = await request.form()
        password = str(form.get("password") or "")
        try:
            auth.set_password(int(account_id), password)
        except CmdbError as exc:
            return HTMLResponse(
                accounts_page(account, auth.list_users(), str(exc)),
                status_code=400,
            )
        return RedirectResponse("/accounts", status_code=303)

    # ------------------------------------------------------------------ #
    #  Журнал и API
    # ------------------------------------------------------------------ #
    @application.get("/audit", response_class=HTMLResponse)
    def audit_list(request: Request):
        account = require(request)
        if account is None:
            return guest_or_login(request)
        sql = (
            "SELECT changed_at AS moment, changed_by AS user_login, action,"
            " table_name AS entity, business_key AS entity_key, details"
            " FROM audit_log"
        )
        params: tuple = ()
        if account.get("role") != "admin":
            sql += " WHERE changed_by = ?"
            params = (account["login"],)
        sql += " ORDER BY id DESC LIMIT 500"
        rows = [dict(row) for row in database.query(sql, params)]
        return HTMLResponse(audit_page(account, rows))

    @application.get("/api/devices")
    def api_devices(request: Request):
        account = require(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        sql = "SELECT * FROM devices WHERE valid_to IS NULL"
        params: list = []
        owners = visible_owners(database, department_scope(account))
        if owners is not None:
            if owners:
                placeholders = ",".join("?" for _ in owners)
                sql += (
                    " AND (owner IS NULL OR TRIM(owner) = ''"
                    f" OR owner IN ({placeholders}))"
                )
                params.extend(owners)
            else:
                sql += " AND (owner IS NULL OR TRIM(owner) = '')"
        sql += " ORDER BY inventory_no"
        rows = [dict(row) for row in database.query(sql, tuple(params))]
        return JSONResponse({"items": rows, "count": len(rows)})

    return application


# --------------------------------------------------------------------- #
#  Помощники данных
# --------------------------------------------------------------------- #
def _device(database, key: str) -> dict | None:
    """Актуальная техника по инвентарному номеру из представления devices."""
    row = database.query_one(
        "SELECT * FROM devices WHERE inventory_no = ? AND valid_to IS NULL",
        (str(key or "").strip().upper(),),
    )
    if row is None:
        return None
    item = dict(row)
    item["entity"] = ENTITY_BY_TYPE.get(str(item.get("device_type")), "computers")
    item["inventory_no"] = str(item.get("inventory_no") or key)
    return item


def _device_visible(database, account: dict, item: dict) -> bool:
    """Попадает ли техника в область видимости учётной записи."""
    owners = visible_owners(database, department_scope(account))
    if owners is None:
        return True
    owner = str(item.get("owner") or "").strip()
    return not owner or owner in owners


def _device_values(form) -> dict:
    """Значения формы техники. Пустые строки становятся None."""
    result: dict = {}
    for name in DEVICE_FIELDS:
        value = str(form.get(name) or "").strip()
        result[name] = value or None
    result["status"] = result.get("status") or "active"
    return result


class _Server:
    """Приложение для uvicorn: база открывается при старте, не при импорте.

    Запуск: `python -m uvicorn web.main:app`. Импорт модуля ничего не
    открывает — это важно для тестов.
    """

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
