"""
Описание полей сущностей.

Один список полей управляет всем: формой ввода, колонками таблиц, набором
валидируемых значений, подписями CSV и выпадающими списками справочников.
Поле с kind="reference" рисуется как QComboBox, значения берутся из
указанной сущности (например, пользователь из справочника users).
"""
from __future__ import annotations

from dataclasses import dataclass

from utils.validators import (
    EQUIPMENT_LABELS,
    EQUIPMENT_TYPES,
    RELATION_LABELS,
    RELATIONS,
    STATUS_LABELS,
    STATUS_SYSTEM,
    status_scope,
)


@dataclass(frozen=True)
class Field:
    """Поле сущности.

    kind: text | int | float | combo | ip | mac | reference
    reference: имя сущности-справочника для kind="reference"
    """

    name: str
    label: str
    kind: str = "text"
    required: bool = False
    max_len: int = 200
    hint: str = ""
    reference: str = ""
    #: Откуда брать значения списка: "" — справочник атрибута и записи,
    #: "users" — ФИО пользователей, "rooms" — кабинеты и помещения.
    source: str = ""


# --- рабочие места --------------------------------------------------------
WORKPLACE_FIELDS: tuple[Field, ...] = (
    Field("code", "Код РМ", required=True, max_len=32,
          hint="Номер выдаётся автоматически: РМ-0001"),
    Field("location", "Расположение", max_len=200, source="rooms",
          hint="Корпус, этаж, кабинет"),
    Field("user_login", "Ответственный", kind="reference", reference="users",
          hint="Пользователь из справочника"),
    Field("status", "Статус", kind="combo"),
    Field("comment", "Комментарий", max_len=200, hint="Свободный текст"),
)

# --- пользователи ---------------------------------------------------------
USER_FIELDS: tuple[Field, ...] = (
    Field("login", "Логин", required=True, max_len=32,
          hint="Номер выдаётся автоматически: user-0001"),
    Field("fio", "ФИО", max_len=100, hint="Фамилия, имя, отчество"),
    Field("position", "Должность", max_len=120),
    Field("department", "Подразделение", max_len=120),
    Field("phone", "Телефон", max_len=24, hint="+7 (900) 000-00-00"),
    Field("email", "Почта", max_len=120, hint="ivanov@example.ru"),
    Field("cabinet", "Кабинет (КБ)", max_len=32, source="rooms"),
    Field("ke", "КЕ", max_len=16, hint="Номер КЕ"),
    Field("profile_url", "Профиль", max_len=300, hint="Ссылка на профиль"),
    Field("status", "Статус", kind="combo"),
    Field("comment", "Комментарий", max_len=200, hint="Свободный текст"),
)

# --- склад и гарантия ------------------------------------------------------
# Общий хвост реквизитов техники: гарантия, место хранения и резерв. Поля
# одинаковы у всех видов техники, поэтому описаны один раз.
STOCK_FIELDS: tuple[Field, ...] = (
    Field("warranty_until", "Гарантия до", kind="date", max_len=20,
          hint="10.12.2027"),
    Field("storage_place", "Место хранения", max_len=100,
          hint="Склад, шкаф 3, полка 2"),
    Field("reserved_for", "Зарезервировано для", kind="reference",
          reference="users", hint="Пользователь из справочника"),
)

# --- компьютеры и ноутбуки ------------------------------------------------
# Набор реквизитов — по учётной таблице ПК: название, ФИО, кабинет,
# серийный номер, даты производства и инвентаризации, КЕ и вывод из
# эксплуатации. MAC-адрес из карточек убран.
COMPUTER_FIELDS: tuple[Field, ...] = (
    Field("inventory_no", "Инвентарный №", required=True, max_len=32,
          hint="Номер выдаётся автоматически: PC-0001"),
    Field("name", "Название ПК", max_len=100, hint="Например: BSH33WS-00001"),
    Field("model", "Модель", max_len=100, hint="Например: Dell OptiPlex 7010"),
    Field("cpu", "Процессор", max_len=100),
    Field("ram_gb", "ОЗУ, ГБ", kind="int", max_len=6),
    Field("disk_gb", "Диск, ГБ", kind="int", max_len=8),
    Field("os", "ОС", max_len=100),
    Field("ip", "IP-адрес", kind="ip", max_len=15, hint="192.168.0.10"),
    Field("mac", "MAC-адрес", kind="mac", max_len=17,
          hint="aa:bb:cc:dd:ee:ff"),
    Field("serial_no", "Серийный №", max_len=64),
    Field("owner", "ФИО", max_len=100, source="users",
          hint="Кто отвечает за технику"),
    Field("former_owner", "Бывший ответственный", max_len=100,
          source="users", hint="Кто отвечал за технику раньше"),
    Field("cabinet", "Расположение", max_len=32, source="rooms",
          hint="Берётся с рабочего места"),
    Field("profile_url", "Профиль", max_len=300, hint="Ссылка на профиль"),
    Field("manufacture_date", "Дата производства", kind="month", max_len=20,
          hint="Месяц и год: 12.2026"),
    Field("inventory_date", "Дата инвентаризации", kind="date", max_len=20,
          hint="10.12.2026"),
    Field("ke", "КЕ", max_len=16, hint="Номер КЕ"),
    Field("decommissioned_on", "Вывод из эксплуатации", max_len=20,
          hint="Дата вывода или «Да»"),
    *STOCK_FIELDS,
    Field("status", "Статус", kind="combo"),
    Field("comment", "Комментарий", max_len=200, hint="Свободный текст"),
)

LAPTOP_FIELDS: tuple[Field, ...] = (
    Field("inventory_no", "Инвентарный №", required=True, max_len=32,
          hint="Номер выдаётся автоматически: LT-0001"),
    Field("name", "Название ПК", max_len=100, hint="Например: NB Иванов"),
    Field("model", "Модель", max_len=100, hint="Например: Lenovo ThinkPad T14"),
    Field("cpu", "Процессор", max_len=100),
    Field("ram_gb", "ОЗУ, ГБ", kind="int", max_len=6),
    Field("disk_gb", "Диск, ГБ", kind="int", max_len=8),
    Field("os", "ОС", max_len=100),
    Field("ip", "IP-адрес", kind="ip", max_len=15),
    Field("mac", "MAC-адрес", kind="mac", max_len=17,
          hint="aa:bb:cc:dd:ee:ff"),
    Field("diagonal", "Диагональ, \"", kind="float", max_len=6,
          hint="Диагональ в дюймах"),
    Field("serial_no", "Серийный №", max_len=64),
    Field("owner", "ФИО", max_len=100, source="users",
          hint="Кто отвечает за технику"),
    Field("former_owner", "Бывший ответственный", max_len=100,
          source="users", hint="Кто отвечал за технику раньше"),
    Field("cabinet", "Расположение", max_len=32, source="rooms",
          hint="Берётся с рабочего места"),
    Field("profile_url", "Профиль", max_len=300, hint="Ссылка на профиль"),
    Field("manufacture_date", "Дата производства", kind="month", max_len=20,
          hint="Месяц и год: 12.2026"),
    Field("inventory_date", "Дата инвентаризации", kind="date", max_len=20,
          hint="10.12.2026"),
    Field("ke", "КЕ", max_len=16, hint="Номер КЕ"),
    Field("decommissioned_on", "Вывод из эксплуатации", max_len=20,
          hint="Дата вывода или «Да»"),
    *STOCK_FIELDS,
    Field("status", "Статус", kind="combo"),
    Field("comment", "Комментарий", max_len=200, hint="Свободный текст"),
)

# --- принтеры, мониторы, телефоны -----------------------------------------
PRINTER_FIELDS: tuple[Field, ...] = (
    Field("inventory_no", "Инвентарный №", required=True, max_len=32,
          hint="Номер выдаётся автоматически: PRN-0001"),
    Field("name", "Название принтера", max_len=100, hint="Например: МФУ HP LJ"),
    Field("model", "Модель", max_len=100, hint="Например: HP LaserJet M404"),
    Field("host_name", "Host Name", max_len=100, hint="Сетевое имя"),
    Field("manufacture_date", "Дата производства", kind="month", max_len=20,
          hint="Месяц и год: 12.2026"),
    Field("location", "Местоположение", max_len=200, source="rooms",
          hint="Корпус, этаж, кабинет"),
    Field("cabinet", "Расположение", max_len=32, source="rooms",
          hint="Берётся с рабочего места"),
    Field("ip", "IP-адрес", kind="ip", max_len=15),
    Field("mac", "MAC-адрес", kind="mac", max_len=17,
          hint="aa:bb:cc:dd:ee:ff"),
    Field("web_url", "Веб-интерфейс", max_len=300, hint="http://10.0.0.1/"),
    Field("serial_no", "Серийный №", max_len=64),
    Field("former_owner", "Бывший ответственный", max_len=100,
          source="users", hint="Кто отвечал за технику раньше"),
    Field("page_count", "Пробег, стр.", kind="int", max_len=8),
    Field("inventory_date", "Дата инвентаризации", kind="date", max_len=20,
          hint="10.12.2026"),
    Field("cartridge_model", "Картридж", max_len=100, source="cartridges",
          hint="Модель картриджа из справочника"),
    Field("decommissioned_on", "Вывод из эксплуатации", max_len=20,
          hint="Дата вывода или «Да»"),
    *STOCK_FIELDS,
    Field("status", "Статус", kind="combo"),
    Field("comment", "Комментарий", max_len=200, hint="Свободный текст"),
)

MONITOR_FIELDS: tuple[Field, ...] = (
    Field("inventory_no", "Инвентарный №", required=True, max_len=32,
          hint="Номер выдаётся автоматически: MON-0001"),
    Field("name", "Название монитора", max_len=100),
    Field("model", "Модель", max_len=100, hint="Например: Dell P2419H"),
    Field("diagonal", "Диагональ, \"", kind="float", max_len=6,
          hint="Диагональ в дюймах"),
    Field("mac", "MAC-адрес", kind="mac", max_len=17,
          hint="aa:bb:cc:dd:ee:ff"),
    Field("cabinet", "Расположение", max_len=32, source="rooms",
          hint="Берётся с рабочего места"),
    Field("manufacture_date", "Дата производства", kind="month", max_len=20,
          hint="Месяц и год: 12.2026"),
    Field("owner", "ФИО", max_len=100, source="users",
          hint="Кто отвечает за технику"),
    Field("former_owner", "Бывший ответственный", max_len=100,
          source="users", hint="Кто отвечал за технику раньше"),
    Field("serial_no", "Серийный №", max_len=64),
    Field("ke", "КЕ", max_len=16, hint="Номер КЕ"),
    Field("decommissioned_on", "Вывод из эксплуатации", max_len=20,
          hint="Дата вывода или «Да»"),
    *STOCK_FIELDS,
    Field("status", "Статус", kind="combo"),
    Field("comment", "Комментарий", max_len=200, hint="Свободный текст"),
)

PHONE_FIELDS: tuple[Field, ...] = (
    Field("inventory_no", "Инвентарный №", required=True, max_len=32,
          hint="Номер выдаётся автоматически: PH-0001"),
    Field("model", "Модель", max_len=100, hint="Например: Yealink T31P"),
    Field("phone_number", "Номер", max_len=24, hint="+7 (495) 000-00-00"),
    Field("imei", "IMEI", max_len=32),
    Field("mac", "MAC-адрес", kind="mac", max_len=17,
          hint="aa:bb:cc:dd:ee:ff"),
    Field("serial_no", "Серийный №", max_len=64),
    Field("former_owner", "Бывший ответственный", max_len=100,
          source="users", hint="Кто отвечал за технику раньше"),
    Field("cabinet", "Расположение", max_len=32, source="rooms",
          hint="Берётся с рабочего места"),
    Field("decommissioned_on", "Вывод из эксплуатации", max_len=20,
          hint="Дата вывода или «Да»"),
    *STOCK_FIELDS,
    Field("status", "Статус", kind="combo"),
    Field("comment", "Комментарий", max_len=200, hint="Свободный текст"),
)

# Связи техники, которые заполняются в форме вместе с реквизитами:
# рабочее место размещения и пользователь, которому выдана техника.
# В таблицах БД этих колонок нет — это версионные связи, форма применяет их
# после сохранения записи.
LINK_FIELDS: dict[str, tuple[Field, ...]] = {
    entity: (
        Field("workplace_code", "Рабочее место", kind="reference",
              reference="workplaces", hint="Где стоит техника"),
        Field("assigned_login", "Пользователь", kind="reference",
              reference="users", hint="Кому выдана техника"),
    )
    for entity in ("computers", "laptops", "printers", "monitors", "phones")
}

# Имя сущности → набор полей.
FIELDS: dict[str, tuple[Field, ...]] = {
    "workplaces": WORKPLACE_FIELDS,
    "users": USER_FIELDS,
    "computers": COMPUTER_FIELDS,
    "laptops": LAPTOP_FIELDS,
    "printers": PRINTER_FIELDS,
    "monitors": MONITOR_FIELDS,
    "phones": PHONE_FIELDS,
}

ENTITY_LABELS = {
    "workplaces": "Рабочее место",
    "users": "Пользователь",
    "computers": "ПК",
    "laptops": "Ноутбук",
    "printers": "Принтер",
    "monitors": "Монитор",
    "phones": "Телефон",
}
ENTITY_LABELS_PLURAL = {
    "workplaces": "Рабочие места",
    "users": "Пользователи",
    "computers": "ПК",
    "laptops": "Ноутбуки",
    "printers": "Принтеры",
    "monitors": "Мониторы",
    "phones": "Телефоны",
}

# Бизнес-ключ каждой сущности.
ENTITY_KEYS = {
    "workplaces": "code",
    "users": "login",
    "computers": "inventory_no",
    "laptops": "inventory_no",
    "printers": "inventory_no",
    "monitors": "inventory_no",
    "phones": "inventory_no",
}

# Таблицы БД для сущностей.
ENTITY_TABLES = {
    "workplaces": "workplaces",
    "users": "users",
    "computers": "computers",
    "laptops": "laptops",
    "printers": "printers",
    "monitors": "monitors",
    "phones": "phones",
}

# Сущности техники: имя сущности совпадает с типом, кроме компьютеров.
ENTITY_EQUIPMENT_TYPE = {
    "computers": "pc",
    "laptops": "laptop",
    "printers": "printer",
    "monitors": "monitor",
    "phones": "phone",
}

# Какие статусы допустимы для сущности (область применения из справочника).
ENTITY_STATUS_SCOPE = {
    "workplaces": "workplace",
    "users": "user",
    "computers": "equipment",
    "laptops": "equipment",
    "printers": "equipment",
    "monitors": "equipment",
    "phones": "equipment",
}


def entity_status_scope(entity: str) -> str:
    """Область применения статусов для сущности."""
    return ENTITY_STATUS_SCOPE.get(entity, "equipment")


# Виды полей, для которых ведётся свой справочник значений. Ключи, статусы,
# даты и ссылки на другие записи сюда не входят: у них своё хранение.
DICT_KINDS = ("text", "int", "float", "ip")


def dictionary_fields(entity: str) -> tuple[Field, ...]:
    """Поля сущности, у которых есть собственная таблица-справочник.

    Справочник есть у каждого атрибута: и у текста, и у чисел, и у дат,
    и у ссылок на другого пользователя. Исключение одно — бизнес-ключ:
    он уникален, и список его значений смысла не имеет.
    """
    key = ENTITY_KEYS.get(entity, "")
    return tuple(
        field for field in FIELDS.get(entity, ()) if field.name != key
    )


def dictionary_table(entity: str, field: str) -> str:
    """Имя таблицы-справочника атрибута: dict_computers_model."""
    return f"dict_{entity}_{field}"


def field_names(entity: str) -> tuple[str, ...]:
    """Имена полей сущности в порядке формы."""
    return tuple(field.name for field in FIELDS[entity])


def field_map(entity: str) -> dict[str, Field]:
    """Поля сущности по имени."""
    return {field.name: field for field in FIELDS[entity]}


def status_options(applies_to: str = "") -> list[tuple[str, str]]:
    """Пары (значение, подпись) для списка статусов.

    applies_to ограничивает список статусами, которые применимы к объекту
    (например, «Уволен» — только для пользователя). «Любой объект» подходит
    везде.
    """
    # Служебный статус «Удалён» в формах не выбирается: его ставит удаление.
    codes = [code for code in STATUS_LABELS if code not in STATUS_SYSTEM]
    if applies_to:
        codes = [
            code
            for code in codes
            if status_scope(code) in ("all", applies_to)
        ]
    return [(code, STATUS_LABELS[code]) for code in codes]


def equipment_options() -> list[tuple[str, str]]:
    """Пары (значение, подпись) для списка типов оборудования."""
    return [(value, EQUIPMENT_LABELS[value]) for value in EQUIPMENT_TYPES]


def relation_options() -> list[tuple[str, str]]:
    """Пары (значение, подпись) для роли пользователя в связи."""
    return [(value, RELATION_LABELS[value]) for value in RELATIONS]
