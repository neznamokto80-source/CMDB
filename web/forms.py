"""
Формы и фильтры веб-версии из описания полей программы.

Поля берутся из `utils/fields.py` — тот же список, что рисует форму в
программе. Поэтому набор реквизитов, подписи и порядок совпадают.

Фильтр по любому полю: выпадающий список со значениями из базы, в который
можно набрать часть текста. Значения:
  * статусы — из справочника статусов;
  * ФИО и ответственные — из таблицы пользователей;
  * кабинеты — из справочника помещений и уже введённых значений;
  * остальные поля — из уже введённых значений таблицы.
"""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from datetime import date
from urllib.parse import urlencode

from utils.fields import (
    ENTITY_KEYS,
    ENTITY_LABELS,
    ENTITY_TABLES,
    FIELDS,
    LINK_FIELDS,
    Field,
    entity_status_scope,
    status_options,
)
from utils.soft_hints import UNIQUE_FIELDS
from web.ui import esc

#: Предел числа подсказок в одном списке.
MAX_OPTIONS = 300

#: Поля, которые в фильтр не попадают: свободный текст и служебные даты.
SKIP_FILTERS = ("comment", "profile_url", "web_url", "decommissioned_on")


@dataclass
class Choice:
    """Поле фильтра или формы: подпись и готовые значения списка."""

    name: str
    label: str
    options: list[tuple[str, str]] = dc_field(default_factory=list)
    kind: str = "text"
    required: bool = False
    hint: str = ""
    value: str = ""
    sources: str = ""


def entity_label(entity: str) -> str:
    """Название сущности для заголовка страницы."""
    return ENTITY_LABELS.get(entity, entity)


def key_field(entity: str) -> str:
    """Поле бизнес-ключа сущности."""
    return ENTITY_KEYS.get(entity, "code")


def view_name(entity: str) -> str:
    """Представление таблицы: у каждой сущности своё."""
    return ENTITY_TABLES.get(entity, entity)


def _distinct(database, view: str, column: str, condition: str = "",
              params: tuple = ()) -> list[str]:
    """Уже введённые значения колонки: подсказки фильтра и формы.

    condition ограничивает подсказки областью видимости учётной записи.
    """
    try:
        rows = database.query(
            f"SELECT DISTINCT {column} AS value FROM {view}"
            " WHERE valid_to IS NULL AND IFNULL(TRIM(CAST(" + column +
            " AS TEXT)), '') <> ''" + condition +
            f" ORDER BY value LIMIT {MAX_OPTIONS}",
            tuple(params),
        )
    except Exception:  # noqa: BLE001 - нет колонки или таблицы: без подсказок
        return []
    return [str(row["value"]) for row in rows]


def _user_names(database, scope: str | None = None) -> list[str]:
    sql = (
        "SELECT fio FROM users WHERE valid_to IS NULL"
        " AND IFNULL(TRIM(fio), '') <> ''"
    )
    params: tuple = ()
    if scope is not None:
        sql += " AND IFNULL(department, '') = ?"
        params = (scope,)
    sql += " ORDER BY fio"
    return [str(row["fio"]) for row in database.query(sql, params)]


def _user_logins(database, scope: str | None = None) -> list[str]:
    sql = "SELECT login FROM users WHERE valid_to IS NULL"
    params: tuple = ()
    if scope is not None:
        sql += " AND IFNULL(department, '') = ?"
        params = (scope,)
    sql += " ORDER BY login"
    return [str(row["login"]) for row in database.query(sql, params)]


def _unique_pairs(values: list[str]) -> list[tuple[str, str]]:
    """Пары «значение, подпись» без повторов (регистр не важен)."""
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        result.append((text, text))
    return result


def _responsible_names(database) -> list[str]:
    """Имена ответственных: ФИО сотрудников и уже введённые значения."""
    result: list[str] = []
    seen: set[str] = set()
    try:
        rows = database.query(
            "SELECT login, fio FROM users WHERE valid_to IS NULL"
            " AND IFNULL(is_draft, 0) = 0 ORDER BY login"
        )
    except Exception:  # noqa: BLE001 - старая база без пользователей
        rows = []
    by_login: dict[str, str] = {}
    for row in rows:
        login = str(row["login"] or "").strip()
        if not login:
            continue
        fio = str(row["fio"] or "").strip()
        name = fio or login
        by_login[login.casefold()] = name
        if name.casefold() not in seen:
            seen.add(name.casefold())
            result.append(name)
    try:
        known = _distinct(database, "workplaces", "user_login")
    except Exception:  # noqa: BLE001
        known = []
    for value in known:
        name = by_login.get(str(value or "").strip().casefold(), str(value or "").strip())
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            result.append(name)
    return result


def _responsible_display(database, value) -> str:
    """ФИО ответственного вместо логина; новое имя остаётся как введено."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        rows = database.query(
            "SELECT login, fio FROM users WHERE valid_to IS NULL"
            " AND IFNULL(is_draft, 0) = 0 ORDER BY login"
        )
    except Exception:  # noqa: BLE001
        return text
    for row in rows:
        login = str(row["login"] or "").strip()
        fio = str(row["fio"] or "").strip()
        if login.casefold() == text.casefold():
            return fio or login
        if fio and fio.casefold() == text.casefold():
            return fio
    return text


def _rooms(database) -> list[str]:
    values = set(_distinct(database, "workplaces", "location"))
    values.update(_distinct(database, "devices", "cabinet"))
    return sorted(value for value in values if value)


def options_for(database, entity: str, item: Field,
                scope: str | None = None, condition: str = "",
                params: tuple = ()) -> list[tuple[str, str]]:
    """Значения списка для поля: пара «значение, подпись».

    scope — подразделение учётной записи: чужие ФИО в подсказки не попадают.
    condition — условие видимости для подсказок из уже введённых значений.
    """
    if item.kind == "combo":
        return status_options(entity_status_scope(entity))
    if item.kind == "date":
        return []
    if item.source == "users" or item.name in ("owner", "reserved_for"):
        known = _distinct(database, view_name(entity), item.name, condition,
                          params)
        return _unique_pairs(_user_names(database, scope) + known)
    if item.name == "user_login" or item.reference == "users":
        return [(login, login) for login in _user_logins(database, scope)]
    if item.reference == "workplaces":
        return _workplace_choices(database)
    if item.source == "rooms":
        return [(room, room) for room in _rooms(database)]
    if item.source == "cartridges":
        try:
            rows = database.query(
                "SELECT model FROM cartridges WHERE deleted = 0"
                " AND TRIM(model) <> '' ORDER BY model"
            )
            values = [str(row["model"]) for row in rows]
        except Exception:  # noqa: BLE001 - старая база без таблицы
            values = []
        values += [v for v in _distinct(database, view_name(entity),
                                         item.name)
                   if v not in values]
        return [(value, value) for value in values]
    if item.name == "department":
        return [(value, value) for value in _distinct(database, "users",
                                                     "department")]
    values = _distinct(database, view_name(entity), item.name, condition,
                       params)
    return [(value, value) for value in values]


def _workplace_choices(database) -> list[tuple[str, str]]:
    """Рабочие места с ответственным: «код | ФИО ответственного»."""
    try:
        rows = database.query(
            "SELECT w.code, COALESCE(u.fio, '') AS fio"
            " FROM workplaces w"
            " LEFT JOIN users u ON u.login = w.user_login AND u.valid_to IS NULL"
            " WHERE w.valid_to IS NULL ORDER BY w.code"
        )
    except Exception:  # noqa: BLE001 - старая база без колонки
        return [(code, code) for code in
                _distinct(database, "workplaces", "code")]
    result: list[tuple[str, str]] = []
    for row in rows:
        code = str(row["code"] or "")
        if not code:
            continue
        who = str(row["fio"] or "").strip()
        result.append((code, f"{code} | {who or '—'}"))
    return result


def link_choices(database, entity: str, workplace: str = "",
                 user_login: str = "") -> list[Choice]:
    """Поля связей техники: рабочее место и пользователь."""
    fields = LINK_FIELDS.get(entity, ())
    if not fields:
        return []
    result: list[Choice] = []
    for item in fields:
        if item.reference == "workplaces":
            options = _workplace_choices(database)
            value = workplace
        else:
            try:
                rows = database.query(
                    "SELECT login, fio FROM users WHERE valid_to IS NULL"
                    " ORDER BY login"
                )
            except Exception:  # noqa: BLE001
                rows = []
            options = []
            for row in rows:
                login = str(row["login"] or "")
                fio = str(row["fio"] or "").strip()
                options.append((login, f"{login} — {fio}" if fio else login))
            value = user_login
        result.append(
            Choice(
                name=item.name,
                label=item.label,
                options=options,
                kind="text",
                hint=item.hint,
                value=value,
            )
        )
    return result


def filter_fields(database, entity: str, scope: str | None = None,
                  condition: str = "", params: tuple = ()) -> list[Choice]:
    """Поля фильтра: список со значениями у каждого, кроме свободного текста."""
    result = []
    for item in FIELDS.get(entity, ()):
        if item.name in SKIP_FILTERS or item.kind in ("date", "month"):
            continue
        result.append(
            Choice(
                name=item.name,
                label=item.label,
                options=options_for(database, entity, item, scope, condition,
                                    params),
                kind=item.kind,
            )
        )
    return result


def form_fields(database, entity: str, values: dict | None = None) -> list[Choice]:
    """Поля формы записи: те же, что в программе.

    Новая запись (values=None): даты сразу с сегодняшним числом,
    месяц и год — с текущими месяцем и годом.
    """
    is_new = values is None
    values = values or {}
    today = date.today()
    result = []
    for item in FIELDS.get(entity, ()):
        text = "" if values.get(item.name) is None else str(values.get(item.name))
        if not text and is_new:
            if item.kind == "date":
                text = today.isoformat()
            elif item.kind == "month":
                text = today.strftime("%Y-%m")
        elif item.kind == "month" and len(text) >= 7:
            text = text[:7]
        if entity == "workplaces" and item.name == "user_login":
            # «Ответственный»: свободный ввод имени с подсказками; в форме
            # показываем ФИО, а не логин.
            text = _responsible_display(database, text)
            options = [(name, name) for name in _responsible_names(database)]
        else:
            options = options_for(database, entity, item)
        result.append(
            Choice(
                name=item.name,
                label=item.label,
                options=options,
                kind=item.kind,
                required=item.required,
                hint=item.hint,
                value=text,
            )
        )
    return result


def _input_id(name: str) -> str:
    return "f_" + name.replace(" ", "_")


def _datalist(choice: Choice) -> str:
    """Список с подсказками: видно подпись, подставляется значение."""
    options = "".join(
        f"<option value='{esc(value)}'>{esc(label)}</option>"
        if label and label != value else f"<option value='{esc(value)}'></option>"
        for value, label in choice.options
    )
    return (
        f"<datalist id='list_{esc(choice.name)}'>{options}</datalist>"
    )


def _combo(choice: Choice, text: str) -> str:
    """Поле со списком значений и вводом, как фильтр в Excel.

    Список раскрывается стрелкой; набранный текст сужает его по части
    значения. Выбор пункта подставляет значение в поле.
    """
    pairs = list(choice.options)
    shown = text
    for value, label in pairs:
        if value == text:
            shown = label
            break
    items = "".join(
        f"<div class='combo-item' role='option' data-value='{esc(value)}'"
        f" data-label='{esc(label)}'>{esc(label)}</div>"
        for value, label in pairs
    )
    if not items:
        items = "<div class='combo-empty'>Нет значений</div>"
    return (
        "<div class='combo'>"
        f"<input id='{_input_id(choice.name)}' name='f_{esc(choice.name)}'"
        f" value='{esc(shown)}' autocomplete='off' spellcheck='false'>"
        "<button type='button' class='combo-arrow' aria-label='Список значений'"
        " title='Список значений'>▾</button>"
        f"<div class='combo-list' role='listbox' hidden>{items}</div>"
        "</div>"
    )


def split_filter_operator(text: str) -> tuple[str, str]:
    """Отделяет оператор сравнения от значения: «>5000» → (>, 5000)."""
    value = str(text or "").strip()
    for operator in (">=", "<=", ">", "<", "="):
        if value.startswith(operator):
            return operator, value[len(operator):].strip()
    return "", value


def filter_html(action: str, choices: list[Choice], values: dict,
                hidden: dict | None = None, key: str = "",
                saved: list[dict] | None = None) -> str:
    """Карточка фильтров: поля со списками и кнопки.

    Панель сворачивается кликом по заголовку, как в программе. Состояние
    хранится в браузере, поэтому свёрнутая панель остаётся свёрнутой.
    """
    inputs = []
    for choice in choices:
        text = str(values.get(choice.name) or "")
        operator_html = ""
        if choice.kind in ("int", "float"):
            operator, text = split_filter_operator(text)
            operator = operator or "="
            options = "".join(
                f"<option value='{esc(code)}'"
                f"{' selected' if code == operator else ''}>{esc(label)}</option>"
                for code, label in (
                    ("=", "="), (">", "больше"), ("<", "меньше"),
                    (">=", "≥"), ("<=", "≤"),
                )
            )
            operator_html = (
                f"<select name='op_{esc(choice.name)}'"
                " title='Условие сравнения числа'>" + options + "</select>"
            )
            # Число — просто поле ввода без выпадающего списка, как в программе.
            field_html = (
                f"<input id='{_input_id(choice.name)}' "
                f"name='f_{esc(choice.name)}' value='{esc(text)}'"
                " inputmode='numeric' placeholder='число' autocomplete='off'>"
            )
        else:
            field_html = _combo(choice, text)
        inputs.append(
            "<div>"
            f"<label for='{_input_id(choice.name)}'>{esc(choice.label)}</label>"
            f"<div class='filter-line'>{operator_html}{field_html}</div>"
            "</div>"
        )
    extra = "".join(
        f"<input type='hidden' name='{esc(name)}' value='{esc(value)}'>"
        for name, value in (hidden or {}).items()
    )
    saved_items = []
    for item in (saved or []):
        name = str(item.get("name") or "")
        item_values = dict(item.get("values") or {})
        query = urlencode({f"f_{field}": value
                           for field, value in item_values.items()})
        saved_items.append(
            f"<a href='{esc(action)}?{esc(query)}'>{esc(name)}</a>"
        )
    if not saved_items:
        saved_items.append("<span class='muted'>Сохранённых условий нет</span>")
    saved_html = (
        "<details class='ov-menu'><summary class='btn'>Мои условия</summary>"
        f"<div class='ov-menu-body'>{''.join(saved_items)}</div></details>"
    )
    return (
        f"<details class='panel' data-key='{esc(key)}'>"
        "<summary><span class='title'>Фильтры</span>"
        "<span class='toggle-hint'>Развернуть</span></summary>"
        "<form method='get' action='" + esc(action) + "'>"
        + extra
        + "<input type='hidden' name='save_name' id='save-filter-name'>"
        + "<div class='filters'>" + "".join(inputs) + "</div>"
        "<div class='actions'><button class='btn btn-primary'>Показать</button>"
        f"<a class='btn btn-ghost' href='{esc(action)}?reset=1'>Сбросить</a>"
        "<button type='button' class='btn' data-save-filter='1'>"
        "Сохранить условия</button>"
        + saved_html
        + "</div></form></details>"
    )


def form_html(action: str, choices: list[Choice], hidden: dict | None = None,
              submit: str = "Сохранить", drafts: bool = False) -> str:
    """Форма записи: поля по порядку, списки с подсказками."""
    parts = []
    for choice in choices:
        field_id = _input_id(choice.name)
        label = choice.label + (" *" if choice.required else "")
        if choice.kind == "combo":
            selected = choice.value
            options = "".join(
                f"<option value='{esc(value)}'"
                f"{' selected' if value == selected else ''}>"
                f"{esc(label_text)}</option>"
                for value, label_text in choice.options
            )
            if selected and selected not in [value for value, _ in choice.options]:
                options += (f"<option value='{esc(selected)}' selected>"
                            f"{esc(selected)}</option>")
            widget = f"<select id='{field_id}' name='{esc(choice.name)}'>{options}"
            widget += "</select>"
        elif choice.kind == "date":
            widget = (f"<input type='date' id='{field_id}' name='{esc(choice.name)}'"
                      f" value='{esc(choice.value)}'>")
        elif choice.kind == "month":
            widget = (f"<input type='month' id='{field_id}'"
                      f" name='{esc(choice.name)}' value='{esc(choice.value)}'>")
        elif choice.kind in ("int", "float"):
            widget = (f"<input id='{field_id}' name='{esc(choice.name)}'"
                      f" value='{esc(choice.value)}' inputmode='numeric'>")
        else:
            unique_attr = " data-unique='1'" if choice.name in UNIQUE_FIELDS else ""
            widget = (f"<input id='{field_id}' name='{esc(choice.name)}'"
                      f" value='{esc(choice.value)}'"
                      f" list='list_{esc(choice.name)}' autocomplete='off'"
                      f" data-soft-hint='sh_{field_id}'"
                      f" data-field='{esc(choice.name)}'"
                      f" data-kind='{esc(choice.kind)}'{unique_attr}>"
                      f"{_datalist(choice)}"
                      f"<div class='soft-hint' id='sh_{field_id}' hidden></div>")
        parts.append(
            "<div>"
            f"<label for='{field_id}'>{esc(label)}</label>{widget}"
            + (f"<div class='muted hint-line'>"
               f"{esc(choice.hint)}</div>" if choice.hint else "")
            + "</div>"
        )
    extra = "".join(
        f"<input type='hidden' name='{esc(name)}' value='{esc(value)}'>"
        for name, value in (hidden or {}).items()
    )
    draft_button = (
        "<button class='btn btn-secondary' name='draft' value='1'>"
        "Сохранить черновик</button>" if drafts else ""
    )
    return (
        f"<form method='post' action='{esc(action)}'>{extra}"
        "<div class='card'>"
        f"<div class='title'>Реквизиты</div><div class='grid'>{''.join(parts)}</div>"
        "</div>"
        f"<div class='actions'><button class='btn btn-primary'>{esc(submit)}"
        f"</button>{draft_button}"
        "<button type='button' class='btn btn-ghost' data-back>"
        "Отмена</button></div></form>"
    )


def parse_form(form, fields: list[Choice]) -> dict:
    """Значения формы: пустые строки — None, числа — числа."""
    result: dict = {}
    for choice in fields:
        raw = str(form.get(choice.name) or "").strip()
        if raw == "":
            result[choice.name] = None
        elif choice.kind == "int":
            try:
                result[choice.name] = int(raw)
            except ValueError:
                result[choice.name] = raw
        elif choice.kind == "float":
            try:
                result[choice.name] = float(raw.replace(",", "."))
            except ValueError:
                result[choice.name] = raw
        else:
            result[choice.name] = raw
    return result


def filter_values(query) -> dict[str, str]:
    """Значения фильтров из строки запроса: f_поле=значение (и оператор)."""
    result = {}
    for name in query.keys():
        if not name.startswith("f_"):
            continue
        field = name[2:]
        value = str(query.get(name) or "").strip()
        if not value:
            continue
        operator = str(query.get(f"op_{field}") or "").strip()
        if operator and operator != "=" and not value.startswith(operator):
            value = f"{operator}{value}"
        elif operator == "=":
            _op, value = split_filter_operator(value)
        result[field] = value
    return result


__all__ = [
    "Choice",
    "entity_label",
    "filter_fields",
    "filter_html",
    "filter_values",
    "form_fields",
    "form_html",
    "key_field",
    "link_choices",
    "options_for",
    "parse_form",
    "view_name",
]
