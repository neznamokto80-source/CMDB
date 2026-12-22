"""
Документы для печати: акт приёма-передачи, паспорт техники, лист РМ.

Печать идёт через браузер, как у наклеек: приложение пишет HTML-файл и
открывает его. Так документ печатается на любом принтере без настройки
страниц в программе, а подписи и дата ставятся на бумаге.
"""
from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

#: Общее оформление печатной страницы.
_STYLE = """
  body { font-family: Arial, sans-serif; margin: 24px; color: #111; }
  h1 { font-size: 18px; margin: 0 0 4px; }
  h2 { font-size: 14px; margin: 18px 0 6px; }
  .sub { color: #555; margin-bottom: 16px; font-size: 12px; }
  table { border-collapse: collapse; width: 100%; font-size: 12px; }
  th, td { border: 1px solid #888; padding: 5px 7px; text-align: left; vertical-align: top; }
  th { background: #eee; }
  .pairs td:first-child { width: 30%; background: #f6f6f6; }
  .header-line { display: flex; justify-content: space-between; margin: 0 0 12px; font-size: 13px; }
  .sign { margin-top: 36px; display: flex; gap: 40px; font-size: 13px; }
  .sign-block { flex: 1; }
  .sign-line { border-top: 1px solid black; margin: 28px 0 4px; }
  .sign-name { min-height: 1.2em; }
  .sign-date { margin-top: 8px; }
  .muted { color: #666; }
  @media print { body { margin: 10mm; } }
"""


def _esc(value) -> str:
    """Экранирует текст для HTML."""
    if value is None:
        return ""
    return html.escape(str(value))


def _pairs(rows: list[tuple[str, object]]) -> str:
    """Таблица «поле — значение»."""
    body = "".join(
        f"<tr><td>{_esc(caption)}</td><td>{_esc(value) if value else '—'}</td></tr>"
        for caption, value in rows
    )
    return f'<table class="pairs">{body}</table>'


def _table(headers: list[str], rows: list[list]) -> str:
    """Обычная таблица с заголовком."""
    head = "".join(f"<th>{_esc(title)}</th>" for title in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{_esc(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"<table><tr>{head}</tr>{body}</table>"


def _page(title: str, subtitle: str, parts: list[str]) -> str:
    """Собирает страницу документа."""
    body = "\n".join(parts)
    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<title>{_esc(title)}</title><style>{_STYLE}</style></head>
<body><h1>{_esc(title)}</h1>
<div class="sub">{_esc(subtitle)}</div>
{body}
</body></html>
"""


def _today() -> str:
    """Дата документа."""
    return datetime.now().strftime("%d.%m.%Y")


_MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def _date_in_words(date_text: str) -> str:
    """Дата для печати: «20» декабря 2026 г."""
    try:
        parsed = datetime.strptime(str(date_text), "%d.%m.%Y")
    except (TypeError, ValueError):
        return str(date_text or "")
    return f"«{parsed.day}» {_MONTHS[parsed.month - 1]} {parsed.year} г."

_UNITS = (
    "ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
    "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
)
_TENS = ("", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят",
         "семьдесят", "восемьдесят", "девяносто")
_HUNDREDS = ("", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот",
             "семьсот", "восемьсот", "девятьсот")


def _number_in_words(n: int) -> str:
    """Число прописью (до 999)."""
    n = int(n)
    if n < 0 or n > 999:
        return str(n)
    if n < 20:
        return _UNITS[n]
    if n < 100:
        tens, units = divmod(n, 10)
        word = _TENS[tens]
        if units:
            word += " " + _UNITS[units]
        return word.strip()
    hundreds, rest = divmod(n, 100)
    word = _HUNDREDS[hundreds]
    if rest:
        word += " " + _number_in_words(rest)
    return word.strip()


def _signature_blocks(
    left_title: str,
    left_name: str,
    right_title: str,
    right_name: str,
) -> str:
    """Два блока подписей для акта."""
    return (
        '<div class="sign">'
        '<div class="sign-block">'
        f"<div>{_esc(left_title)}</div>"
        '<div class="sign-line"></div>'
        f'<div class="sign-name">{_esc(left_name)}</div>'
        '<div class="sign-date">«__» ____________ 20__ г.</div>'
        '</div>'
        '<div class="sign-block">'
        f"<div>{_esc(right_title)}</div>"
        '<div class="sign-line"></div>'
        f'<div class="sign-name">{_esc(right_name)}</div>'
        '<div class="sign-date">«__» ____________ 20__ г.</div>'
        '</div>'
        '</div>'
    )


def transfer_act(
    person: dict,
    devices: list[dict],
    issuer: str = "",
    note: str = "",
    date_text: str = "",
) -> str:
    """Акт приёма-передачи техники: сотрудник и список устройств."""
    fio = str(person.get("fio") or person.get("login") or "")
    rows = [
        [
            index,
            item.get("type_label") or item.get("equipment_type"),
            item.get("equipment_no"),
            item.get("model") or "",
            item.get("serial_no") or "",
            item.get("workplace_code") or "",
        ]
        for index, item in enumerate(devices, start=1)
    ]
    parts = [
        f'<div class="header-line"><span>г. ________</span>'
        f'<span>{_esc(_date_in_words(date_text or _today()))}</span></div>',
        _pairs(
            [
                ("Сотрудник", f"{fio} ({person.get('login') or ''})"),
                ("Подразделение", person.get("department")),
                ("Должность", person.get("position")),
                ("Кабинет", person.get("cabinet")),
            ]
        ),
        "<h2>Передана техника</h2>",
        _table(
            ["№", "Тип", "Инвентарный №", "Модель", "Серийный №", "Рабочее место"],
            rows,
        ),
    ]
    if note:
        parts.append(f"<h2>Примечание</h2><p>{_esc(note)}</p>")
    parts.append(
        _signature_blocks(
            "Сдал (ИТ-отдел)", issuer, "Принял", fio
        )
    )
    parts.append(
        '<p class="muted">Оборудование передано в исправном состоянии, '
        'укомплектовано согласно спецификации. Стороны претензий друг к '
        'другу не имеют.</p>'
    )
    return _page(
        "Акт приёма-передачи техники",
        f"Передача оборудования сотруднику {fio}",
        parts,
    )


def workplace_act(
    workplace: dict,
    devices: list[dict],
    responsible: str = "",
    date_text: str = "",
) -> str:
    """Лист рабочего места: расположение, ответственный и техника."""
    parts = [
        _pairs(
            [
                ("Код РМ", workplace.get("code")),
                ("Расположение", workplace.get("location")),
                ("Ответственный", responsible or workplace.get("user_login")),
                ("Статус", workplace.get("status")),
                ("Дата", date_text or _today()),
            ]
        ),
        "<h2>Размещённая техника</h2>",
        _table(
            ["№", "Тип", "Инвентарный №", "Модель", "Серийный №"],
            [
                [
                    index,
                    item.get("type_label") or item.get("equipment_type"),
                    item.get("equipment_no"),
                    item.get("model") or "",
                    item.get("serial_no") or "",
                ]
                for index, item in enumerate(devices, start=1)
            ],
        ),
        '<div class="sign"><div>Проверил: '
        f"{_esc(responsible)}</div><div>Дата: {_esc(date_text or _today())}</div></div>",
    ]
    return _page(
        "Лист рабочего места",
        f"Рабочее место {workplace.get('code') or ''}",
        parts,
    )


def device_passport(
    device: dict,
    equipment_label: str,
    placement: dict | None,
    users: list[dict],
    jobs: list[dict] | None = None,
    details: list[tuple[str, object]] | None = None,
) -> str:
    """Паспорт устройства: реквизиты, размещение, выдача и обслуживание."""
    position = "не размещена"
    if placement:
        position = f"РМ {placement.get('workplace_code')} с {placement.get('valid_from', '')}"
    people = ", ".join(
        f"{item.get('user_login')}" for item in (users or [])
    ) or "не выдана"
    parts = [_pairs(details or [])]
    if details is None:
        parts = [
            _pairs(
                [
                    ("Инвентарный №", device.get("inventory_no")),
                    ("Тип", equipment_label),
                    ("Модель", device.get("model")),
                    ("Название", device.get("name")),
                    ("Серийный №", device.get("serial_no")),
                    ("Рабочее место", position),
                    ("Пользователи", people),
                ]
            )
        ]
    jobs = jobs or []
    parts.append("<h2>Обслуживание</h2>")
    if jobs:
        parts.append(
            _table(
                ["Дата", "Вид работ", "Описание", "Исполнитель", "Стоимость"],
                [
                    [
                        item.get("job_date"),
                        item.get("kind_label") or item.get("kind"),
                        item.get("description"),
                        item.get("performed_by"),
                        item.get("cost"),
                    ]
                    for item in jobs
                ],
            )
        )
    else:
        parts.append('<p class="muted">Записей об обслуживании нет.</p>')
    parts.append(
        '<div class="sign"><div>Ответственный: '
        f"{_esc(users[0].get('user_login') if users else '')}</div>"
        f"<div>Дата: {_esc(_today())}</div></div>"
    )
    return _page(
        "Паспорт техники",
        f"{equipment_label} {device.get('inventory_no') or ''}",
        parts,
    )


def inventory_protocol(
    title: str,
    started: str,
    rows: list[dict],
    totals: dict,
) -> str:
    """Протокол инвентаризации: что нашли, что не нашли, что лишнее."""
    parts = [
        _pairs(
            [
                ("Проверка", title),
                ("Начата", started),
                ("Проверено", totals.get("ok", 0)),
                ("Не найдено", totals.get("missing", 0)),
                ("Лишнее", totals.get("extra", 0)),
                ("Всего отмечено", totals.get("total", 0)),
                ("Дата печати", _today()),
            ]
        ),
        "<h2>Отметки проверки</h2>",
        _table(
            ["Результат", "Тип", "Инвентарный №", "РМ", "Когда", "Кто"],
            [
                [
                    item.get("result_label"),
                    item.get("type_label"),
                    item.get("equipment_no"),
                    item.get("workplace_code"),
                    item.get("checked_at"),
                    item.get("checked_by"),
                ]
                for item in rows
            ],
        ),
    ]
    return _page("Протокол инвентаризации", title, parts)


#: Сущность техники → тип оборудования.
EQUIPMENT_ENTITY = {
    "computers": "pc",
    "laptops": "laptop",
    "printers": "printer",
    "monitors": "monitor",
    "phones": "phone",
}


def build_record_document(services, entity: str, key: str) -> tuple[str, str]:
    """Документ для записи: имя файла и HTML.

    Пользователь — акт приёма-передачи, РМ — лист рабочего места,
    техника — паспорт с обслуживанием. Один код для карточки и списка.
    """
    from utils.fields import ENTITY_LABELS, FIELDS
    from utils.validators import EQUIPMENT_LABELS, STATUS_LABELS

    equipment_type = EQUIPMENT_ENTITY.get(entity, "")
    if entity == "users":
        card = services.users.card(key) or {}
        devices = []
        for link in card.get("devices") or []:
            type_ = str(link["equipment_type"])
            number = str(link["equipment_no"])
            device = services.equipment_service(type_).get_current(number) or {}
            placement = device.get("placement") or {}
            devices.append(
                {
                    "type_label": EQUIPMENT_LABELS.get(type_, type_),
                    "equipment_no": number,
                    "model": device.get("model"),
                    "serial_no": device.get("serial_no"),
                    "workplace_code": placement.get("workplace_code"),
                }
            )
        return f"act_{key}.html", transfer_act(card, devices, issuer=services.user)

    if entity == "workplaces":
        card = services.workplaces.card(key) or {}
        devices = []
        for link in card.get("devices") or []:
            type_ = str(link["equipment_type"])
            number = str(link["equipment_no"])
            device = services.equipment_service(type_).get_current(number) or {}
            devices.append(
                {
                    "type_label": EQUIPMENT_LABELS.get(type_, type_),
                    "equipment_no": number,
                    "model": device.get("model") or link.get("model"),
                    "serial_no": device.get("serial_no"),
                }
            )
        user = card.get("user") or {}
        page = workplace_act(
            card,
            devices,
            responsible=str(user.get("fio") or card.get("user_login") or ""),
        )
        return f"workplace_{key}.html", page

    if not equipment_type:
        raise ValueError(f"Для раздела {entity} документ не предусмотрен")
    device = services.entity_service(entity).get_current(key) or {}
    details = []
    for field in FIELDS[entity]:
        value = device.get(field.name)
        text = (
            STATUS_LABELS.get(str(value or ""), "")
            if field.name == "status"
            else ("" if value is None else str(value))
        )
        details.append((field.label, text))
    page = device_passport(
        device,
        ENTITY_LABELS.get(entity, "Техника"),
        device.get("placement"),
        device.get("users") or [],
        services.maintenance.jobs(equipment_type, key),
        details=details,
    )
    return f"passport_{key}.html", page


def write_document(path: Path, content: str) -> Path:
    """Пишет HTML-документ и возвращает путь."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def issue_act(
    device: dict,
    act_no: str,
    date_text: str,
    equipment_label: str = "",
    responsible: str = "",
    status: str = "",
    location: str = "",
) -> str:
    """Акт приёма-передачи оборудования: выдача."""
    return _act(
        device, act_no, "issue", date_text, equipment_label,
        responsible, status, location,
    )


def return_act(
    device: dict,
    act_no: str,
    date_text: str,
    equipment_label: str = "",
    responsible: str = "",
    status: str = "",
    location: str = "",
) -> str:
    """Акт приёма-передачи оборудования: возврат."""
    return _act(
        device, act_no, "return", date_text, equipment_label,
        responsible, status, location,
    )


def _act(
    device: dict,
    act_no: str,
    kind: str,
    date_text: str,
    equipment_label: str,
    responsible: str,
    status: str,
    location: str,
) -> str:
    """Общий шаблон акта приёма-передачи оборудования."""
    from utils.validators import STATUS_LABELS

    is_issue = kind == "issue"
    type_text = "на выдачу" if is_issue else "на возврат"
    act_type_text = "Выдача" if is_issue else "Возврат"
    name = str(device.get("name") or "")
    model = str(device.get("model") or "")
    serial = str(device.get("serial_no") or "")
    inv = str(device.get("inventory_no") or "")
    place = location or str(device.get("cabinet") or "")
    status_text = status or STATUS_LABELS.get(
        str(device.get("status") or ""), str(device.get("status") or "")
    )
    model_text = model or "—"
    is_issue = kind == "issue"
    left_title = "Сдал"
    right_title = "Принял"
    left_name = responsible if not is_issue else ""
    right_name = responsible if is_issue else ""
    phrase = (
        "Оборудование передано в исправном состоянии, укомплектовано "
        "согласно спецификации. Стороны претензий друг к другу не имеют."
        if is_issue
        else "Оборудование возвращено в состоянии согласно акту выдачи. "
        "Стороны претензий друг к другу не имеют."
    )
    parts = [
        f"<div class=\"sub\">{type_text}</div>",
        f'<div class="header-line"><span>г. ________</span>'
        f'<span>{_esc(_date_in_words(date_text))}</span></div>',
        _pairs(
            [
                ("Номер акта", act_no),
                ("Дата составления", date_text),
                ("Тип акта", act_type_text),
            ]
        ),
        "<h2>Оборудование</h2>",
        _pairs(
            [
                ("Наименование", name or "—"),
                ("Тип", equipment_label or "—"),
                ("Модель", model_text),
                ("Серийный номер", serial or "—"),
                ("Инвентарный номер", inv or "—"),
                ("Кабинет / локация", place or "—"),
            ]
        ),
        "<h2>Ответственный</h2>",
        f"<p>{_esc(responsible)}</p>",
        _signature_blocks(left_title, left_name, right_title, right_name),
        f'<p class="muted">{_esc(phrase)}</p>',
    ]
    return _page(
        "АКТ приёма-передачи оборудования",
        f"Акт приёма-передачи оборудования {type_text}",
        parts,
    )


def build_act_document(services, entity: str, key: str,
                      act_type: str, act_no: str) -> tuple[str, str]:
    """Имя файла и HTML акта для устройства."""
    from utils.fields import ENTITY_LABELS
    from utils.validators import EQUIPMENT_LABELS, STATUS_LABELS

    equipment_type = EQUIPMENT_ENTITY.get(entity, "")
    if not equipment_type:
        raise ValueError(f"Для раздела {entity} акт не предусмотрен")
    device = services.entity_service(entity).get_current(key) or {}
    equipment_label = EQUIPMENT_LABELS.get(equipment_type, equipment_type)
    responsible = ""
    users = device.get("users") or []
    if users:
        login = str(users[0].get("user_login") or "")
        if login:
            user_card = services.users.get_current(login) or {}
            responsible = str(user_card.get("fio") or login)
    location = str(device.get("cabinet") or "")
    placement = device.get("placement") or {}
    if not location and placement.get("workplace_code"):
        location = str(placement.get("workplace_code") or "")
    status_text = STATUS_LABELS.get(
        str(device.get("status") or ""), str(device.get("status") or "")
    )
    date_text = _today()
    if act_type == "issue":
        page = issue_act(
            device, act_no, date_text, equipment_label, responsible,
            status_text, location,
        )
        name = f"act_issue_{key}.html"
    else:
        page = return_act(
            device, act_no, date_text, equipment_label, responsible,
            status_text, location,
        )
        name = f"act_return_{key}.html"
    return name, page


def build_act_document_multi(services, entity: str, keys: list,
                      act_type: str, act_no: str) -> tuple[str, str]:
    """Имя файла и HTML акта для нескольких устройств."""
    from utils.fields import ENTITY_LABELS
    from utils.validators import EQUIPMENT_LABELS, STATUS_LABELS

    equipment_type = EQUIPMENT_ENTITY.get(entity, "")
    if not equipment_type:
        raise ValueError(f"Для раздела {entity} акт не предусмотрен")
    device_rows = []
    responsible = ""
    for key in keys:
        device = services.entity_service(entity).get_current(key) or {}
        users = device.get("users") or []
        if not responsible and users:
            login = str(users[0].get("user_login") or "")
            fio = str(users[0].get("fio") or "")
            if fio:
                responsible = fio
            elif login:
                user_card = services.users.get_current(login) or {}
                responsible = str(user_card.get("fio") or login)
        device_rows.append({
            "name": str(device.get("name") or "—"),
            "model": str(device.get("model") or "—"),
            "serial_no": str(device.get("serial_no") or "—"),
            "inventory_no": str(device.get("inventory_no") or key),
        })
    equipment_label = EQUIPMENT_LABELS.get(equipment_type, equipment_type)
    location = ""
    date_text = _today()
    is_issue = act_type == "issue"
    type_text = "на выдачу" if is_issue else "на возврат"
    act_type_text = "Выдача" if is_issue else "Возврат"
    phrase = (
        "Оборудование передано в исправном состоянии, укомплектовано "
        "согласно спецификации. Стороны претензий друг к другу не имеют."
        if is_issue
        else "Оборудование возвращено в состоянии согласно акту выдачи. "
        "Стороны претензий друг к другу не имеют."
    )
    total = len(device_rows)
    total_words = _number_in_words(total)
    rows_html = "".join(
        "<tr>"
        f"<td>{index}</td>"
        f"<td>{_esc(item['name'])}</td>"
        f"<td>{_esc(item['model'])}</td>"
        f"<td>{_esc(item['serial_no'])}</td>"
        f"<td>{_esc(item['inventory_no'])}</td>"
        f"<td>1</td>"
        "</tr>"
        for index, item in enumerate(device_rows, start=1)
    )
    table_html = (
        "<table><tr><th>№</th><th>Наименование</th><th>Модель</th>"
        "<th>Серийный номер</th><th>Инвентарный номер</th><th>Кол-во</th></tr>"
        + rows_html + "</table>"
    )
    parts = [
        f"<div class=\"sub\">{type_text}</div>",
        f'<div class="header-line"><span>г. ________</span>'
        f'<span>{_esc(_date_in_words(date_text))}</span></div>',
        _pairs([
            ("Номер акта", act_no),
            ("Дата составления", date_text),
            ("Тип акта", act_type_text),
        ]),
        "<h2>Оборудование</h2>",
        table_html,
        f"<p><b>Всего устройств: {total} ({total_words})</b></p>",
        "<h2>Ответственный</h2>",
        f"<p>{_esc(responsible)}</p>",
        _signature_blocks("Сдал", "" if is_issue else responsible,
                          "Принял", responsible if is_issue else ""),
        f'<p class="muted">{_esc(phrase)}</p>',
    ]
    name = f"act_{'issue' if is_issue else 'return'}_multi.html"
    page = _page(
        "АКТ приёма-передачи оборудования",
        f"Акт приёма-передачи оборудования {type_text}",
        parts,
    )
    return name, page


def create_act_document_multi(services, entity: str, keys: list,
                       act_type: str, folder) -> "Path":
    """Создаёт файл акта для нескольких устройств и сохраняет номер."""
    from pathlib import Path

    if act_type not in ("issue", "return"):
        raise ValueError(f"Неизвестный тип акта: {act_type}")
    date_text = _today()
    act_no = services.acts.next_act_no(date_text)
    name, page = build_act_document_multi(services, entity, keys, act_type, act_no)
    path = write_document(Path(folder) / name, page)
    for key in keys:
        device = services.entity_service(entity).get_current(key) or {}
        device_id = device.get("device_id")
        if device_id is not None:
            try:
                services.acts.save_act(
                    int(device_id), act_type, act_date=date_text, act_no=act_no
                )
            except Exception:  # noqa: BLE001
                pass
    return path


def create_act_document(services, entity: str, key: str,
                       act_type: str, folder) -> "Path":
    """Создаёт файл акта и сохраняет номер через ActService.

    Номер получается до записи файла; если запись файла не удалась,
    запись акта не создаётся.
    """
    from pathlib import Path

    if act_type not in ("issue", "return"):
        raise ValueError(f"Неизвестный тип акта: {act_type}")
    device = services.entity_service(entity).get_current(key) or {}
    device_id = device.get("device_id")
    if device_id is None:
        raise ValueError("Устройство не найдено")
    date_text = _today()
    act_no = services.acts.next_act_no(date_text)
    name, page = build_act_document(services, entity, key, act_type, act_no)
    path = write_document(Path(folder) / name, page)
    services.acts.save_act(
        int(device_id), act_type, act_date=date_text, act_no=act_no
    )
    return path


__all__ = [
    "build_record_document",
    "device_passport",
    "inventory_protocol",
    "transfer_act",
    "workplace_act",
    "write_document",
    "issue_act",
    "return_act",
    "build_act_document",
    "create_act_document",
    "build_act_document_multi",
    "create_act_document_multi",
]
