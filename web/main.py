"""
Веб-версия CMDB: FastAPI поверх базы приложения.

Веб-версия и программа работают с одним файлом SQLite и одними таблицами:
техника, пользователи, рабочие места, история версий, журнал. Отдельного
учёта нет. Работать можно либо в программе, либо в браузере — база одна.

Оформление и набор полей взяты у программы: тема, боковое меню, карточка
фильтров, форма записи из `utils/fields.py`.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlparse

# Запуск как файла: python web/main.py. Корень проекта — в sys.path до web.*.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    from fastapi import Depends, FastAPI, HTTPException, Request
    from fastapi.responses import (
        FileResponse,
        HTMLResponse,
        JSONResponse,
        RedirectResponse,
        Response,
    )
except ModuleNotFoundError:
    # Библиотек ещё нет: ставим их сразу при первом запуске.
    from web.install import ensure_web_dependencies

    _installed, _detail = ensure_web_dependencies()
    if not _installed:
        raise SystemExit(_detail) from None
    from fastapi import Depends, FastAPI, HTTPException, Request
    from fastapi.responses import (
        FileResponse,
        HTMLResponse,
        JSONResponse,
        RedirectResponse,
        Response,
    )

from gui.version import APP_VERSION
from db.attrs import (
    ATTR_EXTRA_FIELDS,
    ATTR_EXTRA_LABELS,
    ATTRS,
    DICT_MENU_CODES,
    DICT_TITLES,
    ENTITY_TYPES,
)
from repositories.audit import record_settings_change
from repositories.auth_events import EVENT_LABELS, EVENT_REQUEST_BLOCKED
from services.license_service import KINDS, display_date as license_date
from repositories.filter_state import FilterStateRepository
from repositories.saved_filters import SavedFilterRepository
from services import AppServices
from services import antivirus
from services.draft_service import DEVICE_DRAFTS
from services.attachment_service import (
    MAX_FILE_BYTES,
    AttachmentService,
    media_type,
)
from services.audit_export import AuditExportService
from services.auth_service import AuthService
from services.backup_service import BackupService
from services.inventory_service import RESULT_LABELS
from services.web_sessions import WebSessionService
from services.report_service import REPORTS, REPORT_LABELS
from db.dialect import normalize_engine
from db.external import driver_hint
from utils import secrets_store
from utils.config import ConfigError, ensure_valid_config, load_config, validate_config
from utils.documents import inventory_protocol
from utils.errors import CmdbError, DatabaseError, StaleVersionError
from utils.timeutil import ISO_FORMAT, parse_iso, to_local_text
from utils.fields import ENTITY_LABELS, ENTITY_LABELS_PLURAL, FIELDS
from utils.help_text import (
    GUIDE_HTML as HELP_GUIDE,
    PORTAL_HTML as HELP_PORTAL,
    WEB_HTML as HELP_WEB,
    developer_html,
)
from utils.numbering import (
    NUMBERING_ENTITIES,
    normalize_prefix,
    number_prefix,
    prefix_is_valid,
)
from utils.validators import EQUIPMENT_LABELS, STATUS_LABELS
from web import access, forms
from web.db import database_path, open_database
from web.security import (
    WebSettings,
    client_address,
    csrf_valid,
    load_settings,
    new_csrf_token,
    origin_allowed,
    plain_http_allowed,
    security_headers,
)
from web.ui import (
    inventory_script,
    filter_script,
    Table,
    card,
    chip,
    error_block,
    esc,
    icon,
    layout,
    login_layout,
    render_table,
)

#: Имя cookie по умолчанию: настройка может задать своё.
COOKIE_NAME = "cmdb_session"
#: Сколько живёт сеанс по умолчанию, секунд (8 часов).
SESSION_TTL = 8 * 3600
#: Ключ управления сервером для запуска с другого компьютера.
ADMIN_TOKEN = os.environ.get("CMDB_WEB_ADMIN_TOKEN", "")

logger = logging.getLogger(__name__)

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
    "mac", "serial_no", "owner", "former_owner", "location", "phone", "email",
    "cabinet", "status",
)
#: Сколько строк показывать за раз.
PAGE_SIZE = 500


def portal_enabled(config=None) -> bool:
    """Включён ли портал заявителя.

    Приоритет: переменная окружения CMDB_PORTAL_ENABLED, затем config.json
    (секция portal.enabled). По умолчанию включён.
    """
    import os
    env = os.environ.get("CMDB_PORTAL_ENABLED")
    if env is not None and str(env).strip() != "":
        return str(env).strip().lower() not in (
            "0", "false", "no", "off", "disabled"
        )
    if config is not None:
        try:
            section = config.section("portal") if hasattr(config, "section") else {}
            if isinstance(section, dict) and "enabled" in section:
                return bool(section.get("enabled"))
        except Exception:  # noqa: BLE001
            pass
    try:
        cfg = load_config()
        section = cfg.section("portal")
        if isinstance(section, dict) and "enabled" in section:
            return bool(section.get("enabled"))
    except Exception:  # noqa: BLE001
        pass
    return True


# --------------------------------------------------------------------- #
#  Сеанс
# --------------------------------------------------------------------- #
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
    """Учётная запись текущего запроса.

    Сеанс лежит на сервере: проверяются подпись, отзыв, абсолютный срок и
    бездействие. Бездействие — 20 минут, у администратора — 15 минут.
    """
    cached = getattr(request.state, "account", None)
    if cached is not None:
        return cached
    state = request.app.state
    settings: WebSettings = state.settings
    session = state.sessions.get(request.cookies.get(settings.cookie_name))
    if session is None:
        return None
    account = account_by_login(state.database, str(session["login"]))
    if account is None:
        state.sessions.revoke(str(session["session_id"]))
        return None
    if state.sessions.is_idle(session, str(account.get("role"))):
        state.sessions.revoke(str(session["session_id"]))
        state.auth.events.add(
            "session_revoked", actor=str(account["login"]),
            target=str(account["login"]),
            details="сеанс закрыт по бездействию",
        )
        return None
    state.sessions.touch(str(session["session_id"]))
    account["session_id"] = str(session["session_id"])
    account["csrf_token"] = str(session.get("csrf_token") or "")
    account.update(state.auth.password_state(account))
    account["db_label"] = str(state.db_path.name)
    request.state.account = account
    request.state.session = session
    return account


def department_scope(account: dict) -> str | None:
    """Подразделение, которым ограничен пользователь. None — видит всё."""
    if account.get("role") == "admin":
        return None
    return str(account.get("department") or "")


def can_edit(account: dict) -> bool:
    """Права на правку: одна точка проверки для всех страниц."""
    return access.can_write(account)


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
def _theme_of(request: Request) -> str:
    """Тема из cookie: light или dark."""
    return "light" if request.cookies.get("cmdb_theme") == "light" else "dark"


def _page(request: Request, account: dict, title: str, body: str,
          active: str = "", subtitle: str = "", status: int = 200,
          actions: str = ""):
    nonce = str(getattr(request.state, "nonce", "") or "")
    return HTMLResponse(
        layout(title, account, body, active, subtitle, nonce,
               theme=_theme_of(request), next_url=str(request.url.path),
               actions=actions),
        status_code=status,
    )


def _denied(account: dict, title: str = "Нет прав", theme: str = "dark"):
    return HTMLResponse(
        layout(title, account,
               "<div class='card'>Роль «просмотр» не меняет данные. "
               "Обратитесь к администратору.</div>", theme=theme),
        status_code=403,
    )


#: Вид техники → подпись (обзор).
OVERVIEW_TYPES = {
    "pc": "ПК",
    "laptop": "Ноутбуки",
    "printer": "Принтеры",
    "monitor": "Мониторы",
    "phone": "Телефоны",
}
#: Таблица журнала → подпись объекта (обзор).
OVERVIEW_TABLES = {
    "workplaces": "Рабочее место",
    "workplaces_data": "Рабочее место",
    "users": "Пользователь",
    "users_data": "Пользователь",
    "devices": "Оборудование",
    "devices_data": "Оборудование",
    "workplace_equipment": "Размещение",
    "workplace_equipment_data": "Размещение",
    "user_equipment": "Выдача",
    "user_equipment_data": "Выдача",
    "software": "Программа",
    "licenses": "Лицензия",
    "service_jobs": "Обслуживание",
    "cartridges": "Картридж",
}
#: Действие журнала → подпись (обзор).
OVERVIEW_ACTIONS = {
    "CREATE": "Создано",
    "UPDATE": "Изменено",
    "DELETE": "Удалено",
    "ATTACH": "Прикреплено",
    "DETACH": "Откреплено",
    "RESTORE": "Восстановлено",
    "MOVE": "Перемещено",
}


#: Вид техники → подписи обзора.
OVERVIEW_GROUPS = (
    ("pc", "ПК"),
    ("laptop", "Ноутбуки"),
    ("monitor", "Мониторы"),
    ("printer", "Принтеры"),
)
OVERVIEW_SECTIONS = {
    "pc": "Компьютеры",
    "laptop": "Ноутбуки",
    "monitor": "Мониторы",
    "printer": "Принтеры",
    "phone": "Телефоны",
}
#: Поле в изменениях → начало описания действия.
OVERVIEW_FIELD_ACTIONS = {
    "status": "Изменён статус",
    "owner": "Назначено ответственное лицо",
    "owner_attr_id": "Назначено ответственное лицо",
    "user_id": "Назначен ответственный",
    "user_login": "Назначен ответственный",
    "model": "Изменена модель",
    "model_attr_id": "Изменена модель",
    "location": "Изменено расположение",
    "location_attr_id": "Изменено расположение",
    "cabinet": "Изменён кабинет",
    "department": "Изменено подразделение",
    "storage_place": "Изменено место хранения",
}
#: Статус → (класс метки, подпись в обзоре).
OVERVIEW_STATUS = {
    "active": ("ok", "В эксплуатации"),
    "storage": ("info", "На складе"),
    "repair": ("warn", "В ремонте"),
}
#: Сколько строк оборудования на странице обзора.
OVERVIEW_PAGE_SIZE = 6
#: Колонки таблицы оборудования: ключ сортировки и заголовок.
OVERVIEW_COLUMNS = (
    ("inventory_no", "Инв. номер"),
    ("device", "Устройство"),
    ("owner", "Ответственный"),
    ("workplace", "Рабочее место"),
    ("status", "Статус"),
    ("changed_at", "Последнее изменение"),
)
#: Цвета сегментов кольцевой диаграммы.
OVERVIEW_CHART_COLORS = (
    "var(--accent)", "#3B82F6", "var(--warn)", "#8B5CF6", "#64748B",
)


def _short_time(value) -> str:
    """Дата изменения для обзора: 15.05.2026, 15:42."""
    try:
        moment = parse_iso(str(value or ""))
        return moment.astimezone().strftime("%d.%m.%Y, %H:%M")
    except (ValueError, TypeError):
        return str(value or "")


def _delta_text(value: int) -> str:
    """Подпись изменения за 7 дней."""
    return f"+{value} за 7 дней" if value > 0 else f"{value} за 7 дней"


def _overview_rows(database, account: dict) -> list[dict]:
    """Строки таблицы оборудования: только актуальные записи."""
    cond, params = scope_sql(database, "devices", department_scope(account))
    labels = {
        str(row["code"]): str(row["label"])
        for row in database.query(
            "SELECT code, label FROM statuses WHERE deleted = 0"
        )
    }
    rows = database.query(
        "SELECT d.device_type, d.inventory_no,"
        " COALESCE(NULLIF(d.model, ''), NULLIF(d.name, ''), '') AS device,"
        " COALESCE(d.owner, '') AS owner,"
        " COALESCE((SELECT wc.value_text"
        "   FROM workplace_equipment_data we"
        "   JOIN workplaces_data wd ON wd.workplace_id = we.workplace_id"
        "     AND wd.valid_to IS NULL"
        "   JOIN attr_workplace_code wc ON wc.id = wd.code_attr_id"
        "   WHERE we.device_id = d.device_id AND we.valid_to IS NULL"
        "   LIMIT 1), '') AS workplace,"
        " d.status, COALESCE(d.is_draft, 0) AS is_draft,"
        " COALESCE((SELECT MAX(a.changed_at) FROM audit_log a"
        "   WHERE a.business_key = d.inventory_no), d.valid_from)"
        "   AS changed_at"
        " FROM devices d WHERE d.valid_to IS NULL"
        " AND COALESCE(d.is_draft, 0) = 0" + cond,
        params,
    )
    result = []
    for row in rows:
        item = dict(row)
        code = str(item.get("status") or "")
        tone, title = OVERVIEW_STATUS.get(
            code, ("muted", labels.get(code, code))
        )
        item["status_label"] = title
        item["status_tone"] = tone
        result.append(item)
    return result


def _overview_delta(database, kind: str, scope_cond: str,
                    scope_params: list) -> int:
    """Изменение показателя за 7 дней по версиям техники."""
    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=7)
    ).strftime(ISO_FORMAT)
    scoped = (
        " AND device_id IN (SELECT device_id FROM devices"
        " WHERE valid_to IS NULL" + scope_cond + ")"
    )
    # Для карточек «Всего», «В эксплуатации» и «В ремонте» черновики не считаем.
    scoped_ready = (
        " AND device_id IN (SELECT device_id FROM devices"
        " WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 0" + scope_cond + ")"
    )
    if kind != "drafts":
        scoped = scoped_ready
    if kind == "total":
        created = database.scalar(
            "SELECT COUNT(*) FROM (SELECT device_id,"
            " MIN(valid_from) AS first_at FROM devices_data WHERE 1 = 1"
            + scoped +
            " GROUP BY device_id) WHERE first_at >= ?",
            (*scope_params, cutoff), default=0,
        )
        removed = database.scalar(
            "SELECT COUNT(*) FROM (SELECT device_id, MAX(row_id) AS rid"
            " FROM devices_data WHERE 1 = 1" + scoped +
            " GROUP BY device_id) x"
            " JOIN devices_data d ON d.row_id = x.rid"
            " WHERE d.valid_to IS NOT NULL AND d.valid_to >= ?",
            (*scope_params, cutoff), default=0,
        )
        return int(created or 0) - int(removed or 0)
    if kind == "drafts":
        field, extra = "is_draft = 1", ()
    else:
        field, extra = "status = ?", (kind,)
    entered = database.scalar(
        "SELECT COUNT(*) FROM devices_data WHERE valid_from >= ? AND " + field
        + scoped, (cutoff, *extra, *scope_params), default=0,
    )
    left = database.scalar(
        "SELECT COUNT(*) FROM devices_data WHERE valid_to IS NOT NULL"
        " AND valid_to >= ? AND " + field + scoped,
        (cutoff, *extra, *scope_params), default=0,
    )
    return int(entered or 0) - int(left or 0)


def _overview_filtered(rows: list[dict], status: str, sort: str,
                       order: str) -> list[dict]:
    """Фильтр и сортировка таблицы оборудования обзора."""
    items = rows
    if status == "draft":
        items = [row for row in items if int(row.get("is_draft") or 0)]
    elif status:
        items = [
            row for row in items if str(row.get("status") or "") == status
        ]
    keys = {key for key, _label in OVERVIEW_COLUMNS}
    key = sort if sort in keys else "inventory_no"
    if key == "status":
        key = "status_label"
    return sorted(
        items,
        key=lambda row: str(row.get(key) or "").lower(),
        reverse=order == "desc",
    )


def _overview_url(sort: str, order: str, status: str, page: int = 1) -> str:
    """Ссылка на обзор с текущими сортировкой, фильтром и страницей."""
    query: dict[str, str] = {}
    if sort and sort != "inventory_no":
        query["sort"] = sort
    if order == "desc":
        query["order"] = "desc"
    if status:
        query["status"] = status
    if page > 1:
        query["page"] = str(page)
    return "/overview" + ("?" + urlencode(query) if query else "")


def _overview_page_numbers(current: int, total: int) -> list[int | None]:
    """Номера страниц для пейджера: края, текущая и соседние."""
    if total <= 7:
        return list(range(1, total + 1))
    pages = sorted({1, total, current - 1, current, current + 1})
    pages = [page for page in pages if 1 <= page <= total]
    result: list[int | None] = []
    previous = 0
    for page in pages:
        if previous and page - previous > 1:
            result.append(None)
        result.append(page)
        previous = page
    return result


def _overview_actions(theme: str, account: dict) -> str:
    """Кнопки заголовка обзора: переключатель темы и добавление."""
    def pill(value: str, icon_name: str, title: str) -> str:
        css = "active" if theme == value else ""
        return (
            f"<a class='{css}' title='{title}' "
            f"href='/theme?theme={value}&next=%2Foverview'>"
            f"{icon(icon_name, 16)}</a>"
        )
    return (
        "<span class='theme-pill'>"
        + pill("light", "sun", "Светлая тема")
        + pill("dark", "moon", "Тёмная тема")
        + "</span>"
    )


def _overview_chart(rows: list[dict]) -> str:
    """Панель «Распределение техники»: кольцевая диаграмма и легенда."""
    total = len(rows)
    counts: dict[str, int] = {}
    for row in rows:
        kind = str(row.get("device_type") or "")
        counts[kind] = counts.get(kind, 0) + 1
    groups = [(label, counts.get(code, 0)) for code, label in OVERVIEW_GROUPS]
    others = total - sum(count for _label, count in groups)
    groups.append(("Прочее", max(0, others)))
    circumference = 2 * 3.141592653589793 * 54
    parts = [
        "<circle cx='75' cy='75' r='54' fill='none' "
        "stroke='var(--surface2)' stroke-width='16'/>"
    ]
    offset = 0.0
    for index, (_label, count) in enumerate(groups):
        if count <= 0 or total <= 0:
            continue
        length = circumference * count / total
        parts.append(
            "<circle cx='75' cy='75' r='54' fill='none' "
            f"stroke='{OVERVIEW_CHART_COLORS[index]}' stroke-width='16' "
            f"stroke-dasharray='{length:.2f} {circumference - length:.2f}' "
            f"stroke-dashoffset='{-offset:.2f}' "
            "transform='rotate(-90 75 75)'/>"
        )
        offset += length
    svg = (
        "<svg viewBox='0 0 150 150' width='150' height='150' role='img' "
        "aria-label='Распределение техники'>" + "".join(parts) +
        f"<text x='75' y='72' text-anchor='middle' font-size='22' "
        f"font-weight='700' fill='var(--text)'>{total}</text>"
        "<text x='75' y='90' text-anchor='middle' font-size='10' "
        "fill='var(--muted)'>ед. техники</text></svg>"
    )
    legend = []
    for index, (label, count) in enumerate(groups):
        share = round(count * 100 / total) if total else 0
        legend.append(
            "<div class='row'>"
            f"<span class='dot c{index}'></span>"
            f"<span class='name'>{esc(label)}</span>"
            f"<span class='val'>{count} ({share}%)</span></div>"
        )
    return (
        "<div class='panel'><div class='title'>Распределение техники</div>"
        f"<div class='ov-chart'>{svg}"
        f"<div class='ov-legend'>{''.join(legend)}</div></div>"
        "<div class='ov-all'><a class='btn' href='/entity/computers'>"
        f"Все категории {icon('right', 14)}</a></div></div>"
    )


def _overview_change_title(row: dict, details: dict) -> tuple[str, str, str]:
    """Текст, иконка и тон строки журнала для «Последних изменений»."""
    table = str(row.get("table_name") or "")
    action = str(row.get("action") or "")
    fields = list(details.keys()) if isinstance(details, dict) else []
    # Черновик мог быть создан или обновлён: подпись важнее действия.
    if "is_draft" in fields:
        value = details.get("is_draft")
        new = (
            value[1]
            if isinstance(value, (list, tuple)) and len(value) > 1
            else value
        )
        if str(new) in ("1", "True", "true"):
            return "Сохранён черновик", "note", "blue"
        if action != "CREATE":
            return "Запись сохранена", "note", "green"
    if action == "CREATE":
        if table in ("devices", "devices_data"):
            return "Добавлено устройство", "computer", "green"
        if table in ("workplaces", "workplaces_data"):
            return "Добавлено рабочее место", "workplace", "green"
        if table in ("users", "users_data"):
            return "Добавлен пользователь", "user", "green"
        return "Создано", "plus", "blue"
    if action == "DELETE":
        return "Удалено", "edit", "orange"
    for field in fields:
        if field == "status":
            return "Изменён статус", "edit", "orange"
        if field in OVERVIEW_FIELD_ACTIONS:
            title = OVERVIEW_FIELD_ACTIONS[field]
            name = "user" if "ответствен" in title else "edit"
            return title, name, "green"
    return "Изменено", "edit", "orange" if fields else "blue"


def _overview_statuses(counts: dict[str, int], total: int) -> str:
    """Карточка «Распределение оборудования по статусам», как в GUI."""
    from utils.validators import STATUS_LABELS as GLOBAL_STATUSES
    labels = dict(GLOBAL_STATUSES)
    codes = ["active", "storage", "repair", "written_off"]
    for code in sorted(counts):
        if code not in codes and code != "deleted":
            codes.append(code)
    rows = []
    for code in codes:
        count = int(counts.get(code, 0) or 0)
        if count <= 0 and code not in labels:
            continue
        share = round(count * 100 / total) if total else 0
        rows.append(
            "<div class='ov-status-row'>"
            f"<span class='name'>{esc(labels.get(code, code))}</span>"
            f"<span class='num'>{count}</span>"
            f"<span class='pct'>{share}%</span></div>"
        )
    body = "".join(rows) or (
        "<p class='muted'>Нет данных о статусах.</p>"
    )
    return (
        "<div class='panel'>"
        "<div class='title'>Распределение оборудования по статусам</div>"
        f"{body}</div>"
    )


def _overview_body(database, account: dict, theme: str = "dark",
                   sort: str = "inventory_no", order: str = "asc",
                   status: str = "", page: int = 1) -> str:
    """Тело страницы «Обзор»: карточки, учёт оборудования, диаграмма."""
    scope = department_scope(account)
    cond, cond_params = scope_sql(database, "devices", scope)
    rows = _overview_rows(database, account)
    stats = database.stats() if hasattr(database, "stats") else {}
    device_rows = database.query(
        "SELECT status FROM devices WHERE valid_to IS NULL" + cond,
        tuple(cond_params),
    )
    equipment_total = len(device_rows)
    status_counts: dict[str, int] = {}
    for item in device_rows:
        code = str(item["status"] or "").strip()
        if code:
            status_counts[code] = status_counts.get(code, 0) + 1
    stock = (status_counts.get("storage", 0)
             + status_counts.get("stock", 0))
    workplaces = int(stats.get("workplaces", 0) or 0)
    users = int(stats.get("users", 0) or 0)
    cards = (
        ("Всего оборудования", equipment_total, "boxes", "blue",
         "ПК, ноутбуки, принтеры, мониторы, телефоны"),
        ("В эксплуатации", status_counts.get("active", 0), "check", "green",
         "Статус «В эксплуатации»"),
        ("На складе", stock, "workplace", "violet", "Статус «На складе»"),
        ("В ремонте", status_counts.get("repair", 0), "wrench", "orange",
         "Статус «В ремонте»"),
        ("Рабочие места", workplaces, "workplace", "blue", ""),
        ("Пользователи", users, "user", "green", ""),
    )
    card_html = ""
    for title, value, icon_name, tone, hint in cards:
        card_html += (
            f"<div class='ov-card' title='{esc(hint)}'>"
            f"<div><div class='t'>{esc(title)}</div>"
            f"<div class='v'>{value}</div></div>"
            f"<span class='badge {tone}'>{icon(icon_name, 22)}</span></div>"
        )

    filtered = _overview_filtered(rows, status, sort, order)
    pages = max(
        1,
        (len(filtered) + OVERVIEW_PAGE_SIZE - 1) // OVERVIEW_PAGE_SIZE,
    )
    page = min(max(1, int(page or 1)), pages)
    start = (page - 1) * OVERVIEW_PAGE_SIZE
    page_rows = filtered[start:start + OVERVIEW_PAGE_SIZE]

    heads = []
    for key, label in OVERVIEW_COLUMNS:
        css = ""
        marker = ""
        next_order = "asc"
        if key == sort:
            css = " class='sorted'"
            marker = " ↑" if order != "desc" else " ↓"
            next_order = "desc" if order != "desc" else "asc"
        href = _overview_url(key, next_order, status, 1)
        heads.append(
            f"<th{css}><a href='{esc(href)}'>{esc(label)}{marker}</a></th>"
        )
    if page_rows:
        body_rows = []
        for row in page_rows:
            kind = str(row.get("device_type") or "")
            icon_name = (
                "computer" if kind in ("pc", "laptop", "monitor") else "device"
            )
            tone = str(row.get("status_tone") or "muted")
            body_rows.append(
                "<tr>"
                f"<td>{esc(row.get('inventory_no') or '')}</td>"
                f"<td><span class='dev'>{icon(icon_name, 16)}"
                f"{esc(row.get('device') or '—')}</span></td>"
                f"<td>{esc(row.get('owner') or '—')}</td>"
                f"<td>{esc(row.get('workplace') or '—')}</td>"
                f"<td><span class='chip {tone}'>"
                f"{esc(row.get('status_label') or '')}</span></td>"
                f"<td>{esc(_short_time(row.get('changed_at')))}</td></tr>"
            )
        rows_html = "".join(body_rows)
    else:
        rows_html = "<tr><td colspan='6' class='dim'>Записей нет.</td></tr>"

    pager = ["<div class='ov-pager'>"]
    if filtered:
        pager.append(
            f"<span class='grow'>Показано {start + 1}–"
            f"{start + len(page_rows)} из {len(filtered)}</span>"
        )
    else:
        pager.append("<span class='grow'>Записей нет</span>")
    prev_href = (
        _overview_url(sort, order, status, page - 1) if page > 1 else "#"
    )
    prev_css = "disabled" if page <= 1 else ""
    pager.append(
        f"<a class='{prev_css}' href='{esc(prev_href)}' "
        f"title='Предыдущая страница'>{icon('left', 14)}</a>"
    )
    for number in _overview_page_numbers(page, pages):
        if number is None:
            pager.append("<span class='pg'>…</span>")
            continue
        href = _overview_url(sort, order, status, number)
        css = "cur" if number == page else ""
        pager.append(f"<a class='{css}' href='{esc(href)}'>{number}</a>")
    next_href = (
        _overview_url(sort, order, status, page + 1) if page < pages else "#"
    )
    next_css = "disabled" if page >= pages else ""
    pager.append(
        f"<a class='{next_css}' href='{esc(next_href)}' "
        f"title='Следующая страница'>{icon('right', 14)}</a></div>"
    )

    filter_names = (
        ("", "Все устройства"),
        ("active", "В эксплуатации"),
        ("storage", "На складе"),
        ("repair", "В ремонте"),
        ("draft", "Черновики"),
    )
    filter_links = "".join(
        f"<a class='{'active' if status == value else ''}' "
        f"href='{esc(_overview_url(sort, order, value, 1))}'>"
        f"{esc(label)}</a>"
        for value, label in filter_names
    )
    export_query = {"sort": sort, "order": order}
    if status:
        export_query["status"] = status
    export_href = "/overview/export?" + urlencode(export_query)
    tools = (
        "<div class='tools'>"
        f"<details class='ov-menu'><summary class='btn'>"
        f"{icon('filter', 14)}Фильтры</summary>"
        f"<div class='ov-menu-body'>{filter_links}</div></details>"
        f"<a class='btn' href='{esc(export_href)}'>"
        f"{icon('download', 14)}Экспорт</a>"
        f"<details class='ov-menu'><summary class='btn' "
        f"title='Другие действия'>{icon('dots', 16)}</summary>"
        "<div class='ov-menu-body'>"
        "<a href='/entity/computers'>Открыть «ПК»</a>"
        "<a href='/audit'>Журнал изменений</a>"
        "</div></details></div>"
    )

    table_panel = (
        "<div class='panel'>"
        f"<div class='ov-panel-head'>"
        f"<div class='title'>Учёт оборудования</div>{tools}</div>"
        "<div class='table-wrap'><table class='ov-table'><thead><tr>"
        + "".join(heads)
        + "</tr></thead><tbody>" + rows_html + "</tbody></table></div>"
        + "".join(pager) + "</div>"
    )
    from repositories.auth_events import EVENT_LABELS
    from utils.diff import describe_action
    changes_rows = []
    for row in database.query(
        "SELECT changed_at, changed_by, table_name, business_key, action"
        " FROM audit_log ORDER BY id DESC LIMIT 8"
    ):
        item = dict(row)
        table = str(item.get("table_name") or "")
        changes_rows.append([
            esc(_short_time(item.get("changed_at"))),
            esc(OVERVIEW_TABLES.get(table, table)),
            esc(str(item.get("business_key") or "")),
            esc(describe_action(str(item.get("action") or ""))),
            esc(str(item.get("changed_by") or "")),
        ])
    changes_body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
        for row in changes_rows
    ) or "<tr><td colspan='5' class='dim'>Изменений пока нет.</td></tr>"
    changes_panel = (
        "<div class='panel'><div class='title'>Последние изменения</div>"
        "<div class='table-wrap'><table class='ov-table'><thead><tr>"
        "<th>Когда</th><th>Объект</th><th>Ключ</th><th>Действие</th>"
        "<th>Кто</th></tr></thead><tbody>" + changes_body +
        "</tbody></table></div></div>"
    )
    actions_rows = []
    for row in database.query(
        "SELECT occurred_at, event_type, actor, target, details"
        " FROM auth_events ORDER BY event_id DESC LIMIT 8"
    ):
        item = dict(row)
        event_type = str(item.get("event_type") or "")
        actions_rows.append([
            esc(_short_time(item.get("occurred_at"))),
            esc(str(item.get("actor") or item.get("target") or "")),
            esc(EVENT_LABELS.get(event_type, event_type)),
            esc(str(item.get("target") or item.get("details") or "")),
        ])
    actions_body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
        for row in actions_rows
    ) or ("<tr><td colspan='4' class='dim'>Действий пользователей "
          "пока нет.</td></tr>")
    actions_panel = (
        "<div class='panel'><div class='title'>Последние действия пользователей</div>"
        "<div class='table-wrap'><table class='ov-table'><thead><tr>"
        "<th>Когда</th><th>Кто</th><th>Действие</th><th>Объект</th>"
        "</tr></thead><tbody>" + actions_body +
        "</tbody></table></div></div>"
    )
    quick = ""
    if can_edit(account):
        quick = (
            "<div class='panel'><div class='title'>Быстрые действия</div>"
            "<div class='ov-quick'>"
            "<a class='btn btn-primary' href='/entity/computers/new/form'>"
            "Добавить компьютер</a>"
            "<a class='btn' href='/entity/laptops/new/form'>"
            "Добавить ноутбук</a>"
            "<a class='btn' href='/entity/printers/new/form'>Принтер</a>"
            "<a class='btn' href='/entity/monitors/new/form'>Монитор</a>"
            "<a class='btn' href='/entity/phones/new/form'>Телефон</a>"
            "<a class='btn' href='/entity/users/new/form'>"
            "Добавить пользователя</a>"
            "<a class='btn' href='/entity/workplaces/new/form'>"
            "Добавить рабочее место</a></div></div>"
        )
    return (
        f"<div class='ov-cards'>{card_html}</div>"
        "<div class='ov-bottom'>" + _overview_chart(rows)
        + _overview_statuses(status_counts, equipment_total) + "</div>"
        + table_panel
        + "<div class='ov-bottom' style='margin-top:12px'>"
        + changes_panel + actions_panel + "</div>"
        + ("<div style='margin-top:12px'>" + quick + "</div>" if quick else "")
    )


def _draft_rows(database, account: dict) -> list[dict]:
    """Черновики всех разделов с учётом видимости подразделения."""
    scope = department_scope(account)
    items: list[dict] = []
    cond, params = scope_sql(database, "computers", scope)
    for row in database.query(
        "SELECT device_type, inventory_no,"
        " COALESCE(NULLIF(TRIM(model), ''), NULLIF(TRIM(name), ''), '')"
        "   AS title, status, valid_from AS changed_at"
        " FROM devices WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 1"
        + cond,
        params,
    ):
        entity, section = DEVICE_DRAFTS.get(
            str(row["device_type"] or ""), ("computers", "ПК")
        )
        items.append({
            "entity": entity, "section": section,
            "key": str(row["inventory_no"] or ""),
            "title": str(row["title"] or "—"),
            "status": str(row["status"] or ""),
            "changed_at": str(row["changed_at"] or ""),
        })
    cond, params = scope_sql(database, "workplaces", scope)
    for row in database.query(
        "SELECT code, location, status, valid_from AS changed_at"
        " FROM workplaces WHERE valid_to IS NULL"
        " AND IFNULL(is_draft, 0) = 1" + cond,
        params,
    ):
        items.append({
            "entity": "workplaces", "section": "Рабочие места",
            "key": str(row["code"] or ""),
            "title": str(row["location"] or "—"),
            "status": str(row["status"] or ""),
            "changed_at": str(row["changed_at"] or ""),
        })
    cond, params = scope_sql(database, "users", scope)
    for row in database.query(
        "SELECT login, fio, status, valid_from AS changed_at"
        " FROM users WHERE valid_to IS NULL"
        " AND IFNULL(is_draft, 0) = 1" + cond,
        params,
    ):
        items.append({
            "entity": "users", "section": "Пользователи",
            "key": str(row["login"] or ""),
            "title": str(row["fio"] or "—"),
            "status": str(row["status"] or ""),
            "changed_at": str(row["changed_at"] or ""),
        })
    items.sort(key=lambda item: item["changed_at"], reverse=True)
    return items


def _drafts_body(database, account: dict) -> str:
    """Список черновиков: открыть карточку и дописать запись."""
    items = _draft_rows(database, account)
    rows = []
    for item in items:
        entity = str(item["entity"])
        key = str(item["key"])
        status = str(item.get("status") or "")
        rows.append([
            esc(item.get("section") or ""),
            f"<a href='/entity/{esc(entity)}/{esc(key)}'>{esc(key)}</a>",
            esc(item.get("title") or "—"),
            esc(STATUS_LABELS.get(status, status)),
            esc(_short_time(item.get("changed_at"))),
        ])
    note = (
        "<div class='panel'><p class='muted'>Неполные записи хранятся "
        "отдельно и не попадают в свои разделы. Откройте черновик, "
        "заполните поля и нажмите «Сохранить» — запись перейдёт в свой "
        "раздел. Кнопка «Сохранить черновик» оставляет запись здесь."
        "</p></div>"
    )
    return note + render_table(Table(
        ["Раздел", "Номер", "Название", "Статус", "Изменено"], rows,
        foot=f"Черновиков: {len(rows)}", empty="Черновиков нет.",
    ))


def _format_details(raw) -> str:
    """Изменения из журнала: «поле: было → стало» вместо сырого JSON."""
    text = "" if raw is None else str(raw).strip()
    if not text:
        return ""
    try:
        parsed = json.loads(text)
    except ValueError:
        return text
    if not isinstance(parsed, dict):
        return text
    parts = []
    for name, value in parsed.items():
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            old, new = value[0], value[1]
        else:
            old, new = None, value
        old_text = "" if old is None else str(old)
        new_text = "" if new is None else str(new)
        parts.append(f"{name}: {old_text} → {new_text}")
    return "; ".join(parts)


def _login_or_none(request: Request):
    return current_account(request)


def _login_redirect() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


# --------------------------------------------------------------------- #
#  Приложение
# --------------------------------------------------------------------- #
_FORM_RE = re.compile(r"(<form[^>]*method=['\"]post['\"][^>]*>)", re.I)
_CSRF_SKIP_ACTIONS = ("/login", "/logout", "/forgot-password")


def _inject_csrf(text: str, token: str) -> str:
    """Вставляет номер формы во все POST-формы страницы.

    Номер привязан к сеансу и лежит на сервере. Вставка в одном месте — все
    формы защищены, в том числе формы, добавленные позже.
    """
    if not token or "<form" not in text:
        return text
    field = ("<input type='hidden' name='csrf_token'"
             f" value='{esc(token)}'>")

    def add(match: re.Match) -> str:
        tag = match.group(1)
        if any(f"'{action}'" in tag or f"\"{action}\"" in tag
               for action in _CSRF_SKIP_ACTIONS):
            return tag
        return tag + field

    return _FORM_RE.sub(add, text, count=500)


def _client_address(request: Request) -> str:
    """Адрес клиента: для журнала входов.

    `X-Forwarded-For` учитывается только от доверенного прокси из настроек.
    Иначе заголовок может подставить кто угодно.
    """
    peer = str(request.client.host) if request.client else ""
    settings: WebSettings = request.app.state.settings
    return client_address(
        peer, request.headers.get("x-forwarded-for", ""),
        settings.trusted_proxies,
    )


def _origin_ok(request: Request) -> bool:
    """Совпадает ли источник запроса с адресом сервера."""
    settings: WebSettings = request.app.state.settings
    extra: tuple[str, ...] = ()
    if settings.public_url:
        host = urlparse(settings.public_url).hostname
        extra = (host,) if host else ()
    return origin_allowed(
        request.headers.get("origin", ""),
        request.headers.get("referer", ""),
        request.headers.get("host", ""),
        extra,
    )


def _blocked(request: Request, account: dict | None, path: str,
            details: str) -> None:
    """Пишет отказ в журнал событий."""
    request.app.state.auth.events.add(
        EVENT_REQUEST_BLOCKED, actor=str((account or {}).get("login") or ""),
        target=path, address=_client_address(request), details=details,
    )


def run_daily_backup(service: BackupService) -> dict | None:
    """Создаёт ежедневную копию, если она ещё не сделана за сутки."""
    if not service.is_due():
        return None
    return service.create("daily")


async def _daily_backup_loop(application: FastAPI) -> None:
    """Фоновая задача веб-сервера: копия раз в сутки."""
    while True:
        try:
            result = await asyncio.to_thread(
                run_daily_backup, application.state.backup
            )
            if result:
                logger.info("Ежедневная копия создана: %s", result.get("path"))
        except Exception as exc:  # noqa: BLE001 - копия не должна ронять сервер
            logger.warning("Ежедневная копия не создана: %s", exc)
        await asyncio.sleep(3600)


def create_app(path: str | None = None,
               settings: WebSettings | None = None) -> FastAPI:
    """Собирает приложение. path — файл базы приложения (для проверки)."""
    config = load_config()
    if settings is None:
        problems = validate_config(config)
        if problems:
            raise ConfigError(
                "config.json содержит ошибки. Исправьте файл и запустите "
                "сервер снова:\n- " + "\n- ".join(problems)
            )
        settings = load_settings(config)
    secrets_store.log_plaintext_warning(config, logger)

    async def request_guard(request: Request) -> None:
        """Одна проверка на каждый изменяющий запрос.

        Подделка форм: номер из сеанса плюс совпадение Origin/Referer с
        адресом сервера. Вход и выход проверять не нужно — сеанса ещё нет.
        """
        if request.method.upper() in access.READ_ONLY_METHODS:
            return
        path = request.url.path
        # Остановка сервера — только по ключу программы, без сеанса.
        if path == "/api/server/stop":
            return
        # Источник проверяется у каждого POST, включая вход и выход.
        if not _origin_ok(request):
            _blocked(request, None, path,
                     "Origin/Referer не совпадает с адресом сервера")
            raise HTTPException(status_code=403, detail="Запрос отклонён")
        if path in ("/login", "/logout", "/forgot-password"):
            return
        account = current_account(request)
        if account is None:
            _blocked(request, None, path, "изменение без входа в систему")
            raise HTTPException(status_code=403, detail="Запрос отклонён")
        token_value = str(request.headers.get("x-csrf-token") or "")
        if not token_value:
            form = await request.form()
            token_value = str(form.get(settings.csrf_field) or "")
        if not csrf_valid(str(account.get("csrf_token") or ""),
                           token_value):
            _blocked(request, account, path, "неверный номер формы (CSRF)")
            raise HTTPException(status_code=403, detail="Запрос отклонён")

    application = FastAPI(
        title="CMDB web", docs_url=None, redoc_url=None, openapi_url=None,
        dependencies=[Depends(request_guard)],
    )
    try:
        database = open_database(path)
    except Exception as exc:  # noqa: BLE001 - ошибка подключения без пароля
        raw_section = config.section("database") if hasattr(config, "section") else {}
        secret_values = [
            str((raw_section or {}).get("password") or ""),
            str(os.environ.get(secrets_store.ENV_VAR) or ""),
        ]
        text = secrets_store.sanitize(str(exc), secret_values)
        logger.error("Не удалось открыть базу данных: %s", text)
        raise DatabaseError(text) from None
    application.state.settings = settings
    application.state.config = config
    application.state.database = database
    application.state.db_path = (
        database.target if getattr(database, "is_external", False)
        else database_path(path)
    )
    sessions = WebSessionService(
        database, settings.secret, settings.idle_minutes,
        settings.admin_idle_minutes, settings.absolute_hours,
    )
    application.state.sessions = sessions
    auth = AuthService(
        database, iterations=settings.password_iterations,
        revoke_sessions=sessions.revoke_login,
    )
    auth.ensure_bootstrap()
    application.state.auth = auth
    # Вложения с квотой, копии и выгрузка журнала: для /health и /server.
    application.state.attachments = AttachmentService(
        database, "web", settings.attachments_quota_mb
    )
    application.state.backup = BackupService(
        database, encrypt=settings.backup_encrypt,
        encryption=settings.backup_encryption,
        key_file=(Path(settings.backup_key_file)
                  if settings.backup_key_file else None),
    )
    application.state.audit_export = AuditExportService(database)
    application.state.health_token = settings.health_token

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        """Фоновые задачи: ежедневная копия базы и вложений."""
        task = None
        if settings.backup_daily:
            task = asyncio.create_task(_daily_backup_loop(application))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()

    application.router.lifespan_context = lifespan

    @application.middleware("http")
    async def security_middleware(request: Request, call_next):
        """Заголовки безопасности, HTTPS и обязательная смена пароля."""
        nonce = new_csrf_token()
        request.state.nonce = nonce
        https = request.url.scheme == "https"
        host = request.url.hostname or ""
        # Без TLS HTTP разрешён только для локального адреса (127.0.0.1, ::1,
        # localhost). По сети сервер обслуживает запросы только по HTTPS.
        if not https and not plain_http_allowed(request.url.path, host):
            if settings.https_only and settings.ssl_certfile:
                return RedirectResponse(
                    str(request.url.replace(scheme="https")), status_code=307
                )
            return JSONResponse(
                {"detail": "Служба работает только по HTTPS. "
                           "Настройте сертификат и ключ в config.json."},
                status_code=403,
            )
        account = current_account(request)
        if account is not None and str(account.get("role")) == "requester":
            if not portal_enabled(config):
                return HTMLResponse(
                    "Портал заявителя отключён.", status_code=403,
                )
            # Роль заявителя: только портал самообслуживания.
            path = request.url.path
            allowed_prefixes = (
                "/portal", "/api/portal", "/login", "/logout", "/password",
                "/forgot-password", "/keyword", "/theme", "/health",
                "/help", "/favicon.ico", "/attachment/",
            )
            if not path.startswith(allowed_prefixes):
                body = (
                    "<div class='card'>Роль «Заявитель» открывает только "
                    "портал самообслуживания. Реестр CMDB и чужие заявки "
                    "недоступны.</div>"
                )
                return HTMLResponse(
                    layout("Доступ ограничен", account, body, "/portal",
                           "", nonce, theme="dark"),
                    status_code=403,
                )
        if account is not None and (
            account.get("must_change_password")
            or account.get("password_expired")
        ):
            allowed_paths = ("/password", "/logout", "/login", "/health",
                             "/favicon.ico")
            if request.url.path not in allowed_paths:
                return RedirectResponse("/password", status_code=303)
        response = await call_next(request)
        content = b""
        async for chunk in getattr(response, "body_iterator", []):
            content += chunk
        if "text/html" in str(response.headers.get("content-type") or ""):
            if account is not None:
                content = _inject_csrf(
                    content.decode("utf-8", "replace"),
                    str(account.get("csrf_token") or ""),
                ).encode("utf-8")
        headers = {name: value for name, value in response.headers.items()
                   if name.lower() not in ("content-length", "content-type")}
        headers.update(security_headers(nonce, https))
        result = Response(content=content, status_code=response.status_code,
                         headers=headers,
                         media_type=response.headers.get("content-type"))
        for name, value in response.headers.items():
            if name.lower() in ("content-disposition", "location", "set-cookie",
                                "allow"):
                result.headers[name] = value
        return result

    # ------------------------------------------------------------------ #
    #  Служебные
    # ------------------------------------------------------------------ #
    @application.get("/favicon.ico")
    def favicon():
        """Иконка вкладки браузера: та же, что у программы и EXE."""
        path = Path(__file__).resolve().parent.parent / "assets" / "cmdb.ico"
        if not path.exists():
            return Response(status_code=204)
        return FileResponse(str(path), media_type="image/x-icon")

    @application.get("/health")
    def health(request: Request) -> JSONResponse:
        """Короткий ответ без входа; подробности — за входом или по ключу."""
        token = str(request.headers.get("x-cmdb-token") or "")
        allowed = bool(
            (ADMIN_TOKEN and token
             and hmac.compare_digest(token, ADMIN_TOKEN))
            or (application.state.health_token and token
                and hmac.compare_digest(token, application.state.health_token))
        )
        account = current_account(request)
        if not allowed and (account is None or account.get("role") != "admin"):
            return JSONResponse({"ok": True, "version": APP_VERSION})
        usage = application.state.attachments.usage()
        folder = application.state.attachments.folder
        try:
            free = shutil.disk_usage(application.state.db_path.parent).free
        except OSError:  # pragma: no cover - диск недоступен
            free = 0
        return JSONResponse(
            {
                "ok": True,
                "version": APP_VERSION,
                "database": str(application.state.db_path),
                "schema_version": database.schema_version(),
                "counts": database.stats(),
                "disk_free_mb": free // (1024 * 1024),
                "attachments": {
                    "path": str(folder),
                    "exists": folder.is_dir(),
                    "writable": os.access(folder, os.W_OK),
                    "files": usage["files"],
                    "bytes": usage["bytes"],
                    "quota_mb": usage["quota_mb"],
                    "percent": usage["percent"],
                },
                "last_backup": application.state.backup.last(),
                "antivirus": {"available": antivirus.available()},
                "audit_export": application.state.audit_export.last(),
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
                if getattr(database, "engine", "sqlite") == "sqlite":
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
        nonce = str(getattr(request.state, "nonce", "") or "")
        return HTMLResponse(login_layout(
            _login_body(next_url=next), nonce, theme=_theme_of(request)
        ))

    @application.post("/login")
    async def login(request: Request):
        """Вход: проверка пароля, блокировка перебора и серверный сеанс."""
        form = await request.form()
        login_text = str(form.get("login") or "").strip().lower()
        password = str(form.get("password") or "")
        next_url = str(form.get("next") or "")
        address = _client_address(request)
        # Хеш и пауза — в отдельном потоке: вход не блокирует других.
        account = await asyncio.to_thread(
            auth.authenticate, login_text, password, address, True
        )
        if account is None:
            nonce = str(getattr(request.state, "nonce", "") or "")
            return HTMLResponse(
                login_layout(_login_body("Неверный логин или пароль.",
                                        next_url), nonce,
                             theme=_theme_of(request)),
                status_code=401,
            )
        token, _session = sessions.create(
            login_text, address, request.headers.get("user-agent", ""),
            str(account.get("role") or "viewer"),
        )
        flags = auth.password_state(account)
        target = next_url if next_url.startswith("/") else "/overview"
        if str(account.get("role")) == "requester":
            if not portal_enabled(config):
                nonce = str(getattr(request.state, "nonce", "") or "")
                return HTMLResponse(
                    login_layout(
                        _login_body("Портал заявителя отключён.", next_url),
                        nonce, theme=_theme_of(request)),
                    status_code=403,
                )
            target = "/portal"
        if flags["must_change_password"] or flags["password_expired"]:
            target = "/password"
        response = RedirectResponse(target, status_code=303)
        # Secure — только при HTTPS. На локальном HTTP (127.0.0.1) браузер
        # не примет cookie с Secure, и вход не сработает.
        response.set_cookie(
            settings.cookie_name, token, httponly=True, samesite="lax",
            secure=request.url.scheme == "https",
            max_age=settings.absolute_hours * 3600, path="/",
        )
        return response

    @application.get("/forgot-password", response_class=HTMLResponse)
    def forgot_form(request: Request):
        """Страница сброса забытого пароля по ключевому слову."""
        nonce = str(getattr(request.state, "nonce", "") or "")
        return HTMLResponse(login_layout(
            _forgot_body(), nonce, theme=_theme_of(request)
        ))

    @application.post("/forgot-password")
    async def forgot_save(request: Request):
        """Сброс пароля: логин, ключевое слово и новый пароль."""
        form = await request.form()
        login_text = str(form.get("login") or "").strip().lower()
        keyword = str(form.get("keyword") or "")
        new = str(form.get("new_password") or "")
        repeat = str(form.get("repeat_password") or "")
        nonce = str(getattr(request.state, "nonce", "") or "")
        error = ""
        if new != repeat:
            error = "Новый пароль и повтор не совпадают."
        else:
            try:
                await asyncio.to_thread(
                    auth.reset_password_by_keyword, login_text, keyword, new,
                    _client_address(request),
                )
            except CmdbError as exc:
                error = str(exc)
        if error:
            return HTMLResponse(
                login_layout(_forgot_body(error, login_text), nonce,
                             theme=_theme_of(request)),
                status_code=400,
            )
        return HTMLResponse(login_layout(
            _login_body("Пароль сброшен. Войдите с новым паролем."), nonce,
            theme=_theme_of(request),
        ))

    @application.post("/keyword")
    async def keyword_save(request: Request):
        """Пользователь задаёт своё ключевое слово для сброса пароля."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        form = await request.form()
        keyword = str(form.get("keyword") or "")
        error = ""
        try:
            auth.set_reset_keyword(
                str(account["login"]), keyword, actor=str(account["login"])
            )
        except CmdbError as exc:
            error = str(exc)
        if error:
            return _page(
                request, account, "Смена пароля",
                _password_body(account, error), "/password", status=400,
            )
        return RedirectResponse("/password", status_code=303)

    @application.post("/logout")
    def logout(request: Request):
        """Выход отзывает сеанс на сервере, а не только чистит cookie."""
        token = request.cookies.get(settings.cookie_name)
        session = sessions.get(token)
        if session is not None:
            sessions.revoke(str(session["session_id"]))
            auth.register_logout(str(session["login"]), _client_address(request))
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(settings.cookie_name)
        return response

    @application.get("/password", response_class=HTMLResponse)
    def password_form(request: Request, error: str = ""):
        """Смена своего пароля. Обязательна при первом входе и после сброса."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        return _page(
            request, account, "Смена пароля", _password_body(account, error),
            "/password", "Пароль меняется только здесь, вход — с новым паролем.",
            status=400 if error else 200,
        )

    @application.post("/password")
    async def password_save(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        form = await request.form()
        old = str(form.get("old_password") or "")
        new = str(form.get("new_password") or "")
        repeat = str(form.get("repeat_password") or "")
        forced = bool(account.get("must_change_password")
                      or account.get("password_expired"))
        error = ""
        if new != repeat:
            error = "Новый пароль и повтор не совпадают."
        else:
            try:
                auth.change_own_password(
                    str(account["login"]), "" if forced else old, new,
                    force=forced,
                    except_id=str(account.get("session_id") or ""),
                )
            except CmdbError as exc:
                error = str(exc)
        if error:
            return _page(
                request, account, "Смена пароля",
                _password_body(account, error), "/password", status=400,
            )
        return RedirectResponse("/search", status_code=303)

    @application.get("/help", response_class=HTMLResponse)
    def help_page(request: Request):
        """Справка в вебе: администратору — полная, заявителю — портал."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if str(account.get("role")) == "requester":
            body = (
                "<div class='help'>"
                + card("Портал заявителя", HELP_PORTAL) + "</div>"
                + "<div class='help'>"
                + card("Разработчик", developer_html(APP_VERSION)) + "</div>"
            )
        else:
            portal_card = (
                "<div class='help'>"
                + card("Портал заявителя", HELP_PORTAL) + "</div>"
            ) if portal_enabled(config) else ""
            body = (
                "<div class='help'>"
                + card("Программа: руководство администратора", HELP_GUIDE) + "</div>"
                + "<div class='help'>"
                + card("Веб-версия: руководство администратора", HELP_WEB) + "</div>"
                + portal_card
                + "<div class='help'>"
                + card("Разработчик", developer_html(APP_VERSION)) + "</div>"
            )
        return _page(request, account, "Справка", body, "/help")

    @application.get("/", response_class=HTMLResponse)
    def root(request: Request):
        account = current_account(request)
        if account is None:
            return RedirectResponse("/login", status_code=303)
        if str(account.get("role")) == "requester":
            return RedirectResponse("/portal", status_code=303)
        return RedirectResponse("/overview", status_code=303)

    @application.get("/theme")
    def theme_toggle(request: Request, next: str = "/overview",
                     theme: str = ""):
        """Переключает светлую и тёмную тему: выбор хранится в cookie."""
        current = _theme_of(request)
        target = next if next.startswith("/") and not next.startswith("//") else "/overview"
        if theme in ("light", "dark"):
            chosen = theme
        else:
            chosen = "dark" if current == "light" else "light"
        response = RedirectResponse(target, status_code=303)
        response.set_cookie(
            "cmdb_theme", chosen,
            max_age=365 * 24 * 3600, samesite="lax", path="/",
        )
        return response

    # ------------------------------------------------------------------ #
    #  Обзор
    # ------------------------------------------------------------------ #
    @application.get("/overview", response_class=HTMLResponse)
    def overview_page(request: Request, sort: str = "inventory_no",
                      order: str = "asc", status: str = "", page: int = 1):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        theme = _theme_of(request)
        return _page(
            request, account, "Обзор",
            _overview_body(database, account, theme, sort, order, status, page),
            "/overview", "Сводка по оборудованию, рабочим местам и пользователям",
            actions=_overview_actions(theme, account),
        )

    @application.get("/overview/export")
    def overview_export(request: Request, sort: str = "inventory_no",
                        order: str = "asc", status: str = ""):
        """Выгрузка списка оборудования из обзора в CSV."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        rows = _overview_filtered(
            _overview_rows(database, account), status, sort, order
        )
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";")
        writer.writerow([
            "Инв. номер", "Вид техники", "Устройство", "Ответственный",
            "Рабочее место", "Статус", "Последнее изменение",
        ])
        for row in rows:
            kind = str(row.get("device_type") or "")
            writer.writerow([
                row.get("inventory_no") or "",
                OVERVIEW_SECTIONS.get(kind, kind),
                row.get("device") or "",
                row.get("owner") or "",
                row.get("workplace") or "",
                row.get("status_label") or "",
                _short_time(row.get("changed_at")),
            ])
        name = (
            "overview_devices_"
            f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        )
        return Response(
            "\ufeff" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={name}"},
        )

    # ------------------------------------------------------------------ #
    #  Поиск
    # ------------------------------------------------------------------ #
    @application.get("/search", response_class=HTMLResponse)
    def search_page(request: Request, q: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        text = str(q or "").strip()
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
            empty="Ничего не найдено.",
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
    #  Черновики
    # ------------------------------------------------------------------ #
    @application.get("/drafts", response_class=HTMLResponse)
    def drafts_page(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        return _page(
            request, account, "Черновики",
            _drafts_body(database, account), "/drafts",
            "Неполные записи, сохранённые отдельно от своих разделов.",
        )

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
        saved_repo = SavedFilterRepository(database)
        save_name = str(request.query_params.get("save_name") or "").strip()
        if save_name and values:
            saved_repo.save(entity, login, save_name, values)
            return RedirectResponse(f"/entity/{entity}", status_code=303)
        rows = _entity_rows(database, account, entity, values)
        return _page(
            request, account, ENTITY_LABELS_PLURAL.get(
                entity, forms.entity_label(entity) + "ы"
            ),
            _list_body(database, entity, rows, values, account,
                       saved=saved_repo.list(entity, login)),
            f"/entity/{entity}",
            "Список, фильтры и переход в карточку записи.",
        )

    @application.get("/entity/{entity}/labels", response_class=HTMLResponse)
    def entity_labels(request: Request, entity: str):
        """Печать наклеек списка (как кнопка «Печать → Наклейки» в программе)."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        from utils.labels import label_url, render_labels
        try:
            public_url = str(load_config().value("web", "public_url", "") or "")
        except Exception:  # noqa: BLE001
            public_url = ""
        key_name = forms.key_field(entity)
        rows = []
        for row in _entity_rows(database, account, entity, {}):
            key = str(row.get(key_name) or "")
            rows.append({
                "number": key,
                "title": str(row.get("model") or row.get("fio") or
                             row.get("name") or row.get("code") or ""),
                "serial": str(row.get("serial_no") or row.get("inventory_no") or ""),
                "url": label_url(public_url, key) if public_url else key,
            })
        return HTMLResponse(render_labels(
            rows, ENTITY_LABELS_PLURAL.get(entity, entity)
        ))

    @application.get("/entity/{entity}/{key}/document", response_class=HTMLResponse)
    def entity_document(request: Request, entity: str, key: str):
        """Печатный документ записи (акт, паспорт, лист рабочего места)."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        from utils.documents import build_record_document
        try:
            _name, content = build_record_document(
                services_for(request, account), entity, key
            )
        except Exception as exc:  # noqa: BLE001 - показываем причину
            return HTMLResponse(esc(str(exc)), status_code=400)
        return HTMLResponse(content)

    @application.get("/entity/{entity}/at-date", response_class=HTMLResponse)
    def entity_at_date(request: Request, entity: str, date: str = ""):
        """Срез списка на дату по истории SCD2."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        date = str(date or request.query_params.get("date") or "").strip()
        key_name = forms.key_field(entity)
        view = forms.view_name(entity)
        condition, params = scope_sql(database, entity, department_scope(account))
        body = (
            f"<form method='get' action='/entity/{entity}/at-date' class='actions'>"
            f"<label>Дата <input type='date' name='date' value='{esc(date)}'></label>"
            " <button class='btn btn-primary'>Показать</button> "
            f"<a class='btn' href='/entity/{entity}'>К списку</a></form>"
        )
        if date:
            stamp = date + "T23:59:59Z"
            rows = database.query(
                f"SELECT * FROM {view} WHERE valid_from <= ? "
                "AND (valid_to IS NULL OR valid_to > ?)" + condition +
                f" ORDER BY {key_name}",
                tuple([date, stamp] + list(params)),
            )
            columns = ["Ключ"] + [item.label for item in FIELDS[entity]]
            table_rows = []
            for row in rows:
                key = str(row[key_name] or "")
                cells = [f"<a href='/entity/{entity}/{esc(key)}'>{esc(key)}</a>"]
                cells += [esc(_value_text(item.name, row[item.name]))
                          for item in FIELDS[entity]]
                table_rows.append(cells)
            body += render_table(Table(
                columns, table_rows, empty=f"На {date} записей нет."
            ))
        return _page(request, account,
                     f"Состояние на дату — {ENTITY_LABELS_PLURAL.get(entity, entity)}",
                     body, f"/entity/{entity}")

    @application.get("/entity/{entity}/export.xlsx")
    def entity_export_xlsx(request: Request, entity: str):
        """Выгрузка списка в Excel (как «Экспорт → Excel» в программе)."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        import tempfile
        from utils.export import ExportUnavailable, export_workbook
        values = forms.filter_values(request.query_params)
        if not values:
            values = FilterStateRepository(database).get(
                entity, str(account.get("login") or "")
            )
        rows = _entity_rows(database, account, entity, values)
        fields = list(FIELDS.get(entity, ()))
        key_name = forms.key_field(entity)
        columns = [("__key__", "Ключ")] + [(f.name, f.label) for f in fields]
        data_rows = []
        for row in rows:
            item = {"__key__": str(row.get(key_name) or "")}
            for f in fields:
                item[f.name] = _value_text(f.name, row.get(f.name))
            data_rows.append(item)
        handle = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
        temp_path = Path(handle.name)
        handle.close()
        try:
            export_workbook(
                temp_path,
                [(ENTITY_LABELS_PLURAL.get(entity, entity), columns, data_rows)],
            )
            content = temp_path.read_bytes()
        except ExportUnavailable as exc:
            return HTMLResponse(esc(str(exc)), status_code=503)
        finally:
            try:
                temp_path.unlink()
            except OSError:
                pass
        filename = f"{entity}.xlsx"
        return Response(
            content=content,
            media_type=("application/vnd.openxmlformats-officedocument."
                        "spreadsheetml.sheet"),
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    @application.get("/entity/{entity}/import", response_class=HTMLResponse)
    def entity_import_form(request: Request, entity: str):
        """Импорт CSV/Excel/ODS (как кнопка «Импорт» в программе)."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        if not can_edit(account):
            return _denied(account)
        body = (
            f"<p class='actions'><a class='btn btn-ghost' "
            f"href='/entity/{entity}'>К списку</a></p>"
            f"<form method='post' action='/entity/{entity}/import' "
            "enctype='multipart/form-data' class='card'>"
            "<div class='grid'><div><label>Файл CSV, Excel или ODS</label>"
            "<input type='file' name='file' accept='.csv,.txt,.xlsx,.xlsm,.ods' "
            "required></div></div>"
            "<div class='actions'><label style='display:flex;gap:6px;"
            "align-items:center'><input type='checkbox' name='update_existing' "
            "value='1'> Обновлять существующие записи</label></div>"
            "<p class='muted'>Первая строка — заголовки. Колонки сопоставляются "
            "с полями раздела по названиям. Строки с ошибками не загружаются.</p>"
            "<div class='actions'><button class='btn btn-primary'>Загрузить"
            "</button></div></form>"
        )
        return _page(request, account,
                     f"Импорт: {ENTITY_LABELS_PLURAL.get(entity, entity)}",
                     body, f"/entity/{entity}")

    @application.post("/entity/{entity}/import", response_class=HTMLResponse)
    async def entity_import(request: Request, entity: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        if not can_edit(account):
            return _denied(account)
        import tempfile
        from utils.importer import (
            ImportFileError, apply_rows, map_columns, missing_required,
            prepare_rows, read_sheets,
        )
        form = await request.form()
        upload = form.get("file")
        if upload is None or not getattr(upload, "filename", ""):
            return _page(request, account, "Импорт",
                         error_block("Выберите файл для импорта.") +
                         f"<p><a class='btn' href='/entity/{entity}/import'>Назад</a></p>",
                         f"/entity/{entity}", status=400)
        filename = str(upload.filename or "file.csv")
        suffix = Path(filename).suffix.lower() or ".csv"
        handle = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
        temp_path = Path(handle.name)
        try:
            content = await upload.read()
            handle.write(content)
            handle.close()
            sheets = read_sheets(temp_path)
        except (ImportFileError, OSError, ValueError) as exc:
            try:
                handle.close()
            except Exception:  # noqa: BLE001
                pass
            return _page(request, account, "Импорт",
                         error_block(str(exc)) +
                         f"<p><a class='btn' href='/entity/{entity}/import'>Назад</a></p>",
                         f"/entity/{entity}", status=400)
        finally:
            try:
                temp_path.unlink()
            except OSError:
                pass
        table = sheets[0][1] if sheets else []
        if not table:
            return _page(request, account, "Импорт",
                         error_block("Файл пустой: нет строк для загрузки.") +
                         f"<p><a class='btn' href='/entity/{entity}/import'>Назад</a></p>",
                         f"/entity/{entity}", status=400)
        headers = list(table[0])
        mapping = map_columns(entity, headers)
        missing = missing_required(entity, mapping)
        if missing:
            names = ", ".join(f"«{field.label}»" for field in missing)
            return _page(request, account, "Импорт",
                         error_block("В файле нет обязательных колонок: " + names +
                                     ". Переименуйте заголовки и повторите импорт.") +
                         f"<p><a class='btn' href='/entity/{entity}/import'>Назад</a></p>",
                         f"/entity/{entity}", status=400)
        update = str(form.get("update_existing") or "") in ("1", "true", "on")
        service = services_for(request, account).entity_service(entity)
        rows = prepare_rows(entity, headers, table, service,
                            mapping=mapping, update_existing=update)
        result = apply_rows(service, rows, update_existing=update)
        errors = "".join(f"<li>{esc(text)}</li>" for text in result.errors[:15])
        body = (
            "<p>" + chip(f"Создано: {result.imported}", "ok") +
            " " + chip(f"Обновлено: {result.updated}", "ok") +
            " " + chip(f"Пропущено: {result.skipped}", "warn") + "</p>" +
            (f"<div class='card'><div class='title'>Ошибки</div><ul>{errors}</ul>"
             "</div>" if errors else "") +
            f"<p class='actions'><a class='btn btn-primary' "
            f"href='/entity/{entity}'>К списку</a> "
            f"<a class='btn' href='/entity/{entity}/import'>Импортировать ещё"
            "</a></p>"
        )
        return _page(request, account,
                     f"Импорт: {ENTITY_LABELS_PLURAL.get(entity, entity)}",
                     body, f"/entity/{entity}")

    @application.get("/entity/{entity}/bulk", response_class=HTMLResponse)
    def entity_bulk_form(request: Request, entity: str, error: str = ""):
        """Массовые операции: правка поля и групповые действия."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        if not can_edit(account):
            return _denied(account)
        from utils.fields import ENTITY_EQUIPMENT_TYPE
        fields = list(FIELDS[entity])
        key_name = forms.key_field(entity)
        rows = _entity_rows(database, account, entity, {})
        check_rows = []
        for row in rows:
            key = str(row.get(key_name) or "")
            cells = [
                f"<input type='checkbox' name='key' value='{esc(key)}' "
                "aria-label='Выбрать запись'",
                f"<a href='/entity/{entity}/{esc(key)}'>{esc(key)}</a>",
            ]
            cells += [esc(_value_text(item.name, row.get(item.name)))
                      for item in fields[:3]]
            check_rows.append(cells)
        field_options = "".join(
            f"<option value='{esc(item.name)}'>{esc(item.label)}</option>"
            for item in fields
        )
        group_options = ""
        if entity in ENTITY_EQUIPMENT_TYPE:
            group_options = (
                "<option value='place'>Поставить на рабочее место</option>"
                "<option value='unplace'>Снять с рабочего места</option>"
                "<option value='assign'>Выдать пользователю</option>"
                "<option value='unassign'>Снять выдачу</option>"
                "<option value='status'>Сменить статус</option>"
            )
        body = (
            error_block(error) +
            f"<p class='actions'><a class='btn btn-ghost' "
            f"href='/entity/{entity}'>К списку</a></p>" +
            render_table(Table(
                ["Выбор", "Ключ"] + [item.label for item in fields[:3]],
                check_rows,
                empty="Нет записей для массовых операций.",
            )) +
            f"<form method='post' action='/entity/{entity}/bulk'>" +
            "<div class='grid'>"
            "<div><label>Операция</label><select name='operation'>"
            "<option value='edit'>Изменить поле у выбранных</option>"
            f"{group_options}</select></div>"
            f"<div><label>Поле для правки</label><select name='field'>"
            f"{field_options}</select></div>"
            "<div><label>Значение</label><input name='value' "
            "placeholder='новое значение или код'></div></div>"
            "<p class='muted'>Для групповых операций: место — код РМ "
            "(например РМ-001), пользователь — логин, статус — код статуса.</p>"
            "<div class='actions'><button class='btn btn-primary'>"
            "Выполнить</button></div></form>"
        )
        return _page(request, account,
                     f"Массовые операции: {ENTITY_LABELS_PLURAL.get(entity, entity)}",
                     body, f"/entity/{entity}")

    @application.post("/entity/{entity}/bulk", response_class=HTMLResponse)
    async def entity_bulk(request: Request, entity: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        keys = [str(item) for item in form.getlist("key") if str(item).strip()]
        if not keys:
            return RedirectResponse(
                f"/entity/{entity}/bulk?error=" + quote("Не выбрано ни одной записи."),
                status_code=303,
            )
        operation = str(form.get("operation") or "edit")
        value = str(form.get("value") or "")
        services = services_for(request, account)
        login = str(account["login"])
        done = 0
        errors: list[str] = []
        if operation == "edit":
            field_name = str(form.get("field") or "")
            field_names = {item.name for item in FIELDS[entity]}
            if field_name not in field_names:
                return RedirectResponse(
                    f"/entity/{entity}/bulk?error=" + quote("Неизвестное поле."),
                    status_code=303,
                )
            service = services.entity_service(entity)
            for key in keys:
                try:
                    _row_id, changed = service.update(
                        key, {field_name: value}, login
                    )
                    if changed:
                        done += 1
                except CmdbError as exc:
                    errors.append(f"{key}: {exc}")
        else:
            try:
                done, errors = services.bulk.apply(entity, keys, operation, value)
            except CmdbError as exc:
                errors = [str(exc)]
        errors_html = "".join(f"<li>{esc(text)}</li>" for text in errors[:15])
        body = (
            "<p>" + chip(f"Выполнено: {done}", "ok") + " " +
            chip(f"Ошибок: {len(errors)}", "warn" if errors else "ok") + "</p>" +
            (f"<div class='card'><div class='title'>Не удалось</div>"
             f"<ul>{errors_html}</ul></div>" if errors else "") +
            f"<p class='actions'><a class='btn btn-primary' "
            f"href='/entity/{entity}'>К списку</a> "
            f"<a class='btn' href='/entity/{entity}/bulk'>Ещё раз</a></p>"
        )
        return _page(request, account, "Массовые операции", body,
                     f"/entity/{entity}")

    @application.get("/entity/users/transfer", response_class=HTMLResponse)
    @application.get("/entity/users/{key}/transfer", response_class=HTMLResponse)
    def users_transfer_form(request: Request, key: str = ""):
        return _users_transfer_page(request, key)

    @application.post("/entity/users/transfer", response_class=HTMLResponse)
    @application.post("/entity/users/{key}/transfer", response_class=HTMLResponse)
    async def users_transfer(request: Request, key: str = ""):
        return await _users_transfer_run(request, key)

    @application.get("/entity/{entity}/export.csv")
    def entity_export(request: Request, entity: str):
        """Выгрузка списка раздела в CSV с учётом текущих фильтров."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        values = forms.filter_values(request.query_params)
        if not values:
            values = FilterStateRepository(database).get(
                entity, str(account.get("login") or "")
            )
        rows = _entity_rows(database, account, entity, values)
        fields = [item for item in FIELDS.get(entity, ())]
        key_name = forms.key_field(entity)
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";")
        writer.writerow(["Ключ"] + [item.label for item in fields])
        for row in rows:
            writer.writerow(
                [str(row.get(key_name) or "")]
                + [_value_text(item.name, row.get(item.name)) for item in fields]
            )
        filename = f"{entity}.csv"
        return Response(
            content=buffer.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    # ------------------------------------------------------------------ #
    #  Карточка записи
    # ------------------------------------------------------------------ #
    @application.get("/entity/{entity}/{key}", response_class=HTMLResponse)
    def entity_card(request: Request, entity: str, key: str, error: str = ""):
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
            _card_body(request, account, entity, record, error),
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
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        choices = forms.form_fields(database, entity) + forms.link_choices(
            database, entity
        )
        form = await request.form()
        values = forms.parse_form(form, choices)
        draft = str(form.get("draft") or "") in ("1", "true", "on")
        key_name = forms.key_field(entity)
        key = str(values.get(key_name) or "").strip().upper()
        login = str(account["login"])
        app_services = services_for(request, account)
        service = app_services.entity_service(entity)
        if draft and not key:
            prefix = number_prefix(request.app.state.config, entity)
            key = service.repo.next_key(prefix)
            values[key_name] = key
        if not key:
            return _page(
                request, account, "Новая запись",
                error_block("Укажите номер записи.")
                + forms.form_html(f"/entity/{entity}",
                                  _with_values(choices, values),
                                  submit="Сохранить", drafts=True),
                f"/entity/{entity}", status=400,
            )
        responsible_error = _resolve_responsible(
            app_services, entity, values, login
        )
        if responsible_error:
            return _page(
                request, account, "Новая запись",
                error_block(responsible_error)
                + forms.form_html(f"/entity/{entity}",
                                  _with_values(choices, values),
                                  submit="Сохранить", drafts=True),
                f"/entity/{entity}", status=400,
            )
        try:
            service.create(values, login, draft=draft)
        except CmdbError as exc:
            return _page(
                request, account, "Новая запись",
                error_block(str(exc))
                + forms.form_html(f"/entity/{entity}",
                                  _with_values(choices, values),
                                  submit="Сохранить", drafts=True),
                f"/entity/{entity}", status=400,
            )
        link_errors = _apply_links(service, entity, key, values, login)
        target = f"/entity/{entity}/{key}"
        if link_errors:
            target += "?error=" + quote("; ".join(link_errors))
        return RedirectResponse(target, status_code=303)

    @application.get("/entity/{entity}/new/form", response_class=HTMLResponse)
    def entity_new_form(request: Request, entity: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        if entity not in FIELDS:
            return HTMLResponse("Раздел не найден", status_code=404)
        choices = forms.form_fields(database, entity) + forms.link_choices(
            database, entity
        )
        return _page(
            request, account, "Новая запись: " + forms.entity_label(entity),
            error_block("")
            + forms.form_html(f"/entity/{entity}", choices, submit="Создать",
                              drafts=True),
            f"/entity/{entity}",
            "Пустые поля можно не заполнять: их проверит программа. "
            "Неполную запись можно сохранить черновиком.",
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
        draft = str(form.get("draft") or "") in ("1", "true", "on")
        expected = str(form.get("version") or "")
        action = f"/entity/{entity}/{record[forms.key_field(entity)]}"
        login = str(account["login"])
        app_services = services_for(request, account)
        service = app_services.entity_service(entity)
        responsible_error = _resolve_responsible(
            app_services, entity, values, login
        )
        if responsible_error:
            return _page(
                request, account, "Не сохранено",
                error_block(responsible_error)
                + forms.form_html(action, _with_values(choices, values),
                                  drafts=True),
                f"/entity/{entity}", status=400,
            )
        try:
            service.update(
                str(record[forms.key_field(entity)]), values, login,
                expected_valid_from=expected or None, draft=draft,
            )
        except StaleVersionError:
            fresh = _record(database, account, entity, key) or record
            return _page(
                request, account, "Запись изменилась",
                error_block("Запись изменил другой пользователь. Проверьте "
                            "текущие значения и сохраните снова.")
                + forms.form_html(action, _edit_fields(database, entity, fresh),
                                  drafts=True),
                f"/entity/{entity}", status=409,
            )
        except CmdbError as exc:
            return _page(
                request, account, "Не сохранено",
                error_block(str(exc))
                + forms.form_html(action, _with_values(choices, values),
                                  drafts=True),
                f"/entity/{entity}", status=400,
            )
        link_errors = _apply_links(
            service, entity, str(record[forms.key_field(entity)]), values, login
        )
        target = action
        if link_errors:
            target += "?error=" + quote("; ".join(link_errors))
        return RedirectResponse(target, status_code=303)

    @application.post("/entity/{entity}/{key}/delete")
    def entity_delete(request: Request, entity: str, key: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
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
            # Размер проверяется и здесь: форма может обмануть браузер.
            written = 0
            with open(temp_name, "wb") as target:
                while True:
                    chunk = upload.file.read(64 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_FILE_BYTES:
                        raise ValueError("Файл больше предела")
                    target.write(chunk)
            services_for(request, account).attachments.add(
                entity, str(record[forms.key_field(entity)]), temp_name,
                caption, str(account["login"]),
                file_name=str(upload.filename),
            )
        except (CmdbError, ValueError):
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
        """Скачивание только своей записи: чужое выглядит как отсутствующее."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        row = database.query_one(
            "SELECT entity, entity_key, file_name, av_status, created_by"
            " FROM attachments WHERE attachment_id = ?", (int(attachment_id),),
        )
        if row is None:
            return HTMLResponse("Вложение не найдено", status_code=404)
        entity = str(row["entity"])
        if entity == "tickets":
            # Вложения тикетов: заявитель видит только свои заявки.
            if str(account.get("role")) == "requester" and not portal_enabled(config):
                return HTMLResponse("Вложение не найдено", status_code=404)
            if str(account.get("role")) == "requester":
                ticket = services_for(request, account).itsm.portal_ticket(
                    str(row["entity_key"]), str(account["login"])
                )
                if ticket is None:
                    return HTMLResponse("Вложение не найдено", status_code=404)
            elif access.denied(account, "read"):
                return HTMLResponse("Вложение не найдено", status_code=404)
            record: object = True
        else:
            record = _record(database, account, entity, str(row["entity_key"]))
        if record is None:
            return HTMLResponse("Вложение не найдено", status_code=404)
        status = str(row["av_status"] or antivirus.STATUS_PENDING)
        if status != antivirus.STATUS_CLEAN:
            if status == antivirus.STATUS_INFECTED:
                return HTMLResponse(
                    "Вложение заражено и не отдаётся.", status_code=403
                )
            # Пока антивирус недоступен (например, Linux), свои файлы
            # отдаются только автору и администратору.
            if antivirus.available():
                return HTMLResponse(
                    "Вложение не проверено антивирусом. "
                    "Скачивание запрещено до окончания проверки.",
                    status_code=403,
                )
            author = str(row["created_by"] or "") == str(
                account.get("login") or ""
            )
            if not author and str(account.get("role")) != "admin":
                return HTMLResponse(
                    "Вложение не проверено антивирусом. Пока проверка "
                    "недоступна, его могут скачать только автор и "
                    "администратор.",
                    status_code=403,
                )
        service = services_for(request, account).attachments
        try:
            path = service.path(int(attachment_id))
        except CmdbError:
            return HTMLResponse("Вложение не найдено", status_code=404)
        name = quote(str(row["file_name"] or path.name), safe="")
        return FileResponse(
            str(path), media_type=media_type(path.suffix),
            headers={
                "Content-Disposition":
                    f"attachment; filename*=UTF-8''{name}",
            },
        )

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
            + inventory_script(str(getattr(request.state, "nonce", "") or ""))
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
                    nonce=str(getattr(request.state, "nonce", "") or ""),
                    theme=_theme_of(request),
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
        ) + inventory_script(str(getattr(request.state, "nonce", "") or ""))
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
    def _assigned_text(value) -> str:
        """Момент установки лицензии: ДД/ММ/ГГГГ ЧЧ:ММ, как в программе."""
        text = str(value or "").strip()
        if not text:
            return ""
        try:
            return parse_iso(text).astimezone().strftime("%d/%m/%Y %H:%M")
        except ValueError:
            return text

    def _web_mask_key(value) -> str:
        """Маскирует ключ лицензии для тех, кому он не виден."""
        text = str(value or "").strip()
        if not text:
            return ""
        if len(text) <= 4:
            return "•" * len(text)
        return "•" * (len(text) - 4) + text[-4:]

    def _software_form(item: dict | None) -> str:
        """Карточка программы: как окно «Программа» в приложении."""
        values = item or {}
        title = (f"Изменение программы: {values.get('name')}"
                 if item else "Новая программа")
        action = f"/software/{item['software_id']}" if item else "/software"
        kind = str(values.get("kind") or "other")
        options = "".join(
            f"<option value='{esc(value)}'"
            f"{' selected' if value == kind else ''}>{esc(label)}</option>"
            for value, label in KINDS
        )
        return (
            f"<div class='card'><div class='title'>{esc(title)}</div>"
            f"<form method='post' action='{action}' class='grid'>"
            "<div><label>Название *</label>"
            f"<input name='name' value='{esc(values.get('name') or '')}'"
            " placeholder='Например: Windows 11 Pro' required></div>"
            "<div><label>Изготовитель</label>"
            f"<input name='vendor' value='{esc(values.get('vendor') or '')}'"
            " placeholder='Например: Microsoft'></div>"
            f"<div><label>Вид</label><select name='kind'>{options}</select></div>"
            "<div><label>Примечание</label>"
            f"<input name='notes' value='{esc(values.get('notes') or '')}'"
            " placeholder='Необязательно'></div>"
            "<div class='actions' style='grid-column:1/-1'>"
            "<button class='btn btn-primary'>Сохранить</button>"
            "<a class='btn btn-ghost' href='/software'>Отмена</a>"
            "</div></form></div>"
        )

    def _license_form(software: list[dict], item: dict | None,
                      software_id: int = 0) -> str:
        """Карточка лицензии: как окно «Лицензия» в приложении."""
        values = item or {}
        title = (f"Изменение лицензии: {values.get('software')}"
                 if item else "Новая лицензия")
        action = (f"/licenses/{item['license_id']}" if item else "/licenses")
        current = int(values.get("software_id") or software_id or 0)
        options = []
        for program in software:
            program_id = int(program["software_id"])
            label = str(program.get("name") or "")
            if program.get("vendor"):
                label += f" ({program['vendor']})"
            options.append(
                f"<option value='{program_id}'"
                f"{' selected' if program_id == current else ''}>"
                f"{esc(label)}</option>"
            )
        seats = values.get("seats")
        seats_text = str(1 if seats is None else seats)
        until = license_date(str(values.get("valid_until") or ""))
        purchase = str(values.get("purchase_date") or "")
        hidden = (f"<input type='hidden' name='purchase_date' "
                  f"value='{esc(purchase)}'>" if item else "")
        cancel = (f"/software?license={item['license_id']}" if item
                  else "/software")
        return (
            f"<div class='card'><div class='title'>{esc(title)}</div>"
            f"<form method='post' action='{action}' class='grid'>{hidden}"
            "<div><label>Программа *</label>"
            f"<select name='software_id' required>{''.join(options)}</select></div>"
            "<div><label>Ключ</label>"
            "<input name='license_key' placeholder='Необязательно'"
            f" value='{esc(values.get('license_key') or '')}'></div>"
            "<div><label>Оплачено мест</label>"
            f"<input name='seats' type='number' min='0' value='{esc(seats_text)}'>"
            "</div>"
            "<div><label>Действует до</label>"
            "<input name='valid_until' placeholder='ДД/ММ/ГГГГ'"
            f" value='{esc(until)}'></div>"
            "<div><label>Примечание</label>"
            "<input name='notes' placeholder='Необязательно'"
            f" value='{esc(values.get('notes') or '')}'></div>"
            "<p class='hint-line muted' style='grid-column:1/-1'>"
            "Дата срока — в виде ДД/ММ/ГГГГ. Пустая дата — без срока.</p>"
            "<div class='actions' style='grid-column:1/-1'>"
            "<button class='btn btn-primary'>Сохранить</button>"
            f"<a class='btn btn-ghost' href='{cancel}'>Отмена</a>"
            "</div></form></div>"
        )

    def _assign_form(item: dict, device_type: str,
                     numbers: list[str]) -> str:
        """Карточка «Установить лицензию на устройство»: как в приложении."""
        license_id = int(item["license_id"])
        types = "".join(
            f"<option value='{code}'"
            f"{' selected' if code == device_type else ''}>{label}</option>"
            for code, label in EQUIPMENT_LABELS.items()
        )
        hints = "".join(
            f"<option value='{esc(number)}'></option>" for number in numbers
        )
        if numbers:
            hint = (f"Свободных номеров: {len(numbers)}. "
                    "Выберите устройство из списка.")
        else:
            hint = ("Устройств этого вида в базе нет. "
                    "Добавьте технику или введите номер.")
        return (
            "<div class='card'><div class='title'>"
            "Установить лицензию на устройство</div>"
            "<p class='foot'>"
            f"{esc(item.get('software'))} · свободно мест: "
            f"{esc(item.get('free'))}</p>"
            "<form method='get' action='/software' class='grid'>"
            f"<input type='hidden' name='assign' value='{license_id}'>"
            "<div><label>Вид техники</label>"
            f"<select name='device_type' data-submit>{types}</select></div>"
            "</form>"
            f"<form method='post' action='/licenses/{license_id}/assign' "
            "class='grid'>"
            f"<input type='hidden' name='device_type' value='{esc(device_type)}'>"
            "<div><label>Инвентарный номер</label>"
            "<input name='inventory_no' list='device_numbers' "
            "placeholder='Выберите из списка или введите' required>"
            f"<datalist id='device_numbers'>{hints}</datalist></div>"
            f"<p class='hint-line muted' style='grid-column:1/-1'>{esc(hint)}</p>"
            "<div class='actions' style='grid-column:1/-1'>"
            "<button class='btn btn-primary'>Установить</button>"
            f"<a class='btn btn-ghost' href='/software?license={license_id}'>"
            "Отмена</a>"
            "</div></form></div>"
        )

    def _type_options(device_type: str) -> str:
        """Выпадающий список видов техники."""
        return "".join(
            f"<option value='{code}'"
            f"{' selected' if code == device_type else ''}>{esc(label)}</option>"
            for code, label in EQUIPMENT_LABELS.items()
        )

    def _license_options(licenses: list[dict], current: int = 0) -> str:
        """Выпадающий список лицензий с маской ключа и свободными местами."""
        options = []
        for entry in licenses:
            license_id = int(entry["license_id"])
            key = _web_mask_key(entry.get("license_key")) or "без ключа"
            label = (f"{entry.get('software') or ''} — {key} "
                     f"(свободно {entry.get('free')})")
            options.append(
                f"<option value='{license_id}'"
                f"{' selected' if license_id == current else ''}>"
                f"{esc(label)}</option>"
            )
        return "".join(options)

    def _device_input(device_type: str, numbers: list[str]) -> str:
        """Подсказка и список номеров для поля инвентарного номера."""
        hints = "".join(
            f"<option value='{esc(number)}'></option>" for number in numbers
        )
        if numbers:
            hint = (f"Доступных номеров: {len(numbers)}. "
                    "Выберите устройство из списка.")
        else:
            hint = ("Устройств этого вида в базе нет. "
                    "Добавьте технику или введите номер.")
        return (
            "<div><label>Инвентарный номер</label>"
            "<input name='inventory_no' list='device_numbers' "
            "placeholder='Выберите из списка или введите' required>"
            f"<datalist id='device_numbers'>{hints}</datalist></div>"
            f"<p class='hint-line muted' style='grid-column:1/-1'>{esc(hint)}</p>"
        )

    def _new_assign_form(licenses: list[dict], device_type: str,
                         numbers: list[str]) -> str:
        """Установка лицензии, когда лицензия ещё не выбрана."""
        return (
            "<div class='card'><div class='title'>"
            "Установить лицензию на устройство</div>"
            "<form method='get' action='/software' class='grid'>"
            "<input type='hidden' name='new_assign' value='1'>"
            "<div><label>Вид техники</label>"
            f"<select name='device_type' data-submit>"
            f"{_type_options(device_type)}</select></div></form>"
            "<form method='post' action='/license-devices/assign' class='grid'>"
            "<div><label>Программа и лицензия *</label>"
            f"<select name='license_id' required>"
            f"{_license_options(licenses)}</select></div>"
            f"<input type='hidden' name='device_type' value='{esc(device_type)}'>"
            + _device_input(device_type, numbers)
            + "<div class='actions' style='grid-column:1/-1'>"
            "<button class='btn btn-primary'>Установить</button>"
            "<a class='btn btn-ghost' href='/software'>Отмена</a>"
            "</div></form></div>"
        )

    def _edit_assign_form(assignment: dict, licenses: list[dict],
                          device_type: str, numbers: list[str],
                          cancel: str) -> str:
        """Изменение установки: лицензия и устройство."""
        current = int(assignment.get("license_id") or 0)
        number = str(assignment.get("inventory_no") or "")
        hints = "".join(
            f"<option value='{esc(item)}'></option>" for item in numbers
        )
        return (
            "<div class='card'><div class='title'>"
            "Изменить установку лицензии</div>"
            "<form method='get' action='/software' class='grid'>"
            f"<input type='hidden' name='edit_assign' "
            f"value='{int(assignment['license_device_id'])}'>"
            "<div><label>Вид техники</label>"
            f"<select name='device_type' data-submit>"
            f"{_type_options(device_type)}</select></div></form>"
            "<form method='post' action='/license-devices/"
            f"{int(assignment['license_device_id'])}" " class='grid'>"
            "<div><label>Программа и лицензия *</label>"
            f"<select name='license_id' required>"
            f"{_license_options(licenses, current)}</select></div>"
            f"<input type='hidden' name='device_type' value='{esc(device_type)}'>"
            "<div><label>Инвентарный номер</label>"
            "<input name='inventory_no' list='device_numbers'"
            f" value='{esc(number)}' required>"
            f"<datalist id='device_numbers'>{hints}</datalist></div>"
            "<div class='actions' style='grid-column:1/-1'>"
            "<button class='btn btn-primary'>Сохранить</button>"
            f"<a class='btn btn-ghost' href='{cancel}'>Отмена</a>"
            "</div></form></div>"
        )

    @application.get("/software", response_class=HTMLResponse)
    def software_page(request: Request, error: str = "", new: str = "",
                      edit: int = 0, edit_license: int = 0, license: int = 0,
                      assign: int = 0, device_type: str = "",
                      software_id: int = 0, program: int = 0,
                      device_no: str = "", new_assign: int = 0,
                      edit_assign: int = 0):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        services = services_for(request, account)
        service = services.licenses
        editable = can_edit(account)
        software = service.software()
        licenses = service.licenses()
        stats = service.summary()
        by_license = {int(item["license_id"]): item for item in licenses}
        by_program = {int(item["software_id"]): item for item in software}

        selected_license = by_license.get(int(license)) if license else None
        selected_program = by_program.get(int(program)) if program else None
        if selected_program is None and selected_license is not None:
            selected_program = by_program.get(
                int(selected_license["software_id"])
            )
        program_id = (int(selected_program["software_id"])
                      if selected_program is not None else 0)
        license_id = (int(selected_license["license_id"])
                      if selected_license is not None else 0)
        base_query: dict[str, Any] = {}
        if program_id:
            base_query["program"] = program_id
        if license_id:
            base_query["license"] = license_id

        # --- Блок 1: программы ---------------------------------------- #
        program_rows = []
        ordered = sorted(
            software, key=lambda item: str(item.get("name") or "").casefold()
        )
        for prog in ordered:
            pid = int(prog["software_id"])
            name = esc(prog.get("name"))
            is_selected = bool(program_id) and pid == program_id
            link = f"/software?program={pid}"
            name_cell = (f"<strong>▶ {name}</strong>" if is_selected
                         else f"<a href='{link}'>{name}</a>")
            cells = [
                name_cell,
                esc(prog.get("vendor")),
                esc(prog.get("kind_label") or prog.get("kind")),
                esc(prog.get("licenses") or 0),
            ]
            buttons = []
            if not is_selected:
                buttons.append(
                    f"<a class='btn btn-ghost' href='{link}'>Выбрать</a>"
                )
            if editable:
                buttons.append(
                    f"<a class='btn btn-ghost' href='/software?edit={pid}'>"
                    "Изменить</a>"
                )
                buttons.append(
                    f"<form method='post' action='/software/{pid}/delete'"
                    f" data-confirm='Удалить программу «{name}» и все её лицензии?'>"
                    "<button class='btn btn-danger'>Удалить</button></form>"
                )
            cells.append(
                f"<div class='row-actions'>{''.join(buttons)}</div>"
                if buttons else ""
            )
            program_rows.append(cells)
        program_hint = (
            f"Выбрана: {esc(selected_program.get('name'))}" if selected_program
            else f"Все программы: {len(software)}"
        )
        programs_html = card(
            "Программы",
            f"<p class='hint-line muted'>{program_hint}</p>"
            + render_table(Table(
                ["Программа", "Изготовитель", "Вид", "Лицензий", "Действия"],
                program_rows,
                numeric=(3,),
                empty="Программ пока нет.",
            )),
        )

        # --- Блок 2: лицензии ----------------------------------------- #
        block_licenses = sorted(
            [
                item for item in licenses
                if not program_id or int(item["software_id"]) == program_id
            ],
            key=lambda item: (
                str(item.get("software") or "").casefold(),
                str(item.get("valid_until") or ""),
            ),
        )
        license_columns = ["Программа", "Изготовитель"]
        if editable:
            license_columns.append("Ключ")
        license_columns += [
            "Мест", "Занято", "Свободно", "Действует до", "Действия",
        ]
        license_rows = []
        for item in block_licenses:
            lid = int(item["license_id"])
            pid = int(item["software_id"])
            name = esc(item.get("software"))
            is_selected = bool(license_id) and lid == license_id
            name_cell = (f"<strong>▶ {name}</strong>" if is_selected
                         else f"<a href='/software?program={pid}'>{name}</a>")
            cells = [name_cell, esc(item.get("vendor"))]
            if editable:
                cells.append(esc(item.get("license_key") or ""))
            until = license_date(str(item.get("valid_until") or ""))
            if item.get("expired"):
                until = f"{until} (истекла)".strip()
            cells += [
                esc(item.get("seats")), esc(item.get("used")),
                esc(item.get("free")), esc(until),
            ]
            buttons = []
            if not is_selected:
                buttons.append(
                    f"<a class='btn btn-ghost' "
                    f"href='/software?program={pid}&license={lid}'>Выбрать</a>"
                )
            if editable:
                buttons.append(
                    f"<a class='btn btn-ghost' "
                    f"href='/software?edit_license={lid}'>Изменить</a>"
                )
                buttons.append(
                    f"<a class='btn btn-ghost' "
                    f"href='/software?assign={lid}'>Установить</a>"
                )
                buttons.append(
                    f"<form method='post' action='/licenses/{lid}/delete'"
                    f" data-confirm='Удалить лицензию программы «{name}»?'>"
                    "<button class='btn btn-danger'>Удалить</button></form>"
                )
            cells.append(
                f"<div class='row-actions'>{''.join(buttons)}</div>"
                if buttons else ""
            )
            license_rows.append(cells)
        first_number = 3 if editable else 2
        if selected_license is not None:
            license_hint = (
                f"Лицензии программы «{esc(selected_license.get('software'))}»: "
                f"{len(block_licenses)}"
            )
        elif selected_program is not None:
            license_hint = (
                f"Лицензии программы «{esc(selected_program.get('name'))}»: "
                f"{len(block_licenses)}"
            )
        else:
            license_hint = f"Все лицензии: {len(block_licenses)}"
        licenses_html = card(
            "Лицензии",
            f"<p class='hint-line muted'>{license_hint}</p>"
            + render_table(Table(
                license_columns, license_rows,
                numeric=(first_number, first_number + 1, first_number + 2),
                empty="Лицензий пока нет.",
            )),
        )

        # --- Блок 3: на каких устройствах установлено ----------------- #
        if selected_license is not None:
            installs = service.installation_list(
                license_id=int(selected_license["license_id"])
            )
        elif selected_program is not None:
            installs = service.installation_list(
                software_id=int(selected_program["software_id"])
            )
        else:
            installs = service.installation_list()
        device_kind = device_type if device_type in EQUIPMENT_LABELS else ""
        device_number = str(device_no or "").strip().upper()
        device_columns = [
            "Вид техники", "Инвентарный номер", "Программа", "Лицензия",
            "Поставлено",
        ]
        if editable:
            device_columns.append("Действия")
        device_rows = []
        for inst in installs:
            kind_code = str(inst.get("device_type") or "")
            number = str(inst.get("inventory_no") or "")
            selected_device = bool(
                device_kind and device_number and kind_code == device_kind
                and number == device_number
            )
            link_query = dict(base_query)
            link_query.update({"device_type": kind_code, "device_no": number})
            link = "/software?" + urlencode(link_query)
            number_cell = (f"<strong>▶ {esc(number)}</strong>"
                           if selected_device
                           else f"<a href='{esc(link)}'>{esc(number)}</a>")
            key = str(inst.get("license_key") or "")
            key_text = key if editable else _web_mask_key(key)
            cells = [
                esc(EQUIPMENT_LABELS.get(kind_code, kind_code)),
                number_cell,
                esc(inst.get("software")),
                esc(key_text or "без ключа"),
                esc(_assigned_text(inst.get("assigned_at"))),
            ]
            if editable:
                edit_query = dict(base_query)
                edit_query.update({
                    "edit_assign": int(inst["license_device_id"]),
                    "device_type": kind_code,
                    "device_no": number,
                })
                back_query = dict(base_query)
                back_query.update({
                    "device_type": kind_code, "device_no": number,
                })
                cells.append(
                    "<div class='row-actions'>"
                    f"<a class='btn btn-ghost' "
                    f"href='/software?{esc(urlencode(edit_query))}'>"
                    "Изменить</a>"
                    f"<form method='post' action='/license-devices/"
                    f"{int(inst['license_device_id'])}/delete'"
                    " data-confirm='Снять лицензию с устройства?'>"
                    f"<input type='hidden' name='license_id' "
                    f"value='{int(inst['license_id'])}'>"
                    f"<input type='hidden' name='back' "
                    f"value='/software?{esc(urlencode(back_query))}'>"
                    "<button class='btn btn-ghost'>Снять</button></form>"
                    "</div>"
                )
            device_rows.append(cells)
        device_info = ""
        if device_kind and device_number:
            parts = []
            for item in service.installations(device_kind, device_number):
                key = str(item.get("license_key") or "")
                key_text = key if editable else _web_mask_key(key)
                parts.append(
                    f"{esc(item.get('software'))} "
                    f"({esc(key_text or 'без ключа')})"
                )
            info = (
                f"{esc(EQUIPMENT_LABELS.get(device_kind, device_kind))} "
                f"{esc(device_number)}: "
                + ("; ".join(parts) if parts
                   else "установленных программ нет")
            )
            device_info = f"<p class='hint-line'>{info}</p>"
        device_actions = ""
        if editable and licenses:
            if selected_license is not None:
                install_href = (
                    f"/software?assign={int(selected_license['license_id'])}"
                )
            else:
                install_href = "/software?new_assign=1"
            device_actions = (
                "<div class='actions'>"
                f"<a class='btn btn-primary' href='{install_href}'>"
                "Установить</a></div>"
            )
        if selected_license is not None:
            device_hint = (
                f"Устройства лицензии: {esc(selected_license.get('software'))}"
            )
        elif selected_program is not None:
            device_hint = (
                f"Устройства программы «{esc(selected_program.get('name'))}»"
            )
        else:
            device_hint = f"Все установки: {len(installs)}"
        devices_html = card(
            "На каких устройствах установлено",
            f"<p class='hint-line muted'>{device_hint}</p>"
            + render_table(Table(
                device_columns, device_rows,
                empty="Установок пока нет.",
            ))
            + device_info
            + device_actions,
        )

        # --- Формы (окна добавления и изменения) ----------------------- #
        form = ""
        current_program = by_program.get(int(edit)) if edit else None
        current_license = (by_license.get(int(edit_license))
                          if edit_license else None)
        assigned_license = by_license.get(int(assign)) if assign else None
        assignment = (service.assignment_by_id(int(edit_assign))
                      if edit_assign else None)
        if editable and current_program is not None:
            form = _software_form(current_program)
        elif editable and new == "software":
            form = _software_form(None)
        elif editable and current_license is not None:
            form = _license_form(software, current_license)
        elif editable and new == "license" and software:
            form = _license_form(
                software, None, int(software_id or program_id or 0)
            )
        elif editable and assignment is not None:
            code = (device_type if device_type in EQUIPMENT_LABELS
                    else str(assignment.get("device_type") or "pc"))
            cancel_query = dict(base_query)
            cancel_query.update({"license": int(assignment["license_id"])})
            cancel = "/software?" + urlencode(cancel_query)
            form = _edit_assign_form(
                assignment, licenses, code,
                service.device_numbers(code), cancel,
            )
        elif editable and assigned_license is not None:
            code = device_type if device_type in EQUIPMENT_LABELS else "pc"
            form = _assign_form(
                assigned_license, code, service.device_numbers(code)
            )
        elif editable and new_assign and licenses:
            code = device_type if device_type in EQUIPMENT_LABELS else "pc"
            form = _new_assign_form(
                licenses, code, service.device_numbers(code)
            )

        summary = (
            f"Программ: {stats['software']} · лицензий: {stats['licenses']} · "
            f"мест: {stats['seats']} · занято: {stats['used']} · "
            f"свободно: {stats['free']} · истекло: {stats['expired']}"
        ) if stats else ""
        body = (
            error_block(error)
            + form
            + programs_html
            + licenses_html
            + devices_html
        )
        return _page(request, account, "Программы и лицензии", body,
                     "/software", summary)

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

    @application.post("/software/{software_id}")
    async def software_update(request: Request, software_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        services = services_for(request, account)
        try:
            services.licenses.update_software(
                int(software_id), str(form.get("name") or ""),
                str(form.get("vendor") or ""), str(form.get("kind") or "other"),
                str(form.get("notes") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/software?edit={software_id}&error={str(exc)}",
                status_code=303,
            )
        return RedirectResponse("/software", status_code=303)

    @application.post("/software/{software_id}/delete")
    def software_delete(request: Request, software_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        try:
            services_for(request, account).licenses.remove_software(
                int(software_id)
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

    @application.post("/licenses/{license_id}")
    async def license_update(request: Request, license_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        services = services_for(request, account)
        try:
            services.licenses.update_license(
                int(license_id),
                int(str(form.get("software_id") or 0)),
                str(form.get("license_key") or ""),
                int(str(form.get("seats") or 1)),
                str(form.get("valid_until") or ""),
                str(form.get("purchase_date") or ""),
                str(form.get("notes") or ""),
            )
        except (CmdbError, ValueError) as exc:
            return RedirectResponse(
                f"/software?edit_license={license_id}&error={str(exc)}",
                status_code=303,
            )
        return RedirectResponse(f"/software?license={license_id}",
                                status_code=303)

    @application.post("/licenses/{license_id}/delete")
    def license_delete(request: Request, license_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        try:
            services_for(request, account).licenses.remove_license(
                int(license_id)
            )
        except CmdbError as exc:
            return RedirectResponse(f"/software?error={str(exc)}", status_code=303)
        return RedirectResponse("/software", status_code=303)

    @application.post("/licenses/{license_id}/assign")
    async def license_assign(request: Request, license_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        device_type = str(form.get("device_type") or "pc")
        number = str(form.get("inventory_no") or "")
        services = services_for(request, account)
        try:
            services.licenses.assign(
                int(license_id), device_type, number,
                user=str(account["login"]),
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/software?assign={license_id}&device_type={device_type}"
                f"&error={str(exc)}", status_code=303,
            )
        return RedirectResponse(f"/software?license={license_id}",
                                status_code=303)

    @application.post("/license-devices/assign")
    async def license_assignment_add(request: Request):
        """Установка лицензии из третьего блока, когда лицензия не выбрана."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        device_type = str(form.get("device_type") or "pc")
        number = str(form.get("inventory_no") or "")
        services = services_for(request, account)
        try:
            license_id = int(str(form.get("license_id") or 0))
            services.licenses.assign(
                license_id, device_type, number,
                user=str(account["login"]),
            )
        except (CmdbError, ValueError) as exc:
            return RedirectResponse(
                f"/software?new_assign=1&device_type={device_type}"
                f"&error={str(exc)}", status_code=303,
            )
        return RedirectResponse(f"/software?license={license_id}",
                                status_code=303)

    @application.post("/license-devices/{license_device_id}")
    async def license_assignment_update(request: Request,
                                        license_device_id: int):
        """Изменение установки: другая лицензия или другое устройство."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        device_type = str(form.get("device_type") or "pc")
        number = str(form.get("inventory_no") or "")
        services = services_for(request, account)
        try:
            license_id = int(str(form.get("license_id") or 0))
            services.licenses.update_assignment(
                int(license_device_id), license_id, device_type, number
            )
        except (CmdbError, ValueError) as exc:
            return RedirectResponse(
                f"/software?edit_assign={license_device_id}"
                f"&device_type={device_type}&error={str(exc)}",
                status_code=303,
            )
        return RedirectResponse(
            f"/software?license={license_id}&device_type={device_type}"
            f"&device_no={quote(number.strip().upper())}",
            status_code=303,
        )

    @application.post("/license-devices/{license_device_id}/delete")
    async def license_unassign(request: Request, license_device_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not can_edit(account):
            return _denied(account)
        form = await request.form()
        license_id = int(str(form.get("license_id") or 0))
        back = str(form.get("back") or "").strip()
        if not back.startswith("/software"):
            back = (f"/software?license={license_id}" if license_id
                    else "/software")
        try:
            services_for(request, account).licenses.unassign(
                int(license_device_id)
            )
        except CmdbError as exc:
            return RedirectResponse(f"{back}&error={str(exc)}"
                                    if "?" in back else
                                    f"/software?error={str(exc)}",
                                    status_code=303)
        return RedirectResponse(back, status_code=303)

    # ------------------------------------------------------------------ #
    #  Справочники значений, статусы и картриджи
    # ------------------------------------------------------------------ #
    def _dict_form(code: str, item: dict | None = None) -> str:
        """Форма значения справочника: значение, доп. поля и применимость."""
        extras = ATTR_EXTRA_FIELDS.get(code, ())
        values = item or {}
        inputs = (
            "<label>Значение *</label>"
            f"<input name='value' value='{esc(values.get('value') or '')}' required>"
        )
        for name in extras:
            inputs += (
                f"<label>{esc(ATTR_EXTRA_LABELS.get(name, name))}</label>"
                f"<input name='{esc(name)}' "
                f"value='{esc(values.get(name) or '')}'>"
            )
        selected = list(values.get("applies") or [])
        checks = "".join(
            f"<label style='display:inline-flex;gap:4px;align-items:center;"
            f"margin-right:10px'><input type='checkbox' name='applies' "
            f"value='{esc(entity_type)}' "
            f"{'checked' if entity_type in selected else ''}> {esc(title)}</label>"
            for entity_type, title in ENTITY_TYPES
        )
        return (
            f"<div>{inputs}</div><div style='grid-column:1/-1'>"
            f"<label>Применимо к</label><div class='actions'>{checks}</div></div>"
        )

    @application.get("/dictionary/{code}", response_class=HTMLResponse)
    def dictionary_page(request: Request, code: str, edit: int = 0,
                        new: int = 0, error: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if code not in DICT_MENU_CODES:
            return HTMLResponse("Справочник не найден", status_code=404)
        services = services_for(request, account)
        items = services.values_dict.items_by_code(code)
        extras = ATTR_EXTRA_FIELDS.get(code, ())
        columns = ["Значение"] + [ATTR_EXTRA_LABELS.get(n, n) for n in extras]
        columns += ["Применимо к", "Записей"]
        rows = []
        current = None
        for item in items:
            if edit and int(item["value_id"]) == int(edit):
                current = item
            cells = [esc(item.get("value"))]
            cells += [esc(item.get(n) or "") for n in extras]
            cells += [esc(item.get("applies_text")), esc(item.get("total"))]
            if account.get("role") == "admin":
                link = f"/dictionary/{code}?edit={item['value_id']}"
                cells.append(
                    "<div class='row-actions'>"
                    f"<a class='btn btn-ghost' href='{link}'>Изменить</a>"
                    f"<form method='post' action='/dictionary/{code}/"
                    f"{item['value_id']}/delete'"
                    " data-confirm='Удалить значение из справочника?'>"
                    "<button class='btn btn-danger'>Удалить</button></form>"
                    "</div>"
                )
            rows.append(cells)
        if account.get("role") == "admin":
            columns.append("")
        form = ""
        add_link = ""
        if account.get("role") == "admin":
            if current or new:
                action = (f"/dictionary/{code}/{current['value_id']}"
                          if current else f"/dictionary/{code}")
                form = (
                    f"<div class='card'><div class='title'>"
                    f"{'Изменить значение' if current else 'Новое значение'}</div>"
                    f"<form method='post' action='{action}' class='grid'>"
                    + _dict_form(code, current)
                    + "<div class='actions' style='grid-column:1/-1'>"
                    "<button class='btn btn-primary'>Сохранить</button>"
                    f"<a class='btn btn-ghost' href='/dictionary/{code}'>Отмена</a>"
                    "</div></form></div>"
                )
            else:
                add_link = (
                    "<div class='actions'>"
                    f"<a class='btn btn-primary' href='/dictionary/{code}?new=1'>"
                    "Добавить</a></div>"
                )
        title = DICT_TITLES.get(code, ATTRS.get(code, code))
        body = (
            error_block(error)
            + form + add_link
            + render_table(Table(columns, rows,
                                 foot=f"Значений: {len(items)}"))
        )
        return _page(request, account, title, body, f"/dictionary/{code}",
                     "Справочник значений: добавление, изменение и удаление.")

    @application.post("/dictionary/{code}")
    async def dictionary_add(request: Request, code: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        if code not in DICT_MENU_CODES:
            return HTMLResponse("Справочник не найден", status_code=404)
        form = await request.form()
        detail_names = ATTR_EXTRA_FIELDS.get(code, ())
        details = {name: str(form.get(name) or "") for name in detail_names}
        applies = [str(v) for v in form.getlist("applies")]
        try:
            services_for(request, account).values_dict.add_code(
                code, str(form.get("value") or ""), applies or None,
                details=details,
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/dictionary/{code}?error={quote(str(exc))}", status_code=303
            )
        return RedirectResponse(f"/dictionary/{code}", status_code=303)

    @application.post("/dictionary/{code}/{value_id}")
    async def dictionary_update(request: Request, code: str, value_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        if code not in DICT_MENU_CODES:
            return HTMLResponse("Справочник не найден", status_code=404)
        form = await request.form()
        details = {
            name: str(form.get(name) or "")
            for name in ATTR_EXTRA_FIELDS.get(code, ())
        }
        applies = [str(v) for v in form.getlist("applies")]
        try:
            services_for(request, account).values_dict.update_code(
                code, int(value_id), str(form.get("value") or ""),
                applies, details=details,
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/dictionary/{code}?edit={value_id}&error={quote(str(exc))}",
                status_code=303,
            )
        return RedirectResponse(f"/dictionary/{code}", status_code=303)

    @application.post("/dictionary/{code}/{value_id}/delete")
    def dictionary_delete(request: Request, code: str, value_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        try:
            services_for(request, account).values_dict.delete_code_by_id(
                code, int(value_id)
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/dictionary/{code}?error={quote(str(exc))}", status_code=303
            )
        return RedirectResponse(f"/dictionary/{code}", status_code=303)

    @application.get("/statuses", response_class=HTMLResponse)
    def statuses_page(request: Request, edit: int = 0, new: int = 0,
                      error: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        services = services_for(request, account)
        items = services.statuses.list_items()
        scope_labels = {
            "all": "Любой объект", "equipment": "Техника",
            "user": "Пользователь", "workplace": "Рабочее место",
        }
        rows = []
        current = None
        for item in items:
            if edit and int(item["status_id"]) == int(edit):
                current = item
            cells = [
                esc(item.get("code")), esc(item.get("label")),
                esc(scope_labels.get(str(item.get("applies_to")), item.get("applies_to"))),
                esc(item.get("comment")), esc(item.get("usage")),
            ]
            if account.get("role") == "admin":
                cells.append(
                    "<div class='row-actions'>"
                    f"<a class='btn btn-ghost' href='/statuses?edit={item['status_id']}'>"
                    "Изменить</a>"
                    f"<form method='post' action='/statuses/{item['status_id']}/delete'"
                    " data-confirm='Удалить статус?'>"
                    "<button class='btn btn-danger'>Удалить</button></form>"
                    "</div>"
                )
            rows.append(cells)
        columns = ["Код", "Название", "Применяется к", "Комментарий", "Записей"]
        if account.get("role") == "admin":
            columns.append("")
        form = ""
        add_link = ""
        if account.get("role") == "admin":
            if current or new:
                action = f"/statuses/{current['status_id']}" if current else "/statuses"
                options = "".join(
                    f"<option value='{esc(code)}'"
                    f"{' selected' if current and current.get('applies_to') == code else ''}>"
                    f"{esc(label)}</option>"
                    for code, label in scope_labels.items()
                )
                code_value = esc(current.get("code") if current else "")
                form = (
                    f"<div class='card'><div class='title'>"
                    f"{'Изменить статус' if current else 'Новый статус'}</div>"
                    f"<form method='post' action='{action}' class='grid'>"
                    f"<div><label>Код *</label><input name='code' value='{code_value}'"
                    f"{' readonly' if current else ''}></div>"
                    "<div><label>Название *</label><input name='label' "
                    f"value='{esc(current.get('label') if current else '')}'></div>"
                    f"<div><label>Применяется к</label><select name='applies_to'>{options}"
                    "</select></div><div><label>Комментарий</label>"
                    "<input name='comment' "
                    f"value='{esc(current.get('comment') if current else '')}'></div>"
                    "<div class='actions' style='grid-column:1/-1'>"
                    "<button class='btn btn-primary'>Сохранить</button>"
                    "<a class='btn btn-ghost' href='/statuses'>Отмена</a>"
                    "</div></form></div>"
                )
            else:
                add_link = ("<div class='actions'><a class='btn btn-primary' "
                            "href='/statuses?new=1'>Добавить</a></div>")
        body = (error_block(error) + form + add_link
                + render_table(Table(columns, rows,
                                     foot=f"Статусов: {len(items)}")))
        return _page(request, account, "Статусы", body, "/statuses",
                     "Справочник статусов: код, название и область применения.")

    @application.post("/statuses")
    async def statuses_add(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).statuses.create(
                str(form.get("code") or ""), str(form.get("label") or ""),
                str(form.get("applies_to") or "all"),
                str(form.get("comment") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/statuses?error={quote(str(exc))}", status_code=303
            )
        return RedirectResponse("/statuses", status_code=303)

    @application.post("/statuses/{status_id}")
    async def statuses_update(request: Request, status_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).statuses.update(
                int(status_id), str(form.get("label") or ""),
                str(form.get("applies_to") or "all"),
                comment=str(form.get("comment") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/statuses?edit={status_id}&error={quote(str(exc))}",
                status_code=303,
            )
        return RedirectResponse("/statuses", status_code=303)

    @application.post("/statuses/{status_id}/delete")
    def statuses_delete(request: Request, status_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        try:
            services_for(request, account).statuses.delete(int(status_id))
        except CmdbError as exc:
            return RedirectResponse(
                f"/statuses?error={quote(str(exc))}", status_code=303
            )
        return RedirectResponse("/statuses", status_code=303)

    @application.get("/cartridges", response_class=HTMLResponse)
    def cartridges_page(request: Request, new: int = 0, error: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        services = services_for(request, account)
        items = services.maintenance.cartridges()
        rows = [
            [esc(item.get("model")),
             esc(item.get("printers_text")).replace("\n", "<br>"),
             esc(item.get("usage")), esc(item.get("comment"))]
            for item in items
        ]
        form = ""
        add_link = ""
        if account.get("role") == "admin":
            if new:
                form = (
                    "<div class='card'><div class='title'>Новый картридж</div>"
                    "<form method='post' action='/cartridges' class='grid'>"
                    "<div><label>Модель картриджа *</label>"
                    "<input name='model' required></div>"
                    "<div><label>Комментарий</label><input name='comment'></div>"
                    "<div class='actions' style='grid-column:1/-1'>"
                    "<button class='btn btn-primary'>Добавить</button>"
                    "<a class='btn btn-ghost' href='/cartridges'>Отмена</a>"
                    "</div></form></div>"
                )
            else:
                add_link = ("<div class='actions'><a class='btn btn-primary' "
                            "href='/cartridges?new=1'>Добавить</a></div>")
        body = (error_block(error) + form + add_link
                + render_table(Table(
                    ["Модель картриджа", "Принтеры", "Принтеров", "Комментарий"],
                    rows, (2,), foot=f"Картриджей: {len(items)}")))
        return _page(request, account, "Картриджи", body, "/cartridges",
                     "Справочник моделей картриджей принтеров.")

    @application.post("/cartridges")
    async def cartridges_add(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if account.get("role") != "admin":
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).maintenance.add_cartridge(
                str(form.get("model") or ""), "",
                str(form.get("comment") or ""), user=str(account["login"]),
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/cartridges?error={quote(str(exc))}", status_code=303
            )
        return RedirectResponse("/cartridges", status_code=303)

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
                esc(_format_details(row["details"])),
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
    #  Настройки
    # ------------------------------------------------------------------ #
    @application.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request, error: str = "", saved: int = 0):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        cfg = application.state.config
        summary = "; ".join(
            f"{ENTITY_LABELS.get(entity, entity)} — {number_prefix(cfg, entity)}"
            for entity in NUMBERING_ENTITIES
        )
        prefix_inputs = "".join(
            f"<div><label>{esc(ENTITY_LABELS.get(entity, entity))}</label>"
            f"<input name='prefix_{esc(entity)}' maxlength='16' "
            f"value='{esc(number_prefix(cfg, entity))}'></div>"
            for entity in NUMBERING_ENTITIES
        )
        mode = "сетевая" if getattr(cfg, "db_is_network", False) else "локальная"
        writes = ("по очереди (замок)" if getattr(cfg, "serialize_writes", False)
                  else "обычная")
        backup_dir = str(cfg.value("database", "backup_dir", "data/backup") or "")
        backup_on_start = " checked" if cfg.backup_on_start else ""
        delimiter = esc(cfg.csv_delimiter[:1] or ";")
        lenient = " checked" if cfg.lenient_codes else ""
        checked_label = ("display:flex;gap:6px;align-items:center;color:inherit")
        last_backup = application.state.backup.last()
        backup_text = (
            f"{esc(to_local_text(str(last_backup['created_at'])))}, "
            f"{esc(last_backup['name'])}" if last_backup else "копий ещё нет"
        )
        db_section = cfg.section("database")
        engine = cfg.db_engine
        engine_options = "".join(
            f"<option value='{value}'"
            f"{' selected' if value == engine else ''}>{label}</option>"
            for value, label in (
                ("sqlite", "SQLite"),
                ("postgresql", "PostgreSQL"),
                ("mssql", "MSSQL"),
                ("oracle", "Oracle"),
            )
        )
        dsn_raw = str(db_section.get("dsn") or "")
        dsn_hidden = secrets_store.dsn_has_password(dsn_raw, engine)
        dsn_value = "" if dsn_hidden else dsn_raw
        dsn_placeholder = (
            "DSN с паролем сохранён; пустое поле не меняет его"
            if dsn_hidden else "Готовая строка подключения"
        )
        if secrets_store.has_plaintext(db_section):
            password_note = (
                "<p>" + chip("Пароль в config.json — небезопасно", "danger")
                + "</p>"
                + "<form method='post' action='/settings/database/migrate-password'>"
                "<div class='actions'><button class='btn btn-primary'>"
                "Перенести пароль в хранилище</button></div></form>"
            )
        elif db_section.get("password_ref"):
            password_note = (
                "<p class='muted'>Пароль сохранён в защищённом хранилище. "
                "Пустое поле пароля оставит его без изменений.</p>"
            )
        elif os.environ.get(secrets_store.ENV_VAR):
            password_note = (
                "<p class='muted'>Пароль берётся из переменной "
                f"{esc(secrets_store.ENV_VAR)}.</p>"
            )
        else:
            password_note = "<p class='muted'>Пароль ещё не задан.</p>"
        driver_note = driver_hint(engine)
        driver_block = (
            "<p class='muted'>Драйвер не установлен. "
            f"{esc(driver_note)}</p>" if driver_note else ""
        )
        body = error_block(error)
        from utils.db_warning import warning_for_engine

        engine_note = warning_for_engine(
            cfg.value("database", "engine", "sqlite")
        )
        if engine_note:
            body += f"<p class='muted'>{esc(engine_note)}</p>"
        if saved:
            body += ("<p>" + chip("Настройки сохранены" if saved == 1
                                  else "Настройки сохранены. Копия создана", "ok")
                     + "</p>")
        body += card(
            "База данных",
            "<div class='grid'><div style='grid-column:1/-1'>"
            "<label>Путь к файлу .db</label>"
            f"<input value='{esc(cfg.db_path)}' readonly></div></div>"
            f"<p class='muted'>Сейчас открыта база: "
            f"{esc(application.state.db_path)}</p>"
            "<form method='post' action='/settings/database'>"
            "<div class='grid'>"
            "<div><label>Движок</label>"
            f"<select name='engine'>{engine_options}</select></div>"
            "<div><label>Хост</label>"
            f"<input name='host' value='{esc(db_section.get('host') or 'localhost')}'></div>"
            "<div><label>Порт</label>"
            f"<input name='port' value='{esc(db_section.get('port') or 0)}' "
            "inputmode='numeric'></div>"
            "<div><label>Имя базы</label>"
            f"<input name='name' value='{esc(db_section.get('name') or 'cmdb')}'></div>"
            "<div><label>Пользователь</label>"
            f"<input name='user' value='{esc(db_section.get('user') or '')}'></div>"
            "<div><label>Пароль</label>"
            "<input type='password' name='password' value='' "
            "autocomplete='new-password' "
            "placeholder='Пусто — не менять'></div>"
            "<div><label>DSN</label>"
            f"<input name='dsn' value='{esc(dsn_value)}' "
            f"placeholder='{esc(dsn_placeholder)}'></div>"
            "<div><label>sslmode</label>"
            f"<input name='sslmode' value='{esc(db_section.get('sslmode') or '')}' "
            "placeholder='disable, require, verify-full…'></div>"
            "<div><label>options</label>"
            f"<input name='options' value='{esc(db_section.get('options') or '')}'></div>"
            "<div><label>Драйвер MSSQL</label>"
            f"<input name='driver' value='{esc(db_section.get('driver') or '')}'></div>"
            "</div>"
            f"{driver_block}{password_note}"
            "<div class='actions'><button class='btn btn-primary'>"
            "Сохранить настройки БД</button></div></form>"
            "<p class='muted'>Настройки подключения применяются после "
            "перезапуска программы и веб-сервера. Пароль в config.json "
            "не показывается и не хранится открытым текстом.</p>",
        )
        body += card(
            "Префиксы номеров",
            f"<p>Сейчас: {esc(summary)}.</p>"
            "<p class='muted'>Пример: префикс «PC-» даёт номер PC-0001, "
            "затем PC-0002. Номер выдаётся автоматически.</p>"
            "<form method='post' action='/settings/prefixes'>"
            f"<div class='grid'>{prefix_inputs}</div>"
            "<div class='actions'><button class='btn btn-primary'>"
            "Сохранить префиксы</button></div></form>",
        )
        body += card(
            "Доступ и активные пользователи",
            "<div class='grid'>"
            f"<div><label>Пользователь</label>"
            f"<input value='{esc(account.get('login'))}' readonly></div>"
            f"<div><label>Роль</label>"
            f"<input value='{esc(ROLE_LABELS.get(str(account.get('role')), ''))}'"
            " readonly></div><div><label>База</label>"
            f"<input value='База {esc(mode)}; запись: {esc(writes)}.' readonly>"
            "</div></div>"
            "<p class='muted'>Пользователи, роли и пароли меняются в разделе "
            "«Учётные записи».</p>"
            "<div class='actions'><a class='btn btn-ghost' href='/accounts'>"
            "Учётные записи</a></div>",
        )
        body += card(
            "Резервные копии",
            "<form method='post' action='/settings/backup'>"
            "<div class='grid'>"
            "<div><label>Каталог копий</label>"
            f"<input name='backup_dir' value='{esc(backup_dir)}' "
            "placeholder='data/backup'></div>"
            "<div><label>Хранить копий</label>"
            f"<input name='backup_keep' value='{esc(cfg.backup_keep)}' "
            "inputmode='numeric'></div>"
            "<div><label>Копия при запуске</label>"
            f"<label style='{checked_label}'>"
            f"<input type='checkbox' name='backup_on_start' value='1'{backup_on_start}>"
            " Делать копию при запуске</label></div></div>"
            f"<p class='muted'>Последняя копия: {backup_text}</p>"
            "<div class='actions'>"
            "<button class='btn btn-primary' name='action' value='create'>"
            "Создать копию сейчас</button>"
            "<button class='btn btn-ghost' name='action' value='save'>"
            "Сохранить</button></div></form>",
        )
        body += card(
            "Импорт и экспорт",
            "<form method='post' action='/settings/import-export'>"
            "<div class='grid'>"
            "<div><label>Разделитель CSV</label>"
            f"<input name='delimiter' value='{delimiter}' maxlength='1' "
            "title='Один символ: ; или ,'></div>"
            "<div><label>Проверка кодов</label>"
            f"<label style='{checked_label}'>"
            f"<input type='checkbox' name='lenient_codes' value='1'{lenient}>"
            " Мягкая проверка кодов и номеров</label></div></div>"
            "<p class='muted'>Если выключено — строгая проверка: только буквы, "
            "цифры, точка, слэш и дефис.</p>"
            "<div class='actions'><button class='btn btn-primary'>"
            "Сохранить</button></div></form>",
        )
        return _page(request, account, "Настройки", body, "/settings",
                     "Настройки сохраняются в config.json рядом с программой.")

    @application.post("/settings/prefixes")
    async def settings_prefixes(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        form = await request.form()
        cfg = application.state.config
        for entity in NUMBERING_ENTITIES:
            text = normalize_prefix(str(form.get(f"prefix_{entity}") or ""))
            if not prefix_is_valid(text):
                return RedirectResponse(
                    "/settings?error=" + quote("Префикс: недопустимые символы"),
                    status_code=303,
                )
            cfg.set("numbering", entity, text)
        try:
            cfg.save()
        except OSError as exc:
            return RedirectResponse(
                "/settings?error=" + quote(f"Не удалось сохранить: {exc}"),
                status_code=303,
            )
        return RedirectResponse("/settings?saved=1", status_code=303)

    @application.post("/settings/backup")
    async def settings_backup(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        form = await request.form()
        cfg = application.state.config
        keep_text = str(form.get("backup_keep") or "").strip()
        try:
            keep = max(1, int(keep_text)) if keep_text else 7
        except ValueError:
            return RedirectResponse(
                "/settings?error=" + quote("Число копий должно быть числом"),
                status_code=303,
            )
        cfg.set("database", "backup_dir",
                str(form.get("backup_dir") or "").strip() or "data/backup")
        cfg.set("database", "backup_keep", keep)
        cfg.set("database", "backup_on_start", bool(form.get("backup_on_start")))
        try:
            cfg.save()
        except OSError as exc:
            return RedirectResponse(
                "/settings?error=" + quote(f"Не удалось сохранить: {exc}"),
                status_code=303,
            )
        if str(form.get("action") or "save") == "create":
            try:
                application.state.backup.create("daily")
            except Exception as exc:  # noqa: BLE001 - показываем причину
                return RedirectResponse(
                    "/settings?error=" + quote(f"Не удалось создать копию: {exc}"),
                    status_code=303,
                )
            return RedirectResponse("/settings?saved=2", status_code=303)
        return RedirectResponse("/settings?saved=1", status_code=303)

    @application.post("/settings/import-export")
    async def settings_import_export(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        form = await request.form()
        cfg = application.state.config
        delimiter = str(form.get("delimiter") or "").strip()
        if len(delimiter) != 1:
            return RedirectResponse(
                "/settings?error=" + quote("Разделитель CSV — один символ: ; или ,"),
                status_code=303,
            )
        cfg.set("export", "csv_delimiter", delimiter)
        cfg.set("validation", "lenient_codes", bool(form.get("lenient_codes")))
        try:
            cfg.save()
        except OSError as exc:
            return RedirectResponse(
                "/settings?error=" + quote(f"Не удалось сохранить: {exc}"),
                status_code=303,
            )
        return RedirectResponse("/settings?saved=1", status_code=303)

    @application.post("/settings/database")
    async def settings_database(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        form = await request.form()
        cfg = application.state.config
        try:
            engine = normalize_engine(str(form.get("engine") or "sqlite"))
        except Exception:  # noqa: BLE001 - неизвестный движок
            return RedirectResponse(
                "/settings?error=" + quote("Неизвестный движок базы данных"),
                status_code=303,
            )
        port_text = str(form.get("port") or "").strip()
        try:
            port = int(port_text) if port_text else 0
        except ValueError:
            return RedirectResponse(
                "/settings?error=" + quote("Порт должен быть числом"),
                status_code=303,
            )
        if port < 0 or port > 65535:
            return RedirectResponse(
                "/settings?error=" + quote("Порт должен быть от 0 до 65535"),
                status_code=303,
            )
        password = str(form.get("password") or "")
        ref = ""
        if password:
            try:
                ref = secrets_store.store_password(password)
            except Exception as exc:  # noqa: BLE001 - текст без пароля
                text = secrets_store.sanitize(str(exc), [password])
                logger.warning("Не удалось сохранить пароль СУБД: %s", text)
                return RedirectResponse(
                    "/settings?error=" + quote(f"Пароль не сохранён: {text}"),
                    status_code=303,
                )
        old_dsn = str(cfg.value("database", "dsn", "") or "")
        raw_dsn = str(form.get("dsn") or "").strip()
        if raw_dsn:
            dsn_value = raw_dsn
        elif old_dsn and secrets_store.dsn_has_password(old_dsn, engine):
            dsn_value = old_dsn
        else:
            dsn_value = ""
        values = (
            ("engine", engine),
            ("host", str(form.get("host") or "").strip() or "localhost"),
            ("port", port),
            ("name", str(form.get("name") or "").strip() or "cmdb"),
            ("user", str(form.get("user") or "").strip()),
            ("driver", str(form.get("driver") or "").strip()),
            ("dsn", dsn_value),
            ("sslmode", str(form.get("sslmode") or "").strip()),
            ("options", str(form.get("options") or "").strip()),
        )
        changed = [key for key, _value in values]
        for key, value in values:
            cfg.set("database", key, value)
        if ref:
            cfg.set("database", "password_ref", ref)
            cfg.set("database", "password", "")
            changed.append("password")
        try:
            cfg.save()
        except OSError as exc:
            text = secrets_store.sanitize(str(exc), [password])
            logger.warning("Не удалось сохранить настройки БД: %s", text)
            return RedirectResponse(
                "/settings?error=" + quote(f"Не удалось сохранить: {text}"),
                status_code=303,
            )
        record_settings_change(
            application.state.database, str(account.get("login")), changed
        )
        logger.info(
            "Настройки базы данных сохранены: поля %s", ", ".join(changed)
        )
        return RedirectResponse("/settings?saved=1", status_code=303)

    @application.post("/settings/database/migrate-password")
    async def settings_migrate_password(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        cfg = application.state.config
        section = cfg.section("database")
        if not secrets_store.has_plaintext(section):
            return RedirectResponse("/settings?saved=1", status_code=303)
        password = str(section.get("password") or "")
        try:
            secrets_store.move_plaintext_password(cfg)
        except Exception as exc:  # noqa: BLE001 - текст без пароля
            text = secrets_store.sanitize(str(exc), [password])
            logger.warning("Не удалось перенести пароль СУБД: %s", text)
            return RedirectResponse(
                "/settings?error=" + quote(f"Пароль не перенесён: {text}"),
                status_code=303,
            )
        record_settings_change(
            application.state.database, str(account.get("login")),
            ["password_ref", "password"],
        )
        logger.info("Пароль СУБД перенесён в защищённое хранилище")
        return RedirectResponse("/settings?saved=1", status_code=303)

    # ------------------------------------------------------------------ #
    #  Учётные записи
    # ------------------------------------------------------------------ #
    @application.get("/accounts", response_class=HTMLResponse)
    def accounts_page(request: Request, error: str = "", new: int = 0,
                      edit: int = 0, password: int = 0):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        auth: AuthService = application.state.auth
        users = auth.list_users()
        by_id = {int(item["id"]): item for item in users}
        current = by_id.get(int(edit)) if edit else None
        password_user = by_id.get(int(password)) if password else None
        # У list_users нет хеша пароля: отдельно смотрим, задан ли пароль.
        has_password = {
            int(row["id"]): bool(row["password_hash"])
            for row in database.query(
                "SELECT id, password_hash FROM app_users"
            )
        }
        rows = []
        for item in users:
            locked = bool(item.get("is_locked"))
            state = (chip("заблокирована", "danger") if locked
                     else chip("активна", "ok"))
            if int(item.get("must_change_password") or 0):
                state += " " + chip("нужна смена", "warn")
            lock_form = (
                f"<form method='post' action='/accounts/{item['id']}/unlock'>"
                "<button class='btn btn-ghost'>Разблокировать</button></form>"
                if locked else
                f"<form method='post' action='/accounts/{item['id']}/lock'"
                " data-confirm='Заблокировать учётную запись?'>"
                "<button class='btn btn-ghost'>Заблокировать</button></form>"
            )
            delete_form = (
                f"<form method='post' action='/accounts/{item['id']}/delete'"
                " data-confirm='Удалить учётную запись? Журнал и история "
                "останутся.'><button class='btn btn-danger'>Удалить"
                "</button></form>"
            )
            actions = (
                "<div class='row-actions'>"
                f"<a class='btn btn-ghost' href='/accounts?edit={item['id']}'>"
                "Изменить</a>"
                f"<a class='btn btn-ghost' href='/accounts?password={item['id']}'>"
                "Пароль</a>" + lock_form + delete_form + "</div>"
            )
            rows.append([
                esc(item["login"]),
                esc(item["full_name"]),
                esc(item["department"]),
                esc(ROLE_LABELS.get(str(item["role"]), str(item["role"]))),
                chip("задан" if has_password.get(int(item["id"])) else "не задан",
                     "ok" if has_password.get(int(item["id"])) else "warn"),
                esc("да" if item["is_active"] else "нет"),
                state,
                actions,
            ])
        form = ""
        add_link = ""
        if current is not None:
            options = "".join(
                f"<option value='{role}'"
                f"{' selected' if current['role'] == role else ''}>"
                f"{ROLE_LABELS[role]}</option>"
                for role in ROLES
            )
            form = (
                "<div class='card'><div class='title'>Изменить учётную запись"
                "</div><form method='post' "
                f"action='/accounts/{current['id']}/role' class='grid'>"
                f"<div><label>Логин</label><input value='{esc(current['login'])}'"
                " readonly></div>"
                "<div><label>ФИО</label><input name='full_name' "
                f"value='{esc(current.get('full_name') or '')}'></div>"
                "<div><label>Подразделение</label><input name='department' "
                f"value='{esc(current.get('department') or '')}'></div>"
                f"<div><label>Роль</label><select name='role'>{options}</select></div>"
                "<div class='actions' style='grid-column:1/-1'>"
                "<button class='btn btn-primary'>Сохранить</button>"
                "<a class='btn btn-ghost' href='/accounts'>Отмена</a>"
                "</div></form></div>"
            )
        elif password_user is not None:
            form = (
                "<div class='card'><div class='title'>Новый пароль</div>"
                "<form method='post' "
                f"action='/accounts/{password_user['id']}/password' class='grid'>"
                "<div><label>Учётная запись</label>"
                f"<input value='{esc(password_user['login'])}' readonly></div>"
                "<div><label>Новый пароль</label>"
                "<input name='password' type='password'></div>"
                "<div class='actions' style='grid-column:1/-1'>"
                "<button class='btn btn-primary'>Сменить пароль</button>"
                "<a class='btn btn-ghost' href='/accounts'>Отмена</a>"
                "</div></form></div>"
            )
        elif new:
            form = (
                "<div class='card'><div class='title'>Новая учётная запись"
                "</div><form method='post' action='/accounts' class='grid'>"
                "<div><label>Логин</label><input name='login'></div>"
                "<div><label>Пароль</label>"
                "<input name='password' type='password'></div>"
                "<div><label>ФИО</label><input name='full_name'></div>"
                "<div><label>Подразделение</label>"
                "<input name='department'></div>"
                "<div><label>Роль</label><select name='role'>"
                + "".join(f"<option value='{role}'>{ROLE_LABELS[role]}</option>"
                          for role in ROLES)
                + "</select></div><div class='actions' style='grid-column:1/-1'>"
                "<button class='btn btn-primary'>Добавить</button>"
                "<a class='btn btn-ghost' href='/accounts'>Отмена</a>"
                "</div></form></div>"
            )
        else:
            add_link = ("<div class='actions'><a class='btn btn-primary' "
                        "href='/accounts?new=1'>Добавить</a></div>")
        body = (
            error_block(error)
            + form + add_link
            + render_table(Table(
                ["Логин", "ФИО", "Подразделение", "Роль", "Пароль", "Вход",
                 "Состояние", "Действия"], rows,
                foot="Логин один для браузера и программы."))
            + "<h2>События учётных записей</h2>"
            + render_table(Table(
                ["Когда", "Событие", "Кто", "Кого", "Адрес", "Подробности"],
                [[
                    esc(to_local_text(str(item.get("occurred_at") or ""))),
                    esc(EVENT_LABELS.get(str(item.get("event_type")),
                                         item.get("event_type"))),
                    esc(item.get("actor")),
                    esc(item.get("target")),
                    esc(item.get("address")),
                    esc(item.get("details")),
                ] for item in auth.events.list(limit=50)],
                foot="Последние 50 событий: вход, блокировка, смена пароля.",
            ))
        )
        return _page(request, account, "Учётные записи", body, "/accounts",
                     "Роли, подразделения, пароли, блокировка и журнал входов.")

    @application.post("/accounts")
    async def account_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        auth: AuthService = application.state.auth
        form = await request.form()
        try:
            auth.add(
                str(form.get("login") or ""), str(form.get("password") or ""),
                str(form.get("role") or "viewer"),
                str(form.get("full_name") or ""),
                str(form.get("department") or ""),
                actor=str(account["login"]),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/role")
    async def account_role(request: Request, account_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        auth: AuthService = application.state.auth
        form = await request.form()
        role = str(form.get("role") or "")
        department = str(form.get("department") or "").strip()
        full_name = str(form.get("full_name") or "").strip()
        try:
            auth.set_role(int(account_id), role,
                          actor=str(account["login"]))
            database.execute(
                "UPDATE app_users SET department = ?, full_name = ? WHERE id = ?",
                (department or None, full_name or None, int(account_id)),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/password")
    async def account_password(request: Request, account_id: int):
        """Сброс пароля администратором: временный пароль и обязательная смена.

        Свой пароль пользователь меняет только на странице «Смена пароля»:
        там проверяется старый пароль. Здесь сброс доступен только
        администратору.
        """
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        form = await request.form()
        text = str(form.get("password") or "")
        try:
            auth.reset_password(int(account_id), text,
                                actor=str(account["login"]))
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/unlock")
    def account_unlock(request: Request, account_id: int):
        """Снять блокировку кнопкой администратора."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        try:
            auth.unlock(int(account_id), actor=str(account["login"]))
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/lock")
    def account_lock(request: Request, account_id: int):
        """Заблокировать учётную запись. Себя заблокировать нельзя."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        try:
            auth.lock(int(account_id), actor_id=int(account["id"]),
                      actor=str(account["login"]))
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    @application.post("/accounts/{account_id}/delete")
    def account_delete(request: Request, account_id: int):
        """Удалить учётную запись: журнал и история за ней сохраняются."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        try:
            auth.delete(int(account_id), actor=str(account["login"]),
                        actor_id=int(account["id"]))
        except CmdbError as exc:
            return RedirectResponse(f"/accounts?error={str(exc)}", status_code=303)
        return RedirectResponse("/accounts", status_code=303)

    # ------------------------------------------------------------------ #
    #  Веб-сервер: состояние и остановка
    # ------------------------------------------------------------------ #
    @application.get("/backups", response_class=HTMLResponse)
    def backups_page(request: Request):
        """Список архивных копий и кнопка «Создать копию» из веб-версии."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        service = application.state.backup
        rows = []
        for path in service.archives():
            stat = path.stat()
            moment = datetime.fromtimestamp(
                stat.st_mtime, tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M")
            rows.append([
                f"<a href='/backups/{esc(path.name)}'>{esc(path.name)}</a>",
                esc(moment),
                esc(f"{stat.st_size / 1024:.0f} КБ"),
                "зашифрована" if path.suffix == ".enc" else "открытая",
            ])
        create = (
            "<form method='post' action='/backups/create' class='actions'>"
            "<button class='btn btn-primary'>Создать копию сейчас</button></form>"
            if not getattr(database, "is_external", False) else
            "<p class='muted'>Для внешней СУБД копию делает сама СУБД.</p>"
        )
        body = (
            create
            + render_table(Table(
                ["Файл", "Создана", "Размер", "Вид"], rows,
                empty="Архивных копий пока нет.",
            ))
        )
        return _page(request, account, "Резервные копии", body, "/backups")

    @application.post("/backups/create")
    def backups_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        try:
            application.state.backup.create("daily")
        except Exception as exc:  # noqa: BLE001 - показываем причину
            return RedirectResponse(f"/backups?error={str(exc)}", status_code=303)
        return RedirectResponse("/backups", status_code=303)

    @application.get("/backups/{name}")
    def backups_download(request: Request, name: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        for path in application.state.backup.archives():
            if path.name == name:
                return FileResponse(path, filename=path.name)
        return HTMLResponse("Копия не найдена", status_code=404)

    @application.get("/server", response_class=HTMLResponse)
    def server_page(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        stats = database.stats()
        counts = " · ".join(
            f"{key}: {value}" for key, value in sorted(stats.items())
        )
        usage = application.state.attachments.usage()
        last_backup = application.state.backup.last()
        last_export = application.state.audit_export.last()
        backup_text = (
            f"{esc(to_local_text(str(last_backup['created_at'])))}, "
            f"{esc(last_backup['name'])}"
            if last_backup else "копий ещё нет"
        )
        export_text = (
            esc(to_local_text(str(last_export.get("exported_at") or "")))
            if last_export.get("exported_at") else "выгрузки ещё нет"
        )
        from utils.qr import qr_data_uri, qr_available, web_url

        section: dict = {}
        try:
            section = dict(application.state.config.section("web") or {})
        except Exception:  # noqa: BLE001 - конфиг без раздела web
            section = {}
        phone_url = web_url(section)
        qr_uri = qr_data_uri(phone_url, scale=5)
        if qr_uri:
            qr_html = (
                f"<p><img src='{qr_uri}' alt='QR-код ссылки на веб-версию' "
                "width='180' height='180'></p>"
            )
        elif not qr_available():
            qr_html = (
                "<p class='muted'>QR-код недоступен: не установлена "
                "библиотека segno. Откройте ссылку вручную.</p>"
            )
        else:
            qr_html = ""
        phone_card = card(
            "С телефона",
            f"<p>Откройте с телефона: <b>{esc(phone_url)}</b></p>"
            + qr_html
            + "<ol><li>Подключите телефон к той же сети, что и компьютер."
            "</li><li>Наведите камеру на QR-код или откройте ссылку "
            "вручную.</li><li>Войдите тем же логином и паролем, что и "
            "в браузере.</li></ol>"
            "<p class='muted'>Ссылка берётся из web.public_url в config.json. "
            "Если поле пустое — из адреса компьютера в сети, порта и HTTPS. "
            "При смене IP-адреса ссылка меняется. Камера в браузере "
            "телефона работает только по https:// (самоподписанный "
            "сертификат — примите предупреждение) или на localhost.</p>"
            "<p class='muted'>Чтобы открыть страницу с телефона, "
            "разрешите порт в брандмауэре Windows и запускайте сервер "
            "с адресом 0.0.0.0.</p>",
        )
        body = (
            phone_card
            + card("Сервер работает",
                 f"<p>Адрес: <b>{esc(request.base_url)}</b></p>"
                 f"<p>База: <code>{esc(application.state.db_path)}</code></p>"
                 f"<p>Схема: v{esc(database.schema_version())}</p>"
                 f"<p class='muted'>{esc(counts)}</p>")
            + card("Вложения",
                   f"<p>Файлов: <b>{usage['files']}</b>, "
                   f"занято {_size(usage['bytes'])} из "
                   f"{usage['quota_mb']} МБ ({usage['percent']}%)</p>"
                   + (chip("папка заполнена", "danger") if usage["full"]
                      else chip("близко к пределу", "warn")
                      if usage["warning"] else ""))
            + card("Копии и журнал",
                   f"<p>Последняя копия: {backup_text}</p>"
                   f"<p>Выгрузка журнала: {export_text}</p>"
                   f"<p>Антивирус: "
                   + (chip("доступен", "ok") if antivirus.available()
                      else chip("не найден", "warn"))
                   + "</p>")
            + card("HTTPS для телефона и другого компьютера",
                   "<p>Сертификат создаётся автоматически при первом запуске веб-версии. "
                   "Локальные адреса и имя компьютера попадут в сертификат автоматически.</p>"
                   "<p>Сертификат действует до: " + esc(__import__("web.server",fromlist=["WebServerController"]).WebServerController(db_path=application.state.db_path).cert_expiry()) + "</p>" if __import__("web.server",fromlist=["WebServerController"]).WebServerController(db_path=application.state.db_path).cert_expiry() else ""
                   "<form method='post' action='/server/https'>"
                   "<button class='btn btn-primary'>Перегенерировать HTTPS</button>"
                   "</form>"
                   "<p class='muted'>После включения перезапустите сервер "
                   "в программе и откройте адрес https://&lt;адрес ПК&gt;:порт. "
                   "Браузер покажет предупреждение самоподписанного "
                   "сертификата — выберите «Дополнительно → Перейти».</p>")
            + card("Запуск и остановка",
                   "<p>Сервер запускает и останавливает только программа: "
                   "пункт меню «Веб-сервер…». Там же запуск на другом "
                   "компьютере и кнопка «Открыть в браузере».</p>"
                   "<p class='muted'>Из браузера остановить сервер нельзя: "
                   "все управление — из программы.</p>")
        )
        return _page(request, account, "Веб-сервер", body, "/server",
                     "Состояние сервера веб-версии.")

    @application.post("/server/https")
    def server_https(request: Request):
        """Создаёт самоподписанный сертификат и включает HTTPS."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.denied(account, "admin"):
            return _denied(account)
        from web.server import WebServerController

        controller = WebServerController(db_path=application.state.db_path)
        result = controller.ensure_https()
        return RedirectResponse(
            "/server?https=" + ("ok" if result.get("ok") else "error"),
            status_code=303,
        )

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
                "SELECT * FROM devices WHERE valid_to IS NULL"
                " AND IFNULL(is_draft, 0) = 0" + condition
                + " ORDER BY inventory_no", tuple(params))
        ]
        return JSONResponse({"items": rows, "count": len(rows)})

    # ------------------------------------------------------------------ #
    #  Граф связей КЕ, иерархия, ITSM и портал заявителя
    # ------------------------------------------------------------------ #
    from services.itsm_service import (
        ACTIVITY_LABELS, ALLOWED_TRANSITIONS, PRIORITY_LABELS,
        STATUS_LABELS, TICKET_TYPES,
    )

    async def _payload(request: Request) -> dict:
        """Тело запроса: JSON или поля формы."""
        content_type = str(request.headers.get("content-type") or "").lower()
        if "application/json" in content_type:
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                return {}
            return dict(data or {}) if isinstance(data, dict) else {}
        return dict(await request.form())

    def _api_error(exc: CmdbError) -> JSONResponse:
        status = 400
        if exc.__class__.__name__ == "NotFoundError":
            status = 404
        elif exc.__class__.__name__ == "ConflictError":
            status = 409
        return JSONResponse({"detail": str(exc)}, status_code=status)

    def _portal_ready(request: Request):
        account = _login_or_none(request)
        if account is None:
            return None, JSONResponse({"detail": "Вход не выполнен"},
                                      status_code=401)
        if access.role_of(account) not in ("requester", "admin", "editor"):
            return None, JSONResponse({"detail": "Нет прав"}, status_code=403)
        return account, None

    @application.get("/api/ci/{device}/relationships")
    def api_ci_list(request: Request, device: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        items = services_for(request, account).ci_relationships.list_for_device(device)
        return JSONResponse({"items": items, "count": len(items)})

    @application.post("/api/ci/relationships")
    async def api_ci_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            created = services_for(request, account).ci_relationships.add(
                data.get("parent") or data.get("parent_device_id") or "",
                data.get("child") or data.get("child_device_id") or "",
                str(data.get("relation_type") or "connected_to"),
                str(data.get("comment") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(created, status_code=201)

    @application.delete("/api/ci/relationships/{relation_id}")
    async def api_ci_close(request: Request, relation_id: int):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        try:
            services_for(request, account).ci_relationships.close(int(relation_id))
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse({"ok": True})

    @application.get("/api/org/departments/tree")
    def api_departments_tree(request: Request):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        tree = services_for(request, account).organization.department_tree()
        return JSONResponse({"items": tree})

    @application.get("/api/org/locations/tree")
    def api_locations_tree(request: Request):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        tree = services_for(request, account).organization.location_tree()
        return JSONResponse({"items": tree})

    @application.get("/api/tickets")
    def api_tickets(request: Request, type: str = "", status: str = "",
                    mine: int = 0, mygroups: int = 0, overdue: int = 0,
                    device: str = "", group: int = 0, q: str = ""):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        login = str(account["login"])
        items = services_for(request, account).itsm.list_tickets(
            ticket_type=type, status=status,
            group_id=int(group) if group else None,
            mine_login=login if mine else "",
            my_groups_unassigned_login=login if mygroups else "",
            overdue=bool(overdue), device=device, search=q,
        )
        for item in items:
            item["overdue"] = services_for(request, account).itsm.is_overdue(item)
        return JSONResponse({"items": items, "count": len(items)})

    @application.post("/api/tickets")
    async def api_ticket_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        devices = data.get("devices") or []
        if isinstance(devices, str):
            devices = [item.strip() for item in devices.split(",") if item.strip()]
        try:
            created = services_for(request, account).itsm.create_ticket(
                str(data.get("ticket_type") or "interaction"),
                str(data.get("title") or ""),
                str(data.get("description") or ""),
                requester=data.get("requester") or None,
                assignment_group_id=int(data["assignment_group_id"])
                if data.get("assignment_group_id") else None,
                priority=str(data.get("priority") or "medium"),
                assignee_login=str(data.get("assignee_login") or ""),
                parent_ticket_id=int(data["parent_ticket_id"])
                if str(data.get("parent_ticket_id") or "").isdigit() else None,
                change_risk=str(data.get("change_risk") or ""),
                rollback_plan=str(data.get("rollback_plan") or ""),
                devices=devices,
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(created, status_code=201)

    @application.get("/api/tickets/{number}")
    def api_ticket_get(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        itsm = services_for(request, account).itsm
        ticket = itsm.get_ticket(number)
        if ticket is None:
            return JSONResponse({"detail": "Тикет не найден"}, status_code=404)
        ticket["overdue"] = itsm.is_overdue(ticket)
        ticket["devices"] = itsm.list_devices(number)
        ticket["activities"] = itsm.list_activities(number)
        ticket["chain"] = itsm.chain(number)
        return JSONResponse(ticket)

    @application.post("/api/tickets/{number}/status")
    async def api_ticket_status(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            ticket = services_for(request, account).itsm.change_status(
                number, str(data.get("status") or ""),
                message=str(data.get("message") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)

    @application.post("/api/tickets/{number}/take")
    async def api_ticket_take(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        try:
            ticket = services_for(request, account).itsm.take(
                number, str(account["login"])
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)

    @application.post("/api/tickets/{number}/escalate")
    async def api_ticket_escalate(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            created = services_for(request, account).itsm.escalate_to_incident(
                number, title=str(data.get("title") or ""),
                description=str(data.get("description") or ""),
                priority=str(data.get("priority") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(created, status_code=201)

    @application.post("/api/tickets/{number}/change")
    async def api_ticket_change(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            created = services_for(request, account).itsm.create_change(
                number, title=str(data.get("title") or ""),
                description=str(data.get("description") or ""),
                rollback_plan=str(data.get("rollback_plan") or ""),
                change_risk=str(data.get("change_risk") or ""),
                priority=str(data.get("priority") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(created, status_code=201)

    @application.post("/api/tickets/{number}/comments")
    async def api_ticket_comment(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            ident = services_for(request, account).itsm.add_activity(
                number, str(data.get("message") or ""),
                activity_type=str(data.get("activity_type") or "comment"),
                is_public=bool(data.get("is_public")),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse({"activity_id": ident}, status_code=201)

    # --- Страницы ITSM --------------------------------------------------
    @application.get("/tickets", response_class=HTMLResponse)
    def tickets_page(request: Request, type: str = "", status: str = "",
                     mine: int = 0, mygroups: int = 0, overdue: int = 0,
                     device: str = "", group: int = 0, q: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        login = str(account["login"])
        itsm = services_for(request, account).itsm
        items = itsm.list_tickets(
            ticket_type=type, status=status,
            group_id=int(group) if group else None,
            mine_login=login if mine else "",
            my_groups_unassigned_login=login if mygroups else "",
            overdue=bool(overdue), device=device, search=q,
        )
        rows = []
        for item in items:
            number = str(item["ticket_number"])
            overdue_mark = "просрочен" if itsm.is_overdue(item) else ""
            rows.append([
                f"<a href='/tickets/{esc(number)}'>{esc(number)}</a>",
                esc(TICKET_TYPES.get(str(item["ticket_type"]), ("", "", ""))[0]),
                f"<a href='/tickets/{esc(number)}'>{esc(item.get('title'))}</a>",
                esc(STATUS_LABELS.get(str(item.get("status")), item.get("status"))),
                esc(PRIORITY_LABELS.get(str(item.get("priority")), item.get("priority"))),
                esc(item.get("assignment_group_name") or ""),
                esc(item.get("assignee_login") or ""),
                esc(item.get("sla_due_at") or ""),
                esc(overdue_mark),
            ])
        filters = (
            "<p class='actions'>"
            f"<a class='btn btn-ghost' href='/tickets?mine=1'>Мои тикеты</a>"
            f"<a class='btn btn-ghost' href='/tickets?mygroups=1'>"
            "Тикеты моих групп (неназначенные)</a>"
            f"<a class='btn btn-ghost' href='/tickets?overdue=1'>Просроченные SLA</a>"
            f"<a class='btn btn-ghost' href='/tickets?type=incident'>Инциденты</a>"
            f"<a class='btn btn-ghost' href='/tickets?type=change'>Изменения</a>"
            "</p>"
            + "<form method='get' action='/tickets' class='actions'>"
            f"<input name='device' placeholder='КЕ: инв. номер' value='{esc(device)}'>"
            f"<input name='q' placeholder='Поиск' value='{esc(q)}'>"
            "<button class='btn btn-secondary'>Найти</button></form>"
        )
        groups = itsm.list_groups()
        options = "".join(
            f"<option value='{int(g['group_id'])}'>{esc(g['name'])}</option>"
            for g in groups
        )
        # Мультивыбор всей техники: связанная с создателем отмечена заранее.
        device_checks = "".join(
            f"<label class='checkbox'><input type='checkbox' name='devices' "
            f"value='{esc(dev.get('inventory_no') or '')}'"
            f"{' checked' if dev.get('linked') else ''}> "
            f"{esc(dev.get('inventory_no') or '')} {esc(dev.get('name') or '')}"
            "</label>"
            for dev in itsm.ticket_devices(login)
        ) or "<p class='muted checkbox-empty'>Техники в базе нет.</p>"
        create = card(
            "Новый тикет",
            "<form method='post' action='/tickets/create' class='grid'>"
            "<div><label>Тип</label><select name='ticket_type'>"
            + "".join(
                f"<option value='{code}'>{esc(info[0])}</option>"
                for code, info in TICKET_TYPES.items()
            )
            + "</select></div><div><label>Краткое описание</label>"
            "<input name='title' required></div>"
            "<div><label>Приоритет</label><select name='priority'>"
            + "".join(
                f"<option value='{code}'>{esc(label)}</option>"
                for code, label in PRIORITY_LABELS.items()
            )
            + "</select></div><div><label>Группа</label><select name='assignment_group_id'>"
            "<option value=''>—</option>" + options + "</select></div>"
            "<div style='grid-column:1/-1'><label>Описание</label>"
            "<textarea name='description' rows='3'></textarea></div>"
            "<div style='grid-column:1/-1'><label>"
            "КЕ (инвентарные номера, можно выбрать несколько)</label>"
            f"<div class='checkbox-list'>{device_checks}</div></div>"
            "<div><label>Риск изменения (CHG)</label>"
            "<input name='change_risk'></div>"
            "<div><label>План отката (CHG)</label>"
            "<input name='rollback_plan'></div>"
            "<div style='grid-column:1/-1'><button class='btn btn-primary'>"
            "Создать</button></div></form>",
        )
        body = (
            create + filters
            + render_table(Table(
                ["Номер", "Тип", "Название", "Статус", "Приоритет",
                 "Группа", "Исполнитель", "SLA до", ""],
                rows, empty="Тикетов пока нет.",
            ))
        )
        return _page(request, account, "Заявки и изменения", body, "/tickets")

    @application.post("/tickets/create")
    async def tickets_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        raw_devices = form.getlist("devices")
        if len(raw_devices) == 1 and "," in str(raw_devices[0]):
            devices = [
                item.strip() for item in str(raw_devices[0]).split(",")
                if item.strip()
            ]
        else:
            devices = [
                str(item).strip() for item in raw_devices if str(item).strip()
            ]
        try:
            created = services_for(request, account).itsm.create_ticket(
                str(form.get("ticket_type") or "interaction"),
                str(form.get("title") or ""),
                str(form.get("description") or ""),
                assignment_group_id=int(form["assignment_group_id"])
                if str(form.get("assignment_group_id") or "").isdigit() else None,
                priority=str(form.get("priority") or "medium"),
                change_risk=str(form.get("change_risk") or ""),
                rollback_plan=str(form.get("rollback_plan") or ""),
                devices=devices,
            )
        except CmdbError as exc:
            return RedirectResponse("/tickets?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{created['ticket_number']}", status_code=303)

    @application.get("/tickets/{number}", response_class=HTMLResponse)
    def ticket_page(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        itsm = services_for(request, account).itsm
        ticket = itsm.get_ticket(number)
        if ticket is None:
            return HTMLResponse("Тикет не найден", status_code=404)
        can_write = access.can_write(account)
        chain = itsm.chain(number)
        crumbs = " → ".join(
            f"<a href='/tickets/{esc(item['ticket_number'])}'>"
            f"{esc(item['ticket_number'])}</a> ({esc(STATUS_LABELS.get(str(item['status']), str(item['status']))) })"
            for item in chain["path"]
        )
        for child in chain["children"]:
            crumbs += ("<br>→ " + f"<a href='/tickets/{esc(child['ticket_number'])}'>"
                       f"{esc(child['ticket_number'])}</a> "
                       f"({esc(STATUS_LABELS.get(str(child['status']), str(child['status']))) })")
        devices = itsm.list_devices(number)
        dev_rows = [
            [esc(item.get("device_type") or ""), esc(item.get("inventory_no") or ""),
             esc(item.get("name") or ""),
             (f"<form method='post' action='/tickets/{esc(number)}/device-remove'>"
              f"<input type='hidden' name='device' value='{esc(item.get('inventory_no') or '')}'>"
              "<button class='btn btn-ghost'>Убрать</button></form>" if can_write else "")]
            for item in devices
        ]
        acts = itsm.list_activities(number)
        act_html = "".join(
            f"<p><b>{esc(item['created_at'])}</b> — {esc(item['author_login'])} "
            f"({esc(ACTIVITY_LABELS.get(str(item['activity_type']), str(item['activity_type']))) })"
            f"{'' if not int(item.get('is_public') or 0) else ' [публично]'}<br>"
            f"{esc(item.get('message') or '')}</p>"
            for item in acts
        ) or "<p class='muted'>Записей нет.</p>"
        attachments = services_for(request, account).attachments.list("tickets", number)
        att_html = "".join(
            f"<p><a href='/attachment/{int(item['attachment_id'])}'>{esc(item['file_name'])}</a> "
            f"{esc(item.get('caption') or '')}</p>"
            for item in attachments
        ) or "<p class='muted'>Вложений нет.</p>"
        actions = ""
        if can_write:
            actions += (
                f"<form method='post' action='/tickets/{esc(number)}/take' style='display:inline'>"
                "<button class='btn btn-primary'>Взять в работу</button></form> "
            )
            for target in ALLOWED_TRANSITIONS.get(str(ticket["status"]), ()):
                actions += (
                    f"<form method='post' action='/tickets/{esc(number)}/status' style='display:inline'>"
                    f"<input type='hidden' name='status' value='{esc(target)}'>"
                    f"<button class='btn btn-secondary'>→ {esc(STATUS_LABELS.get(target, target))}</button>"
                    "</form> "
                )
            if ticket["ticket_type"] == "interaction" and ticket["status"] != "escalated":
                actions += (
                    f"<form method='post' action='/tickets/{esc(number)}/escalate' style='display:inline'>"
                    "<button class='btn btn-danger'>Эскалировать в инцидент</button></form> "
                )
            if ticket["ticket_type"] == "incident":
                actions += (
                    f"<form method='post' action='/tickets/{esc(number)}/change' style='display:inline'>"
                    "<button class='btn btn-secondary'>Создать изменение</button></form> "
                )
        groups = itsm.list_groups()
        group_options = "".join(
            f"<option value='{int(g['group_id'])}'"
            f"{' selected' if int(ticket.get('assignment_group_id') or 0) == int(g['group_id']) else ''}>"
            f"{esc(g['name'])}</option>"
            for g in groups
        )
        detail = card(
            f"{ticket['ticket_number']} — {ticket.get('title') or ''}",
            f"<p>Тип: <b>{esc(TICKET_TYPES.get(str(ticket['ticket_type']), ('', '', ''))[0])}</b> · "
            f"Статус: <b>{esc(STATUS_LABELS.get(str(ticket['status']), str(ticket['status'])))}</b> · "
            f"Приоритет: <b>{esc(PRIORITY_LABELS.get(str(ticket['priority']), str(ticket['priority'])))}</b></p>"
            f"<p>Группа: {esc(ticket.get('assignment_group_name') or '—')} · "
            f"Исполнитель: {esc(ticket.get('assignee_login') or '—')} · "
            f"Заявитель: {esc(ticket.get('requester_fio') or ticket.get('requester_login') or '—')}</p>"
            f"<p>SLA до: {esc(ticket.get('sla_due_at') or '—')}"
            + (" · <b>просрочен</b>" if itsm.is_overdue(ticket) else "")
            + (f"<br>Риск: {esc(ticket.get('change_risk') or '—')} · "
               f"План отката: {esc(ticket.get('rollback_plan') or '—')}"
               if ticket["ticket_type"] == "change" else "")
            + f"<p>{esc(ticket.get('description') or '')}</p>"
            + (f"<p>Решение: {esc(ticket.get('resolution_summary') or '')}</p>"
               if ticket.get("resolution_summary") else "")
            + (f"<p class='actions'>{actions}</p>" if actions else "")
            + (f"<form method='post' action='/tickets/{esc(number)}/assign' class='actions'>"
               f"<select name='assignment_group_id'><option value=''>— группа —</option>"
               f"{group_options}</select>"
               f"<input name='assignee_login' placeholder='логин исполнителя' "
               f"value='{esc(ticket.get('assignee_login') or '')}'>"
               "<button class='btn btn-secondary'>Назначить</button></form>"
               if can_write else "")
            + f"<p>Цепочка: {crumbs}</p>",
        )
        body = (
            detail
            + card("Связанные КЕ", render_table(Table(
                ["Тип", "Инв. №", "Название", ""], dev_rows,
                empty="КЕ не связаны.",
            )) + (f"<form method='post' action='/tickets/{esc(number)}/device-add' class='actions'>"
                  "<input name='device' placeholder='инвентарный номер'>"
                  "<button class='btn btn-secondary'>Добавить КЕ</button></form>"
                  if can_write else ""),)
            + card("Ход работ", act_html
                   + (f"<form method='post' action='/tickets/{esc(number)}/comment'>"
                      "<textarea name='message' rows='2' style='width:100%'></textarea>"
                      "<label><input type='checkbox' name='is_public' value='1'> Видно заявителю</label> "
                      "<button class='btn btn-primary'>Добавить запись</button></form>"
                      if can_write else ""))
            + card("Вложения", att_html
                   + "<form method='post' action='/tickets/" + esc(number)
                   + "/attach' enctype='multipart/form-data' class='actions'>"
                   "<input type='file' name='file'><input name='caption' placeholder='подпись'>"
                   "<button class='btn btn-secondary'>Приложить</button></form>")
        )
        return _page(request, account, f"Тикет {number}", body, "/tickets")

    @application.post("/tickets/{number}/status")
    async def ticket_status_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.change_status(
                number, str(form.get("status") or ""),
                message=str(form.get("message") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/take")
    async def ticket_take_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        try:
            services_for(request, account).itsm.take(number, str(account["login"]))
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/assign")
    async def ticket_assign_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            group_text = str(form.get("assignment_group_id") or "").strip()
            services_for(request, account).itsm.assign(
                number,
                group_id=int(group_text) if group_text.isdigit() else None,
                assignee_login=str(form.get("assignee_login") or "").strip(),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/comment")
    async def ticket_comment_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.add_activity(
                number, str(form.get("message") or ""),
                is_public=bool(form.get("is_public")),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/escalate")
    async def ticket_escalate_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        try:
            created = services_for(request, account).itsm.escalate_to_incident(number)
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{created['ticket_number']}", status_code=303)

    @application.post("/tickets/{number}/change")
    async def ticket_change_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            created = services_for(request, account).itsm.create_change(
                number,
                rollback_plan=str(form.get("rollback_plan") or ""),
                change_risk=str(form.get("change_risk") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{created['ticket_number']}", status_code=303)

    @application.post("/tickets/{number}/device-add")
    async def ticket_device_add(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.add_device(
                number, str(form.get("device") or "")
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/device-remove")
    async def ticket_device_remove(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        services_for(request, account).itsm.remove_device(
            number, str(form.get("device") or "")
        )
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    async def _ticket_upload(request: Request, account: dict, number: str,
                             entity_key: str) -> None:
        form = await request.form()
        upload = form.get("file")
        caption = str(form.get("caption") or "")
        if upload is None or not getattr(upload, "filename", ""):
            return
        suffix = Path(str(upload.filename)).suffix
        handle, temp_name = tempfile.mkstemp(suffix=suffix)
        os.close(handle)
        try:
            written = 0
            with open(temp_name, "wb") as target:
                while True:
                    chunk = upload.file.read(64 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_FILE_BYTES:
                        raise ValueError("Файл больше предела")
                    target.write(chunk)
            services_for(request, account).attachments.add(
                "tickets", entity_key, temp_name, caption,
                str(account["login"]), file_name=str(upload.filename),
            )
        except (CmdbError, ValueError, OSError):
            pass
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass

    @application.post("/tickets/{number}/attach")
    async def ticket_attach(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        await _ticket_upload(request, account, number, number)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    # --- Иерархия подразделений и локаций (страница) -------------------
    @application.get("/org", response_class=HTMLResponse)
    def org_page(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        org = services_for(request, account).organization
        is_admin = access.is_admin(account)

        def render_nodes(nodes: list[dict], ident: str) -> str:
            items = []
            for node in nodes:
                form = ""
                if is_admin:
                    form = (
                        f"<form method='post' action='/org/{ident}/{int(node[ident])}/delete' "
                        "style='display:inline'><button class='btn btn-ghost'>Удалить</button></form>"
                    )
                items.append(
                    f"<li>{esc(node['name'])} ({esc(node.get('code') or node.get('location_type') or '')}) {form}"
                    + (f"<ul>{render_nodes(node.get('children') or [], ident)}</ul>"
                       if node.get("children") else "")
                    + "</li>"
                )
            return "".join(items)

        deps = org.department_tree()
        locs = org.location_tree()
        dep_options = "".join(
            f"<option value='{int(item['department_id'])}'>{esc(item['name'])}</option>"
            for item in org.list_departments()
        )
        loc_options = "".join(
            f"<option value='{int(item['location_id'])}'>{esc(item['name'])}</option>"
            for item in org.list_locations()
        )
        forms = ""
        if is_admin:
            forms = (
                card("Новое подразделение",
                     "<form method='post' action='/org/departments/create' class='grid'>"
                     "<div><label>Название</label><input name='name' required></div>"
                     "<div><label>Код</label><input name='code'></div>"
                     "<div><label>Родитель</label><select name='parent_id'><option value=''>—</option>"
                     + dep_options + "</select></div>"
                     "<div><button class='btn btn-primary'>Добавить</button></div></form>")+
                card("Новая локация",
                     "<form method='post' action='/org/locations/create' class='grid'>"
                     "<div><label>Название</label><input name='name' required></div>"
                     "<div><label>Тип</label><input name='location_type' value='room'></div>"
                     "<div><label>Родитель</label><select name='parent_id'><option value=''>—</option>"
                     + loc_options + "</select></div>"
                     "<div><button class='btn btn-primary'>Добавить</button></div></form>")
            )
        body = (
            card("Подразделения", f"<ul>{render_nodes(deps, 'department_id')}</ul>")
            + card("Локации", f"<ul>{render_nodes(locs, 'location_id')}</ul>")
            + forms
        )
        return _page(request, account, "Подразделения и локации", body, "/org")

    @application.post("/org/{kind}/create")
    async def org_create(request: Request, kind: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        form = await request.form()
        org = services_for(request, account).organization
        parent = str(form.get("parent_id") or "").strip()
        try:
            if kind == "departments":
                org.create_department(str(form.get("name") or ""),
                                      str(form.get("code") or ""),
                                      int(parent) if parent.isdigit() else None)
            elif kind == "locations":
                org.create_location(str(form.get("name") or ""),
                                    str(form.get("location_type") or "room"),
                                    int(parent) if parent.isdigit() else None)
        except CmdbError as exc:
            return RedirectResponse("/org?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/org", status_code=303)

    @application.post("/org/departments/{ident}/delete")
    async def org_dep_delete(request: Request, ident: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        try:
            services_for(request, account).organization.delete_department(ident)
        except CmdbError as exc:
            return RedirectResponse("/org?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/org", status_code=303)

    @application.post("/org/locations/{ident}/delete")
    async def org_loc_delete(request: Request, ident: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        try:
            services_for(request, account).organization.delete_location(ident)
        except CmdbError as exc:
            return RedirectResponse("/org?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/org", status_code=303)

    # --- Рабочие группы и SLA (страница) -------------------------------
    @application.get("/itsm/groups", response_class=HTMLResponse)
    def itsm_groups_page(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        itsm = services_for(request, account).itsm
        users = itsm.available_users()
        blocks = []
        for group in itsm.list_groups():
            members = itsm.group_members(int(group["group_id"]))
            member_rows = [
                [esc(item["login"]), esc(item.get("full_name") or ""),
                 "руководитель" if int(item.get("is_lead") or 0) else "",
                 f"<form method='post' action='/itsm/groups/{int(group['group_id'])}/members/{int(item['app_user_id'])}/remove'>"
                 "<button class='btn btn-ghost'>Убрать</button></form>"]
                for item in members
            ]
            options = "".join(
                f"<option value='{int(item['app_user_id'])}'>{esc(item['login'])}"
                f"{(' — ' + esc(item['full_name'])) if item.get('full_name') else ''}</option>"
                for item in users
            )
            blocks.append(card(
                f"{group['name']} ({group['code']})",
                render_table(Table(["Логин", "ФИО", "Роль", ""], member_rows,
                                   empty="Участников нет."))
                + f"<form method='post' action='/itsm/groups/{int(group['group_id'])}/members' class='actions'>"
                f"<select name='app_user_id'>{options}</select>"
                "<label><input type='checkbox' name='is_lead' value='1'> руководитель</label>"
                "<button class='btn btn-primary'>Добавить участника</button></form>"
                + f"<form method='post' action='/itsm/groups/{int(group['group_id'])}/delete'>"
                "<button class='btn btn-danger'>Удалить группу</button></form>",
            ))
        group_options = "".join(
            f"<option value='{int(item['group_id'])}'>{esc(item['name'])}</option>"
            for item in itsm.list_groups()
        )
        create_group = card(
            "Новая рабочая группа",
            "<form method='post' action='/itsm/groups' class='grid'>"
            "<div><label>Код</label><input name='code' required></div>"
            "<div><label>Название</label><input name='name' required></div>"
            "<div style='grid-column:1/-1'><label>Описание</label>"
            "<input name='description'></div>"
            "<div><button class='btn btn-primary'>Создать</button></div></form>",
        )
        rules = itsm.list_sla_rules()
        rule_rows = [
            [esc(item["ticket_type"]), esc(item["priority"]),
             esc(item["response_minutes"]), esc(item["resolution_minutes"]),
             "да" if int(item.get("active") or 0) else "нет",
             esc(item.get("description") or "")]
            for item in rules
        ]
        sla_card = card(
            "Правила SLA",
            render_table(Table(
                ["Тип", "Приоритет", "Реакция, мин", "Решение, мин",
                 "Действует", "Описание"],
                rule_rows,
            ))
            + "<form method='post' action='/itsm/sla' class='grid'>"
            "<div><label>Тип</label><select name='ticket_type'>"
            + "".join(f"<option value='{code}'>{code}</option>" for code in TICKET_TYPES)
            + "</select></div><div><label>Приоритет</label><select name='priority'>"
            + "".join(f"<option value='{code}'>{code}</option>"
                      for code in PRIORITY_LABELS)
            + "</select></div><div><label>Реакция, мин</label>"
            "<input name='response_minutes' type='number' value='240'></div>"
            "<div><label>Решение, мин</label>"
            "<input name='resolution_minutes' type='number' value='1440'></div>"
            "<div><label>Описание</label><input name='description'></div>"
            "<div><button class='btn btn-primary'>Сохранить правило</button></div></form>",
        )
        body = create_group + "".join(blocks) + sla_card
        return _page(request, account, "Рабочие группы и SLA", body, "/itsm/groups")

    @application.post("/itsm/groups")
    async def itsm_group_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.create_group(
                str(form.get("code") or ""), str(form.get("name") or ""),
                str(form.get("description") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse("/itsm/groups?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/itsm/groups", status_code=303)

    @application.post("/itsm/groups/{group_id}/delete")
    async def itsm_group_delete(request: Request, group_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        try:
            services_for(request, account).itsm.delete_group(group_id)
        except CmdbError as exc:
            return RedirectResponse("/itsm/groups?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/itsm/groups", status_code=303)

    @application.post("/itsm/groups/{group_id}/members")
    async def itsm_member_add(request: Request, group_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.add_member(
                group_id, int(form.get("app_user_id") or 0),
                bool(form.get("is_lead")),
            )
        except (CmdbError, ValueError) as exc:
            return RedirectResponse("/itsm/groups?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/itsm/groups", status_code=303)

    @application.post("/itsm/groups/{group_id}/members/{account_id}/remove")
    async def itsm_member_remove(request: Request, group_id: int, account_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        services_for(request, account).itsm.remove_member(group_id, account_id)
        return RedirectResponse("/itsm/groups", status_code=303)

    @application.post("/itsm/sla")
    async def itsm_sla_save(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.save_sla_rule(
                str(form.get("ticket_type") or ""),
                str(form.get("priority") or ""),
                int(form.get("response_minutes") or 0),
                int(form.get("resolution_minutes") or 0),
                bool(form.get("active", "1")),
                description=str(form.get("description") or ""),
            )
        except (CmdbError, ValueError) as exc:
            return RedirectResponse("/itsm/groups?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/itsm/groups", status_code=303)

    if portal_enabled(config):
        # --- Портал заявителя ----------------------------------------------
        @application.get("/portal", response_class=HTMLResponse)
        def portal_home(request: Request):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            itsm = services_for(request, account).itsm
            items = itsm.catalog_items()
            wanted = {"password-reset", "hardware-failure", "cartridge-replacement"}
            cards_items = [item for item in items if str(item.get("code")) in wanted]
            if not cards_items:
                cards_items = items
            tiles = (
                "<div class='tile-grid'>"
                + "".join(
                    f"<a class='tile' href='/portal/new?item={int(item['item_id'])}'>"
                    f"<b>{esc(item['name'])}</b><span>"
                    f"{esc(item.get('category') or '')} — "
                    f"{esc(item.get('description') or '')}</span></a>"
                    for item in cards_items
                )
                + "</div>"
            ) if cards_items else "<p class='muted'>Активных шаблонов нет.</p>"
            body = (
                card("Подать заявку", tiles)
                + card("Мои заявки",
                       "<p><a class='btn btn-primary' href='/portal/tickets'>"
                       "Открыть мои заявки</a></p>")
            )
            return _page(request, account, "Портал заявителя", body, "/portal")

        @application.get("/portal/new", response_class=HTMLResponse)
        def portal_new(request: Request, item: int = 0, error: str = ""):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            services = services_for(request, account)
            itsm = services.itsm
            templates = itsm.catalog_items()
            if not templates:
                return _page(request, account, "Подать заявку",
                             card("Подать заявку", "<p class='muted'>Шаблонов нет.</p>"),
                             "/portal/new")
            wanted = {"password-reset", "hardware-failure", "cartridge-replacement"}
            preferred = [t for t in templates if str(t.get("code")) in wanted]
            if preferred:
                templates = preferred
            if not item:
                item = int(templates[0]["item_id"])
            current = next((t for t in templates if int(t["item_id"]) == int(item or 0)),
                           templates[0])
            login = str(account["login"])
            devices = itsm.requester_devices(login)
            all_devices = itsm.ticket_devices(login)
            is_cartridge = (
                str(current.get("code")) == "cartridge-replacement"
                or "картридж" in str(current.get("name") or "").lower()
            )

            def device_label(dev: dict) -> str:
                """Подпись строки справочника техники."""
                kind = EQUIPMENT_LABELS.get(
                    str(dev.get("device_type") or ""),
                    str(dev.get("device_type") or ""),
                )
                parts = [str(dev.get("inventory_no") or ""),
                         str(dev.get("name") or ""), kind]
                return " ".join(part for part in parts if part).strip()

            linked_checks = "".join(
                f"<label class='checkbox'><input type='checkbox' name='devices' "
                f"value='{esc(dev.get('inventory_no') or '')}' checked> "
                f"{esc(dev.get('inventory_no') or '')} {esc(dev.get('name') or '')} "
                f"({esc(dev.get('source') or '')})</label>"
                for dev in devices
            ) or "<p class='muted checkbox-empty'>Закреплённой техники нет.</p>"
            other_devices = [dev for dev in all_devices if not dev.get("linked")]
            all_checks = "".join(
                f"<label class='checkbox'><input type='checkbox' name='devices' "
                f"value='{esc(dev.get('inventory_no') or '')}'> "
                f"{esc(device_label(dev))}</label>"
                for dev in other_devices
            ) or "<p class='muted checkbox-empty'>Техники в базе нет.</p>"
            template_options = "".join(
                f"<option value='{int(t['item_id'])}'"
                f"{' selected' if int(t['item_id']) == int(current['item_id']) else ''}>"
                f"{esc(t['name'])}</option>"
                for t in templates
            )
            # Принтеры для замены картриджа: любой принтер из справочника.
            printer_options = "<option value=''>— выберите принтер —</option>" + "".join(
                f"<option value='{int(dev['device_id'])}'>"
                f"{esc(device_label(dev))}</option>"
                for dev in all_devices
                if str(dev.get("device_type") or "") == "printer"
            )
            cartridge_options = "<option value=''>— автоподстановка —</option>"
            for cartridge in services.maintenance.cartridges():
                cartridge_options += (
                    f"<option value='{int(cartridge['cartridge_id'])}'>"
                    f"{esc(cartridge['model'])}</option>"
                )
            extra = ""
            if is_cartridge:
                extra = (
                    "<div><label>Принтер</label>"
                    f"<select name='printer_device'>{printer_options}</select></div>"
                    "<div><label>Картридж</label>"
                    f"<select name='cartridge_id'>{cartridge_options}</select></div>"
                    "<p class='hint-line muted' style='grid-column:1/-1'>"
                    "Если для принтера подходит один картридж, "
                    "он подставится автоматически.</p>"
                )
            body = card(
                "Подать заявку",
                "<form method='get' action='/portal/new' class='actions'>"
                "<label style='display:flex;align-items:center;gap:8px;margin:0'>"
                "Шаблон "
                f"<select name='item' data-submit style='max-width:340px'>"
                f"{template_options}</select></label>"
                "<noscript><button class='btn btn-secondary'>Показать</button>"
                "</noscript></form>"
                + error_block(error)
                + "<form method='post' action='/portal/tickets' "
                "enctype='multipart/form-data' class='grid'>"
                f"<input type='hidden' name='item_id' value='{int(current['item_id'])}'>"
                "<div style='grid-column:1/-1'><label>Тема</label>"
                f"<input name='title' value='{esc(current.get('name') or '')}' "
                "required></div>"
                "<div style='grid-column:1/-1'>"
                "<label>Техника (закреплённая за вами)</label>"
                f"<div class='checkbox-list'>{linked_checks}</div>"
                "<details class='other-ke'>"
                "<summary class='btn btn-secondary'>Другие КЕ</summary>"
                f"<div class='checkbox-list'>{all_checks}</div></details></div>"
                + extra +
                "<div style='grid-column:1/-1'><label>Что случилось</label>"
                f"<textarea name='description' rows='4' required>"
                f"{esc(current.get('description') or '')}</textarea></div>"
                "<div><label>Вложение</label><input type='file' name='file'></div>"
                "<div class='actions' style='grid-column:1/-1'>"
                "<button class='btn btn-primary'>Отправить</button>"
                "<a class='btn btn-ghost' href='/portal'>Отмена</a></div>"
                "</form>",
            )
            return _page(request, account, "Подать заявку", body, "/portal/new")

        @application.post("/portal/tickets")
        async def portal_create(request: Request):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            form = await request.form()
            login = str(account["login"])
            item_text = str(form.get("item_id") or "").strip()
            devices = [str(x).strip() for x in form.getlist("devices") if str(x).strip()]
            device_text = str(form.get("device") or "").strip()
            if device_text and device_text not in devices:
                devices.append(device_text)
            printer_text = str(form.get("printer_device") or "").strip()
            if printer_text and printer_text not in devices:
                devices.append(printer_text)
            cartridge_text = str(form.get("cartridge_id") or "").strip()
            cartridge_id = int(cartridge_text) if cartridge_text.isdigit() else None
            # Автоподстановка картриджа для принтера.
            if cartridge_id is None and printer_text:
                maintenance = services_for(request, account).maintenance
                devices_map = {
                    str(d["device_id"]): d
                    for d in services_for(request, account).itsm.ticket_devices(login)
                }
                printer_no = str(devices_map.get(printer_text, {}).get("inventory_no") or "").strip()
                if printer_no:
                    models = maintenance.cartridge_models("printer", printer_no)
                    if len(models) == 1:
                        for cartridge in maintenance.cartridges():
                            if str(cartridge.get("model")) == str(models[0]):
                                cartridge_id = int(cartridge["cartridge_id"])
                                break
            upload = form.get("file")
            try:
                created = services_for(request, account).itsm.create_from_catalog(
                    int(item_text) if item_text.isdigit() else item_text,
                    login,
                    description=str(form.get("description") or ""),
                    title=str(form.get("title") or ""),
                    devices=devices,
                    cartridge_id=cartridge_id,
                )
            except CmdbError as exc:
                back = f"/portal/new?error={quote(str(exc))}"
                if item_text.isdigit():
                    back = f"/portal/new?item={item_text}&error={quote(str(exc))}"
                return RedirectResponse(back, status_code=303)
            number = str(created["interaction"]["ticket_number"])
            if upload is not None and getattr(upload, "filename", ""):
                # Повторно создаём форму с файлом для общего загрузчика.
                suffix = Path(str(upload.filename)).suffix
                handle, temp_name = tempfile.mkstemp(suffix=suffix)
                os.close(handle)
                try:
                    written = 0
                    with open(temp_name, "wb") as target:
                        while True:
                            chunk = upload.file.read(64 * 1024)
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > MAX_FILE_BYTES:
                                raise ValueError("Файл больше предела")
                            target.write(chunk)
                    services_for(request, account).attachments.add(
                        "tickets", number, temp_name, "", login,
                        file_name=str(upload.filename),
                    )
                except (CmdbError, ValueError, OSError):
                    pass
                finally:
                    try:
                        os.unlink(temp_name)
                    except OSError:
                        pass
            return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

        @application.get("/portal/tickets", response_class=HTMLResponse)
        def portal_tickets(request: Request):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            itsm = services_for(request, account).itsm
            tickets = itsm.portal_my_tickets(str(account["login"]))
            rows = [
                [f"<a href='/portal/tickets/{esc(t['ticket_number'])}'>"
                 f"{esc(t['ticket_number'])}</a>",
                 f"<a href='/portal/tickets/{esc(t['ticket_number'])}'>"
                 f"{esc(t.get('title'))}</a>",
                 esc(STATUS_LABELS.get(str(t.get("status")), t.get("status"))),
                 esc(t.get("sla_due_at") or "")]
                for t in tickets
            ]
            body = (
                "<p class='actions'><a class='btn btn-primary' href='/portal/new'>"
                "Подать заявку</a></p>"
                + render_table(Table(
                    ["Номер", "Тема", "Статус", "SLA до"], rows,
                    empty="Заявок пока нет.",
                ))
            )
            return _page(request, account, "Мои заявки", body, "/portal/tickets")

        @application.get("/portal/tickets/{number}", response_class=HTMLResponse)
        def portal_ticket_page(request: Request, number: str):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            ticket = services_for(request, account).itsm.portal_ticket(
                number, str(account["login"])
            )
            if ticket is None:
                return HTMLResponse("Заявка не найдена", status_code=404)
            acts = "".join(
                f"<p><b>{esc(item['created_at'])}</b> — "
                f"{'Вы' if item['author_login'] == account['login'] else esc(item['author_login'])}"
                f"<br>{esc(item.get('message') or '')}</p>"
                for item in ticket.get("activities") or []
            ) or "<p class='muted'>Сообщений нет.</p>"
            attachments = services_for(request, account).attachments.list("tickets", number)
            att_html = "".join(
                f"<p><a href='/attachment/{int(item['attachment_id'])}'>"
                f"{esc(item['file_name'])}</a></p>"
                for item in attachments
            ) or "<p class='muted'>Вложений нет.</p>"
            status = str(ticket.get("status"))
            decision = ""
            if status == "resolved":
                decision = (
                    f"<form method='post' action='/portal/tickets/{esc(number)}/confirm' style='display:inline'>"
                    "<button class='btn btn-primary'>Подтвердить решение</button></form> "
                    f"<form method='post' action='/portal/tickets/{esc(number)}/return' style='display:inline'>"
                    "<input name='message' placeholder='Что не так'>"
                    "<button class='btn btn-danger'>Вернуть в работу</button></form>"
                )
            body = (
                card(
                    f"{ticket['ticket_number']} — {ticket.get('title') or ''}",
                    f"<p>Статус: <b>{esc(STATUS_LABELS.get(status, status))}</b></p>"
                    f"<p>{esc(ticket.get('description') or '')}</p>"
                    + (f"<p>Решение: {esc(ticket.get('resolution_summary') or '')}</p>"
                       if ticket.get("resolution_summary") else "")
                    + (f"<p class='actions'>{decision}</p>" if decision else ""),
                )
                + card("Переписка", acts
                       + f"<form method='post' action='/portal/tickets/{esc(number)}/comment'>"
                       "<textarea name='message' rows='2' style='width:100%'></textarea>"
                       "<button class='btn btn-primary'>Отправить</button></form>")
                + card("Вложения", att_html
                       + f"<form method='post' action='/portal/tickets/{esc(number)}/attach' "
                       "enctype='multipart/form-data' class='actions'>"
                       "<input type='file' name='file'>"
                       "<button class='btn btn-secondary'>Приложить</button></form>")
            )
            return _page(request, account, f"Заявка {number}", body, "/portal/tickets")

        @application.post("/portal/tickets/{number}/comment")
        async def portal_comment(request: Request, number: str):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            form = await request.form()
            try:
                services_for(request, account).itsm.portal_add_comment(
                    number, str(account["login"]), str(form.get("message") or "")
                )
            except CmdbError as exc:
                return RedirectResponse(f"/portal/tickets/{number}?error=" + quote(str(exc)), status_code=303)
            return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

        @application.post("/portal/tickets/{number}/attach")
        async def portal_attach(request: Request, number: str):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            if services_for(request, account).itsm.portal_ticket(
                number, str(account["login"])
            ) is None:
                return HTMLResponse("Заявка не найдена", status_code=404)
            await _ticket_upload(request, account, number, number)
            return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

        @application.post("/portal/tickets/{number}/confirm")
        async def portal_confirm(request: Request, number: str):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            try:
                services_for(request, account).itsm.portal_confirm(
                    number, str(account["login"])
                )
            except CmdbError as exc:
                return RedirectResponse(f"/portal/tickets/{number}?error=" + quote(str(exc)), status_code=303)
            return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

        @application.post("/portal/tickets/{number}/return")
        async def portal_return(request: Request, number: str):
            account = _login_or_none(request)
            if account is None:
                return _login_redirect()
            form = await request.form()
            try:
                services_for(request, account).itsm.portal_return_to_work(
                    number, str(account["login"]), str(form.get("message") or "")
                )
            except CmdbError as exc:
                return RedirectResponse(f"/portal/tickets/{number}?error=" + quote(str(exc)), status_code=303)
            return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

        # --- REST API портала ----------------------------------------------
        @application.get("/api/portal/catalog")
        def api_portal_catalog(request: Request):
            account, error = _portal_ready(request)
            if error is not None:
                return error
            items = services_for(request, account).itsm.catalog_items()
            return JSONResponse({"items": items})

        @application.post("/api/portal/requests")
        async def api_portal_create(request: Request):
            account, error = _portal_ready(request)
            if error is not None:
                return error
            data = await _payload(request)
            devices = data.get("devices") or []
            if isinstance(devices, str):
                devices = [item.strip() for item in devices.split(",") if item.strip()]
            if not devices and data.get("device"):
                devices = [str(data["device"])]
            printer_text = str(data.get("printer_device") or data.get("printer") or "").strip()
            if printer_text and printer_text not in devices:
                devices.append(printer_text)
            cartridge_text = str(data.get("cartridge_id") or data.get("cartridge") or "").strip()
            cartridge_id = int(cartridge_text) if cartridge_text.isdigit() else None
            if cartridge_id is None and printer_text:
                maintenance = services_for(request, account).maintenance
                dev_map = {
                    str(d["device_id"]): d
                    for d in services_for(request, account).itsm.ticket_devices(
                        str(account["login"])
                    )
                }
                printer_no = str(dev_map.get(printer_text, {}).get("inventory_no") or "").strip()
                if printer_no:
                    models = maintenance.cartridge_models("printer", printer_no)
                    if len(models) == 1:
                        for cartridge in maintenance.cartridges():
                            if str(cartridge.get("model")) == str(models[0]):
                                cartridge_id = int(cartridge["cartridge_id"])
                                break
            try:
                created = services_for(request, account).itsm.create_from_catalog(
                    data.get("item_id") or data.get("item") or data.get("template") or "request",
                    str(account["login"]),
                    description=str(data.get("description") or ""),
                    title=str(data.get("title") or ""),
                    devices=devices,
                    cartridge_id=cartridge_id,
                )
            except CmdbError as exc:
                return _api_error(exc)
            return JSONResponse(created, status_code=201)

        @application.get("/api/portal/tickets")
        def api_portal_tickets(request: Request):
            account, error = _portal_ready(request)
            if error is not None:
                return error
            items = services_for(request, account).itsm.portal_my_tickets(
                str(account["login"])
            )
            return JSONResponse({"items": items, "count": len(items)})

        @application.get("/api/portal/tickets/{number}")
        def api_portal_ticket(request: Request, number: str):
            account, error = _portal_ready(request)
            if error is not None:
                return error
            ticket = services_for(request, account).itsm.portal_ticket(
                number, str(account["login"])
            )
            if ticket is None:
                return JSONResponse({"detail": "Заявка не найдена"}, status_code=404)
            return JSONResponse(ticket)

        @application.post("/api/portal/tickets/{number}/comments")
        async def api_portal_comment(request: Request, number: str):
            account, error = _portal_ready(request)
            if error is not None:
                return error
            data = await _payload(request)
            try:
                ident = services_for(request, account).itsm.portal_add_comment(
                    number, str(account["login"]), str(data.get("message") or "")
                )
            except CmdbError as exc:
                return _api_error(exc)
            return JSONResponse({"activity_id": ident}, status_code=201)

        @application.post("/api/portal/tickets/{number}/confirm")
        async def api_portal_confirm(request: Request, number: str):
            account, error = _portal_ready(request)
            if error is not None:
                return error
            try:
                ticket = services_for(request, account).itsm.portal_confirm(
                    number, str(account["login"])
                )
            except CmdbError as exc:
                return _api_error(exc)
            return JSONResponse(ticket)

        @application.post("/api/portal/tickets/{number}/return")
        async def api_portal_return(request: Request, number: str):
            account, error = _portal_ready(request)
            if error is not None:
                return error
            data = await _payload(request)
            try:
                ticket = services_for(request, account).itsm.portal_return_to_work(
                    number, str(account["login"]),
                    str(data.get("message") or ""),
                )
            except CmdbError as exc:
                return _api_error(exc)
            return JSONResponse(ticket)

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
        "<p class='hint'><a href='/forgot-password'>Забыли пароль?</a> "
        "Сброс по ключевому слову.</p>"
        "</div>"
    )


def _forgot_body(error: str = "", login: str = "") -> str:
    """Форма сброса забытого пароля по ключевому слову."""
    return (
        "<div class='login'><h1>Сброс пароля</h1>"
        + error_block(error)
        + "<form method='post' action='/forgot-password'>"
        f"<label>Логин</label><input name='login' value='{esc(login)}' autofocus>"
        "<label>Ключевое слово</label><input name='keyword' autocomplete='off'>"
        "<label>Новый пароль</label><input name='new_password' type='password' "
        "autocomplete='new-password'>"
        "<label>Повторите пароль</label><input name='repeat_password' "
        "type='password' autocomplete='new-password'>"
        "<div class='actions'><button class='btn btn-primary' "
        "style='width:100%'>Сбросить пароль</button></div></form>"
        "<p class='hint'>Ключевое слово задаётся в «Пользователи и роли» "
        "или на странице «Смена пароля» после входа.</p>"
        "<p class='hint'><a href='/login'>Вернуться ко входу</a></p>"
        "</div>"
    )


def _password_body(account: dict, error: str = "") -> str:
    """Форма смены своего пароля в рамказ политики."""
    forced = bool(account.get("must_change_password")
                  or account.get("password_expired"))
    left = account.get("password_days_left")
    hint = ""
    if forced:
        hint = ("Пароль нужно задать сейчас: при первом входе или после "
                "сброса другие страницы закрыты.")
    elif isinstance(left, int) and left <= 14:
        hint = f"Пароль действует ещё {left} дн. Смените его."
    old_field = "" if forced else (
        "<div><label>Старый пароль</label>"
        "<input name='old_password' type='password' "
        "autocomplete='current-password'></div>"
    )
    return (
        error_block(error)
        + "<div class='card'><div class='title'>Свой пароль</div>"
        + (f"<p class='muted'>{esc(hint)}</p>" if hint else "")
        + "<form method='post' action='/password'><div class='grid'>"
        + old_field
        + "<div><label>Новый пароль</label>"
          "<input name='new_password' type='password' "
          "autocomplete='new-password'></div>"
          "<div><label>Повторите пароль</label>"
          "<input name='repeat_password' type='password' "
          "autocomplete='new-password'></div>"
          "</div><p class='muted'>Не короче 12 символов, строчная и прописная "
          "буквы, цифра и спецсимвол. Не равен логину и не из списка частых."
          "</p><div class='actions'><button class='btn btn-primary'>"
          "Сменить пароль</button></div></form></div>"
        + "<div class='card'><div class='title'>Ключевое слово для сброса пароля</div>"
        + "<form method='post' action='/keyword'><div class='grid'>"
        + "<div><label>Ключевое слово</label>"
          "<input name='keyword' autocomplete='off'></div>"
          "</div><p class='muted'>Если пароль забыт, введите логин, это слово и "
          "новый пароль на странице «Забыли пароль?». Не короче 3 символов.</p>"
          "<div class='actions'><button class='btn btn-secondary'>"
          "Сохранить ключевое слово</button></div></form></div>"
    )


def _search(database, account: dict, text: str) -> list[dict]:
    """Поиск по технике, пользователям и рабочим местам (без учёта регистра)."""
    query = str(text or "").strip()
    like = f"%{query.casefold()}%" if query else None
    results: list[dict] = []
    condition, params = scope_sql(database, "computers",
                                  department_scope(account))
    device_sql = (
        "SELECT inventory_no, device_type, model, name, owner, cabinet,"
        " serial_no, former_owner, mac FROM devices WHERE valid_to IS NULL"
        " AND IFNULL(is_draft, 0) = 0" + condition
    )
    device_params: list = list(params)
    if like is not None:
        device_sql += (
            " AND (cf(inventory_no) LIKE ? OR cf(model) LIKE ?"
            " OR cf(name) LIKE ? OR cf(serial_no) LIKE ?"
            " OR cf(owner) LIKE ? OR cf(cabinet) LIKE ?"
            " OR cf(former_owner) LIKE ? OR cf(mac) LIKE ?)"
        )
        device_params.extend([like] * 8)
    device_rows = database.query(
        device_sql + " ORDER BY inventory_no LIMIT 200", tuple(device_params)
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
    user_sql = (
        "SELECT login, fio, position, department, cabinet FROM users"
        " WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 0" + user_condition
    )
    user_query_params: list = list(user_params)
    if like is not None:
        user_sql += (
            " AND (cf(login) LIKE ? OR cf(fio) LIKE ? OR cf(position) LIKE ?"
            " OR cf(department) LIKE ?)"
        )
        user_query_params.extend([like] * 4)
    for row in database.query(
        user_sql + " ORDER BY login LIMIT 200", tuple(user_query_params)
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
    workplace_sql = (
        "SELECT code, location, user_login FROM workplaces"
        " WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 0"
    )
    workplace_params: list = []
    if like is not None:
        workplace_sql += (
            " AND (cf(code) LIKE ? OR cf(location) LIKE ?"
            " OR cf(user_login) LIKE ?)"
        )
        workplace_params.extend([like] * 3)
    for row in database.query(
        workplace_sql + " ORDER BY code LIMIT 200", tuple(workplace_params)
    ):
        results.append({
            "entity": "workplaces",
            "key": str(row["code"]),
            "entity_label": "Рабочее место",
            "title": str(row["location"] or ""),
            "extra": str(row["user_login"] or ""),
        })
    return results


def _resolve_responsible(services, entity: str, values: dict,
                         login: str) -> str | None:
    """Приводит «Ответственного» РМ к логину сотрудника.

    Совпадение по логину или ФИО даёт существующий логин; новое имя
    сохраняется в справочнике пользователей. Пустое значение снимает
    ответственного. Возвращает текст ошибки или None.
    """
    if entity != "workplaces" or "user_login" not in values:
        return None
    raw = str(values.get("user_login") or "").strip()
    if not raw:
        values["user_login"] = None
        return None
    try:
        values["user_login"] = services.users.ensure_by_name(raw, login)
    except CmdbError as exc:
        return str(exc)
    return None


def _attach_workplace_details(database, rows: list[dict]) -> list[dict]:
    """Добавляет к строкам РМ ФИО ответственного и подписанную технику."""
    codes = [str(row.get("code") or "") for row in rows if row.get("code")]
    logins = sorted({
        str(row.get("user_login") or "")
        for row in rows if row.get("user_login")
    })
    fio_by_login: dict[str, str] = {}
    if logins:
        marks = ", ".join("?" for _ in logins)
        for item in database.query(
            f"SELECT login, fio FROM users WHERE login IN ({marks})",
            tuple(logins),
        ):
            fio_by_login[str(item["login"])] = str(item["fio"] or "")
    devices: dict[str, list[str]] = {}
    if codes:
        marks = ", ".join("?" for _ in codes)
        links = database.query(
            "SELECT workplace_code, equipment_type, equipment_no"
            " FROM workplace_equipment"
            f" WHERE valid_to IS NULL AND workplace_code IN ({marks})"
            " ORDER BY equipment_type, equipment_no",
            tuple(codes),
        )
        for link in links:
            kind = str(link["equipment_type"] or "")
            label = EQUIPMENT_LABELS.get(kind, kind)
            number = str(link["equipment_no"] or "")
            devices.setdefault(str(link["workplace_code"]), []).append(
                f"{label} {number}".strip()
            )
    for row in rows:
        login = str(row.get("user_login") or "")
        row["user_fio"] = fio_by_login.get(login, login)
        row["devices"] = ", ".join(
            devices.get(str(row.get("code") or ""), [])
        )
    return rows


def _entity_rows(database, account: dict, entity: str,
                 values: dict[str, str]) -> list[dict]:
    """Строки списка: фильтр по каждому заполненному полю."""
    sql = (
        f"SELECT * FROM {forms.view_name(entity)} WHERE valid_to IS NULL"
        " AND IFNULL(is_draft, 0) = 0"
    )
    params: list = []
    condition, scope_params = scope_sql(database, entity,
                                        department_scope(account))
    sql += condition
    params.extend(scope_params)
    kinds = {item.name: item.kind for item in FIELDS.get(entity, ())}
    for name, text in values.items():
        if name not in kinds:
            continue
        operator, operand = forms.split_filter_operator(text)
        number = None
        if kinds[name] in ("int", "float") or operator:
            try:
                number = float(operand.replace(",", "."))
            except ValueError:
                number = None
        if number is not None:
            sql += f" AND CAST({name} AS REAL) {operator or '='} ?"
            params.append(number)
        elif entity == "workplaces" and name == "user_login":
            # Ответственного ищем и по логину, и по ФИО.
            pattern = f"%{str(operand).casefold()}%"
            sql += (
                " AND (cf(IFNULL(CAST(user_login AS TEXT), '')) LIKE ?"
                " OR user_login IN (SELECT login FROM users"
                " WHERE valid_to IS NULL"
                " AND cf(IFNULL(fio, '')) LIKE ?))"
            )
            params.extend([pattern, pattern])
        else:
            sql += f" AND cf(IFNULL(CAST({name} AS TEXT), '')) LIKE ?"
            params.append(f"%{str(text).casefold()}%")
    sql += f" ORDER BY {forms.key_field(entity)} LIMIT {PAGE_SIZE}"
    rows = [dict(row) for row in database.query(sql, tuple(params))]
    if entity == "workplaces":
        _attach_workplace_details(database, rows)
    return rows


def _users_transfer_page(request: Request, key: str = "", error: str = "",
                         summary: dict | None = None) -> HTMLResponse:
    """Страница «Передать дела»: техника, РМ и статус сотрудника."""
    account = _login_or_none(request)
    if account is None:
        return _login_redirect()
    if not can_edit(account):
        return _denied(account)
    database = request.app.state.database
    services = services_for(request, account)
    if key and _record(database, account, "users", key) is None:
        return HTMLResponse("Сотрудник не найден", status_code=404)
    choices = services.users.choices()
    body = error_block(error)
    if summary is not None:
        body += (
            "<p>" + chip("Передача выполнена", "ok") + "</p>"
            f"<p>Техники обработано: {summary['devices']}. "
            f"Рабочих мест: {summary['workplaces']}. "
            f"Статус: {esc(STATUS_LABELS.get(summary['status'], summary['status']) or 'не менялся')}.</p>"
        )
        if summary.get("errors"):
            errors = "".join(
                f"<li>{esc(item)}</li>" for item in summary["errors"][:10]
            )
            body += f"<div class='card'><div class='title'>Не выполнено</div><ul>{errors}</ul></div>"
    if key:
        card = services.transfer.card(key) or {}
        devices = card.get("devices") or []
        workplaces = card.get("workplaces") or []
        body += f"<p class='actions'><a class='btn btn-ghost' href='/entity/users/{esc(key)}'>Карточка сотрудника</a></p>"
        body += render_table(Table(
            ["Техника", "Номер"],
            [[esc(item.get("equipment_type") or ""),
              esc(item.get("equipment_no") or "")] for item in devices],
            empty="За сотрудником не числится техника.",
        ))
        body += render_table(Table(
            ["Рабочее место", "Код"],
            [[esc(item.get("location") or ""), esc(item.get("code") or "")]
             for item in workplaces],
            empty="За сотрудником не закреплены рабочие места.",
        ))
    user_field = (
        f"<p><b>Сотрудник:</b> {esc(key)}</p>" if key else
        "<div><label>Сотрудник</label><select name='user' required>" +
        "".join(f"<option value='{esc(value)}'>{esc(label)}</option>"
                for value, label in choices) + "</select></div>"
    )
    target_options = "".join(
        f"<option value='{esc(value)}'>{esc(label)}</option>"
        for value, label in choices if value != key
    )
    status_options = "".join(
        f"<option value='{code}'>{esc(label)}</option>"
        for code, label in (("fired", "Уволен"), ("active", "Активен"),
                            ("works", "Работает"))
    )
    action = (f"/entity/users/{quote(key, safe='')}/transfer" if key
              else "/entity/users/transfer")
    body += (
        f"<form method='post' action='{action}' class='card'>"
        f"<div class='grid'>{user_field}"
        "<div><label>Что сделать</label><select name='mode'>"
        "<option value='storage'>Вернуть технику на склад и освободить РМ</option>"
        "<option value='transfer'>Передать технику и РМ другому сотруднику</option>"
        "<option value='status'>Только сменить статус, связи не трогать</option>"
        "</select></div>"
        f"<div><label>Новый сотрудник</label><select name='target'>{target_options}</select></div>"
        f"<div><label>Статус</label><select name='status'>{status_options}</select></div>"
        "</div><div class='actions'><button class='btn btn-primary'>"
        "Выполнить</button> <a class='btn btn-ghost' href='/entity/users'>К списку</a>"
        "</div></form>"
    )
    return _page(request, account, "Передать дела", body, "/entity/users")


async def _users_transfer_run(request: Request, key: str = "") -> HTMLResponse:
    """Выполняет увольнение или перевод сотрудника."""
    account = _login_or_none(request)
    if account is None:
        return _login_redirect()
    if not can_edit(account):
        return _denied(account)
    form = await request.form()
    login = str(key or form.get("user") or "").strip()
    if not login:
        return _users_transfer_page(request, "", error="Выберите сотрудника.")
    mode = str(form.get("mode") or "storage")
    target = str(form.get("target") or "") if mode == "transfer" else ""
    status = str(form.get("status") or "fired") if mode != "transfer" else "fired"
    try:
        summary = services_for(request, account).transfer.run(
            login, mode=mode, target_login=target, status=status,
            author=str(account["login"]),
        )
    except CmdbError as exc:
        return _users_transfer_page(request, login, error=str(exc))
    return _users_transfer_page(request, login, summary=summary)


def _list_body(database, entity: str, rows: list[dict], values: dict,
               account: dict, saved: list[dict] | None = None) -> str:
    """Фильтры, кнопки действий и таблица списка."""
    fields = {item.name for item in FIELDS.get(entity, ())}
    names = [name for name in LIST_PRIORITY if name in fields]
    if not names:
        names = sorted(fields)
    extra_columns = ["Ответственный", "Техника"] if entity == "workplaces" else []
    columns = (
        ["Ключ"] + [_label(entity, name) for name in names]
        + extra_columns + ["Действия"]
    )
    key_name = forms.key_field(entity)
    table_rows = []
    for row in rows:
        key = str(row.get(key_name) or "")
        key_cell = f"<a href='/entity/{entity}/{esc(key)}'>{esc(key)}</a>"
        if row.get("is_draft"):
            key_cell += " " + chip("черновик", "warn")
        cells = [key_cell]
        for name in names:
            cells.append(esc(_value_text(name, row.get(name))))
        if entity == "workplaces":
            cells.append(esc(str(row.get("user_fio") or row.get("user_login") or "")))
            cells.append(esc(str(row.get("devices") or "")))
        row_actions = (
            f"<a class='btn btn-ghost' href='/entity/{entity}/{esc(key)}'>"
            "Карточка</a>"
        )
        if can_edit(account):
            row_actions += (
                f"<a class='btn btn-ghost' href='/entity/{entity}/{esc(key)}'>"
                "Изменить</a>"
            )
        row_actions += (
            f"<a class='btn btn-ghost' "
            f"href='/entity/{entity}/{esc(key)}/history'>История</a>"
        )
        if entity == "users" and can_edit(account):
            row_actions += (
                f"<a class='btn btn-ghost' "
                f"href='/entity/users/{esc(key)}/transfer'>Передать дела</a>"
            )
        if str(account.get("role")) == "admin":
            row_actions += (
                f"<form method='post' style='display:inline' "
                f"action='/entity/{entity}/{esc(key)}/delete' "
                f"data-confirm='Удалить запись {esc(key)}?'>"
                "<button class='btn btn-ghost'>Удалить</button></form>"
            )
        cells.append(f"<div class='row-actions'>{row_actions}</div>")
        table_rows.append(cells)
    actions = []
    if can_edit(account):
        actions.append(
            f"<a class='btn btn-primary' href='/entity/{entity}/new/form'>"
            "Добавить</a>"
        )
        actions.append(
            f"<a class='btn' href='/entity/{entity}/import'>Импорт</a>"
        )
    actions.append(
        f"<a class='btn' href='/entity/{entity}/at-date'>Состояние на дату</a>"
    )
    if can_edit(account):
        actions.append(
            f"<a class='btn' href='/entity/{entity}/bulk'>Массовые</a>"
        )
    actions.append(
        f"<a class='btn' href='/entity/{entity}/labels'>Печать наклеек</a>"
    )
    if entity == "users" and can_edit(account):
        actions.append(
            "<a class='btn' href='/entity/users/transfer'>Передать дела</a>"
        )
    actions.append(
        f"<a class='btn' href='/entity/{entity}/export.csv'>Экспорт CSV</a>"
    )
    actions.append(
        f"<a class='btn' href='/entity/{entity}/export.xlsx'>Экспорт Excel</a>"
    )
    condition, params = scope_sql(database, entity,
                                  department_scope(account))
    return (
        forms.filter_html(f"/entity/{entity}",
                          forms.filter_fields(database, entity,
                                              department_scope(account),
                                              condition, tuple(params)),
                          values, key=entity, saved=saved)
        + f"<p class='actions'>{''.join(actions)}</p>"
        + render_table(Table(columns, table_rows,
                             foot=f"Строк: {len(rows)}. Фильтры ищут по "
                                  "части значения.",
                             empty="Записей пока нет. Нажмите «Добавить», "
                                   "чтобы создать первую запись."))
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


def _apply_links(service, entity: str, key: str, values: dict,
                 author: str) -> list[str]:
    """Применяет рабочее место и пользователя после сохранения записи."""
    equipment_type = TYPE_BY_ENTITY.get(entity)
    if not equipment_type:
        return []
    errors: list[str] = []
    workplace = str(values.get("workplace_code") or "").strip()
    try:
        current = service.links.owner_of(equipment_type, key)
    except Exception:  # noqa: BLE001 - связь не ломает сохранение
        current = None
    current_code = str(current["workplace_code"]) if current else ""
    if workplace.upper() != current_code.upper():
        try:
            if current:
                service.links.detach_by_row(int(current["row_id"]), author)
            if workplace:
                service.links.attach(
                    workplace, equipment_type, key, user=author
                )
        except CmdbError as exc:
            errors.append(str(exc))
    login = str(values.get("assigned_login") or "").strip().lower()
    try:
        links = service.user_links.users_of_device(equipment_type, key)
    except Exception:  # noqa: BLE001
        links = []
    logins = [str(link["user_login"]) for link in links]
    if login and login not in logins:
        try:
            service.user_links.attach(
                login, equipment_type, key, "owner", "", author
            )
            for link in links:
                service.user_links.detach_by_row(int(link["row_id"]), author)
        except CmdbError as exc:
            errors.append(str(exc))
    elif not login and links:
        try:
            for link in links:
                service.user_links.detach_by_row(int(link["row_id"]), author)
        except CmdbError as exc:
            errors.append(str(exc))
    return errors


def _link_values(database, entity: str, key: str) -> tuple[str, str]:
    """Текущие связи записи: код рабочего места и логин пользователя."""
    equipment_type = TYPE_BY_ENTITY.get(entity)
    if not equipment_type or not key:
        return "", ""
    workplace = ""
    login = ""
    try:
        row = database.query_one(
            "SELECT workplace_code FROM workplace_equipment"
            " WHERE equipment_type = ? AND equipment_no = ? AND valid_to IS NULL",
            (equipment_type, key),
        )
        if row is not None:
            workplace = str(row["workplace_code"] or "")
        rows = database.query(
            "SELECT user_login FROM user_equipment"
            " WHERE equipment_type = ? AND equipment_no = ? AND valid_to IS NULL"
            " ORDER BY CASE WHEN relation = 'owner' THEN 0 ELSE 1 END,"
            " user_login",
            (equipment_type, key),
        )
        if rows:
            login = str(rows[0]["user_login"] or "")
    except Exception:  # noqa: BLE001 - связи не ломают форму
        pass
    return workplace, login


def _edit_fields(database, entity: str, record: dict) -> list[forms.Choice]:
    """Поля формы правки: ключ не меняется, связи показаны текущие."""
    key_name = forms.key_field(entity)
    choices = [
        choice for choice in forms.form_fields(database, entity, record)
        if choice.name != key_name
    ]
    workplace, login = _link_values(
        database, entity, str(record.get(key_name) or "")
    )
    choices += forms.link_choices(database, entity, workplace, login)
    return choices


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
               record: dict, error: str = "") -> str:
    """Карточка: форма, история и вложения."""
    database = request.app.state.database
    key = str(record[forms.key_field(entity)])
    parts = []
    if error:
        parts.append(error_block(error))
    if record.get("is_draft"):
        parts.append(
            "<p class='muted'>Черновик: запись заполнена не полностью. "
            "Дозаполните реквизиты и нажмите «Сохранить».</p>"
        )
    if can_edit(account):
        parts.append(forms.form_html(
            f"/entity/{entity}/{key}",
            _edit_fields(database, entity, record),
            hidden={"version": record.get("valid_from") or ""},
            drafts=True,
        ))
        if account.get("role") == "admin":
            parts.append(
                f"<form method='post' action='/entity/{entity}/{key}/delete'"
                " data-confirm='Удалить запись? Она останется в истории.'>"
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
            chip(antivirus.STATUS_LABELS.get(str(item.get("av_status")),
                                             "не проверен"),
                 "ok" if item.get("av_status") == antivirus.STATUS_CLEAN
                 else "danger" if item.get("av_status") == antivirus.STATUS_INFECTED
                 else "warn"),
        ]
        for item in attachments
    ]
    upload = ""
    if can_edit(account):
        upload = (
            f"<form method='post' action='/entity/{entity}/{key}/attach'"
            " enctype='multipart/form-data' class='actions'>"
            "<input type='file' name='file' class='w-320'>"
            "<input name='caption' placeholder='подпись' class='w-220'>"
            "<button class='btn btn-primary'>Приложить</button></form>"
        )
    parts.append(
        "<h2>Вложения</h2>"
        + render_table(Table(["Файл", "Подпись", "Размер", "Кто",
                              "Когда", "Проверка"], attach_rows,
                             empty="Вложений нет."))
        + upload
    )
    parts.append(
        "<p class='actions'>"
        f"<a class='btn btn-ghost' href='/entity/{entity}/{key}/document'>"
        "Печать документа</a>"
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
                " data-confirm='Закрыть проверку? Отметки сохранятся.'>"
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
                "placeholder='Номер или QR-код' class='w-340'>"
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
    try:
        import uvicorn
    except ModuleNotFoundError:
        from web.install import ensure_web_dependencies

        _installed, _detail = ensure_web_dependencies()
        if not _installed:
            raise SystemExit(_detail) from None
        import uvicorn

    _host, _port = "127.0.0.1", 8000
    _args = sys.argv[1:]
    if "--host" in _args:
        _host = _args[_args.index("--host") + 1]
    if "--port" in _args:
        _port = int(_args[_args.index("--port") + 1])
    # TLS: сертификат и ключ вне папки приложения, пути — в config.json.
    _config = load_config()
    try:
        ensure_valid_config(_config)
    except ConfigError as _exc:
        raise SystemExit(str(_exc)) from None
    _settings = load_settings(_config)
    _tls: dict = {}
    if _settings.ssl_certfile:
        _tls = {"ssl_certfile": _settings.ssl_certfile,
                "ssl_keyfile": _settings.ssl_keyfile}
    _scheme = "https" if _tls else "http"
    print(f"Веб-версия CMDB: {_scheme}://{_host}:{_port}/")
    uvicorn.run("web.main:app", host=_host, port=_port, **_tls)


__all__ = [
    "app",
    "create_app",
    "make_session",
    "read_session",
    "department_scope",
    "ENTITY_BY_TYPE",
]
