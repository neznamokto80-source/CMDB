"""
Описания объектов схемы.

У каждой таблицы, колонки и представления есть описание на русском языке.
Оно пишется в таблицу `schema_docs` при создании базы и при каждом запуске,
поэтому описание видно прямо в базе:

    SELECT * FROM schema_docs WHERE object_name = 'devices_data';

Список описаний — источник для этой таблицы. Тест проверяет, что ни одна
таблица, колонка или представление не остались без описания.
"""
from __future__ import annotations

import sqlite3

from db.attrs import ATTRS, attr_table

__all__ = ["COLUMNS", "TABLES", "VIEWS", "ensure_schema_docs"]

#: Общие колонки версионных таблиц.
VERSIONED = {
    "valid_from": "Начало действия версии (UTC)",
    "valid_to": "Конец действия версии; NULL — версия актуальна",
    "created_by": "Кто создал версию",
    "comment": "Свободный комментарий",
}

DEVICE = {
    "row_id": "Номер версии записи",
    "device_id": "Постоянный номер устройства: один для всех версий",
    "device_type": "Вид техники: pc, laptop, printer, monitor, phone",
    "inventory_no_attr_id": "Инвентарный номер: attr_inv_no.id",
    "name_attr_id": "Название: attr_name.id",
    "model_attr_id": "Модель: attr_model.id",
    "cpu_attr_id": "Процессор: attr_cpu.id",
    "ram_gb": "Объём ОЗУ, ГБ",
    "disk_gb": "Объём диска, ГБ",
    "os_attr_id": "Операционная система: attr_os.id",
    "ip_attr_id": "IP-адрес: attr_ip.id",
    "mac_attr_id": "MAC-адрес: attr_mac.id",
    "serial_no_attr_id": "Серийный номер: attr_serial.id",
    "owner_attr_id": "Ответственное лицо: attr_fio.id",
    "former_owner_attr_id": "Бывший ответственный: attr_fio.id",
    "cabinet_attr_id": "Кабинет: attr_room.id",
    "profile_url_attr_id": "Ссылка на профиль: attr_profile_url.id",
    "host_name_attr_id": "Сетевое имя: attr_hostname.id",
    "manufacture_date": "Дата производства",
    "inventory_date": "Дата инвентаризации",
    "ke_attr_id": "Номер КЕ: attr_ke.id",
    "decommissioned_on": "Дата вывода из эксплуатации",
    "location_attr_id": "Местоположение: attr_room.id",
    "web_url_attr_id": "Веб-интерфейс: attr_web_url.id",
    "page_count": "Пробег принтера, страниц",
    "cartridge_id": "Модель картриджа принтера: cartridges.cartridge_id",
    "diagonal": "Диагональ монитора, дюймы",
    "phone_number_attr_id": "Номер телефона: attr_phone_number.id",
    "imei_attr_id": "IMEI: attr_imei.id",
    "warranty_until": "Гарантия действует до",
    "storage_place_attr_id": "Место хранения: attr_storage_place.id",
    "reserved_for_id": "Зарезервировано для: users_data.user_id",
    "status": "Код статуса из справочника statuses",
    "is_draft": "1 — черновик записи, 0 — готовая запись",
}

DEVICE.update(VERSIONED)
DEVICE["comment"] = "Свободный комментарий к записи"
DEVICE["is_draft"] = "Черновик: 1 — запись сохранена неполной"

WORKPLACE = {
    "row_id": "Номер версии записи",
    "workplace_id": "Постоянный номер РМ: один для всех версий",
    "code_attr_id": "Код РМ: attr_workplace_code.id",
    "location_attr_id": "Расположение: attr_room.id",
    "user_id": "Ответственный: users_data.user_id",
    "status": "Код статуса из справочника statuses",
    "is_draft": "1 — черновик записи, 0 — готовая запись",
}

WORKPLACE.update(VERSIONED)
WORKPLACE["comment"] = "Свободный комментарий к записи"
WORKPLACE["is_draft"] = "Черновик: 1 — запись сохранена неполной"

USER = {
    "row_id": "Номер версии записи",
    "user_id": "Постоянный номер пользователя: один для всех версий",
    "login_attr_id": "Логин: attr_login.id",
    "fio_attr_id": "ФИО: attr_fio.id",
    "position_attr_id": "Должность: attr_position.id",
    "department_attr_id": "Подразделение: attr_department.id",
    "phone_attr_id": "Телефон: attr_phone_number.id",
    "email_attr_id": "Почта: attr_email.id",
    "cabinet_attr_id": "Кабинет: attr_room.id",
    "ke_attr_id": "Номер КЕ: attr_ke.id",
    "profile_url_attr_id": "Ссылка на профиль: attr_profile_url.id",
    "status": "Код статуса из справочника statuses",
    "is_draft": "1 — черновик записи, 0 — готовая запись",
}

USER.update(VERSIONED)
USER["comment"] = "Свободный комментарий к записи"
USER["is_draft"] = "Черновик: 1 — запись сохранена неполной"

#: Колонки таблиц атрибутов — одинаковы у всех attr-таблиц.
ATTR_COLUMNS = {
    "id": "Номер значения: на него ссылаются записи",
    "value_text": "Текст значения",
    "valid_from": "Начало действия значения (UTC)",
    "valid_to": "Конец действия значения; NULL — значение актуально",
    "created_by": "Кто добавил значение",
    "comment": "Примечание к значению",
    "manufacturer": "Производитель (модели, процессоры, ОС)",
    "operator": "Оператор связи (телефонные номера)",
    "ownership_type": "Тип собственности (помещения)",
}

#: Таблицы: имя → (описание, {колонка: описание}).
TABLES: dict[str, tuple[str, dict[str, str]]] = {
    "workplaces_data": (
        "Рабочие места, версии SCD2. Стабильный номер — workplace_id.",
        WORKPLACE,
    ),
    "users_data": (
        "Пользователи, версии SCD2. Стабильный номер — user_id.",
        USER,
    ),
    "devices_data": (
        "Вся техника в одной таблице: вид в device_type. Версии SCD2.",
        DEVICE,
    ),
    "workplace_equipment_data": (
        "Размещение техники на рабочих местах, версии SCD2.",
        {
            "row_id": "Номер версии связи",
            "workplace_id": "Рабочее место: workplaces_data.workplace_id",
            "device_id": "Устройство: devices_data.device_id",
            "valid_from": VERSIONED["valid_from"],
            "valid_to": VERSIONED["valid_to"],
            "comment": VERSIONED["comment"],
            "created_by": VERSIONED["created_by"],
        },
    ),
    "workplace_users": (
        "Пользователи, работающие на рабочем месте.",
        {
            "workplace_code": "Код РМ: workplaces.code",
            "user_id": "Пользователь: users_data.user_id",
            "created_at": "Когда добавлен",
        },
    ),
    "user_equipment_data": (
        "Выдача техники пользователям, версии SCD2.",
        {
            "row_id": "Номер версии связи",
            "user_id": "Пользователь: users_data.user_id",
            "device_id": "Устройство: devices_data.device_id",
            "relation": "Роль: owner, shared или responsible",
            "valid_from": VERSIONED["valid_from"],
            "valid_to": VERSIONED["valid_to"],
            "comment": VERSIONED["comment"],
            "created_by": VERSIONED["created_by"],
        },
    ),
    "equipment_kit_data": (
        "Комплект: аксессуар закреплён за основным устройством.",
        {
            "row_id": "Номер версии связи",
            "device_id": "Основное устройство: devices_data.device_id",
            "part_id": "Аксессуар: devices_data.device_id",
            "comment": VERSIONED["comment"],
            "valid_from": VERSIONED["valid_from"],
            "valid_to": VERSIONED["valid_to"],
            "created_by": VERSIONED["created_by"],
        },
    ),
    "service_jobs_data": (
        "Журнал обслуживания техники. Записи не переписываются.",
        {
            "job_id": "Номер записи журнала",
            "device_id": "Устройство: devices_data.device_id",
            "job_date": "Дата работ",
            "kind": "Вид работ: repair, maintenance, consumables, cartridge и другие",
            "description": "Что сделали",
            "cost": "Стоимость работ",
            "performed_by": "Кто выполнил: логин сотрудника или текст",
            "performed_by_employee": "1 — исполнитель выбран из сотрудников, 0 — введён текстом",
            "cartridge_model": "Модель картриджа при замене картриджа",
            "created_at": "Когда создана запись (UTC)",
            "created_by": "Кто создал запись",
        },
    ),
    "cartridges": (
        "Справочник моделей картриджей принтеров.",
        {
            "cartridge_id": "Номер модели картриджа",
            "model": "Модель картриджа",
            "printer_model": "Модель принтера, к которой подходит картридж",
            "comment": "Примечание",
            "created_at": "Когда добавлена модель (UTC)",
            "created_by": "Кто добавил модель",
            "deleted": "1 — модель помечена удалённой и скрыта в интерфейсе",
        },
    ),
    "printer_cartridges": (
        "Совместимые картриджи конкретного принтера.",
        {
            "link_id": "Номер связи",
            "device_id": "Принтер: devices_data.device_id",
            "cartridge_id": "Модель картриджа: cartridges.cartridge_id",
            "created_at": "Когда добавлена связь (UTC)",
            "created_by": "Кто добавил связь",
        },
    ),
    "device_models": (
        "Справочник моделей техники: характеристики для автозаполнения карточки.",
        {
            "model_id": "Номер модели",
            "model": "Модель: уникальна среди активных",
            "device_type": "Тип техники: pc, laptop, printer, monitor, phone",
            "diagonal": "Диагональ экрана, дюймы (мониторы и ноутбуки)",
            "cpu": "Процессор",
            "disk_gb": "Объём диска, ГБ",
            "manufacture_date": "Дата производства: месяц и год",
            "warranty_months": "Срок гарантии в месяцах (по умолчанию 12)",
            "comment": "Примечание к модели",
            "created_at": "Когда модель добавлена (UTC)",
            "created_by": "Кто добавил модель",
            "deleted": "1 — модель помечена удалённой и скрыта",
        },
    ),
    "device_model_cartridges": (
        "Совместимые картриджи модели принтера.",
        {
            "model_id": "Модель принтера: device_models.model_id",
            "cartridge_id": "Модель картриджа: cartridges.cartridge_id",
            "created_at": "Когда добавлена связь (UTC)",
            "created_by": "Кто добавил связь",
        },
    ),
    "inventory_sessions": (
        "Сессии инвентаризации: одна проверка — одна сессия.",
        {
            "session_id": "Номер сессии",
            "title": "Название проверки",
            "scope": "Область: пусто, cabinet:<кабинет> или код РМ",
            "started_at": "Когда начата (UTC)",
            "closed_at": "Когда закрыта; NULL — идёт",
            "created_by": "Кто начал",
        },
    ),
    "inventory_checks_data": (
        "Отметки инвентаризации: что нашли, что нет, что лишнее.",
        {
            "check_id": "Номер отметки",
            "session_id": "Сессия: inventory_sessions.session_id",
            "device_id": "Устройство: devices_data.device_id",
            "workplace_id": "Рабочее место: workplaces_data.workplace_id",
            "result": "Итог: ok, missing или extra",
            "checked_at": "Когда отмечено (UTC)",
            "checked_by": "Кто отметил",
            "comment": "Примечание к отметке",
        },
    ),
    "audit_log": (
        "Журнал действий. Не источник истории: история — в версиях.",
        {
            "id": "Номер записи журнала",
            "table_name": "Таблица или представление, где было действие",
            "business_key": "Ключ записи: инвентарный номер, код, логин",
            "action": "Действие: CREATE, UPDATE, DELETE, ATTACH или DETACH",
            "changed_at": "Когда (UTC)",
            "changed_by": "Кто изменил запись",
            "details": "JSON с изменёнными полями: было и стало",
            "device_id": "ID техники для фильтра журнала",
        },
    ),
    "statuses": (
        "Справочник статусов: значение поля status у записей.",
        {
            "status_id": "Номер статуса",
            "code": "Код статуса: active, repair и другие",
            "label": "Подпись в интерфейсе",
            "applies_to": "Область: equipment, user, workplace или all",
            "sort_order": "Порядок в списке",
            "comment": "Примечание",
            "is_system": "1 — служебный статус, в формах не выбирается",
            "deleted": "1 — статус удалён и скрыт",
            "created_by": "Кто добавил",
        },
    ),
    "entity_types": (
        "Типы сущностей: ПК, ноутбук, принтер, монитор, телефон, пользователь, РМ.",
        {
            "code": "Код типа",
            "title": "Подпись",
        },
    ),
    "status_applies": (
        "К каким типам сущностей применим статус.",
        {
            "status_id": "Статус: statuses.status_id",
            "entity_type": "Тип сущности: entity_types.code",
        },
    ),
    "attr_applies": (
        "К каким типам сущностей применимо значение атрибута.",
        {
            "attr_table": "Таблица атрибута: attr_model и другие",
            "attr_id": "Номер значения в этой таблице",
            "entity_type": "Тип сущности: entity_types.code",
        },
    ),
    "attr_registry": (
        "Реестр атрибутов: как поле показать и проверить.",
        {
            "attr_table": "Таблица атрибута",
            "entity_type": "Тип сущности",
            "column_name": "Колонка записи: model_attr_id",
            "title": "Подпись поля",
            "data_type": "Тип данных: text, int, real, date и другие",
            "is_required": "1 — поле обязательно",
            "validator": "Проверка значения: ip, mac, login и другие",
            "sort_order": "Порядок поля в форме",
        },
    ),
    "app_sessions": (
        "Кто сейчас работает с базой: отметки для сетевого режима.",
        {
            "session_id": "Номер сеанса",
            "user_login": "Логин пользователя",
            "host_name": "Имя компьютера",
            "started_at": "Начало сеанса (UTC)",
            "heartbeat": "Последний отклик (UTC)",
        },
    ),
    "schema_version": (
        "Версия схемы: строка на каждую применённую миграцию.",
        {
            "version": "Номер версии схемы",
            "app_version": "Версия приложения, записавшая базу",
        },
    ),
    "filter_state": (
        "Последние условия фильтра: с какими условиями открыть раздел.",
        {
            "entity": "Раздел: computers, users, workplaces и другие",
            "login": "Логин учётной записи",
            "values_json": "Условия поиска в JSON: поле → значение",
            "updated_at": "Когда условия менялись (UTC)",
        },
    ),
    "saved_filters": (
        "Сохранённые условия поиска: у каждого пользователя свои.",
        {
            "filter_id": "Номер набора условий",
            "entity": "Раздел: computers, users, workplaces и другие",
            "login": "Логин учётной записи",
            "name": "Название набора условий",
            "values_json": "Условия поиска в JSON: поле → значение",
            "created_at": "Когда набор сохранён (UTC)",
            "updated_at": "Когда набор изменён (UTC)",
        },
    ),
    "app_users": (
        "Учётные записи: логин, пароль и роль. Роль берётся отсюда.",
        {
            "id": "Номер учётной записи",
            "login": "Логин для входа",
            "full_name": "ФИО пользователя",
            "department": "Подразделение: ограничивает видимость записей",
            "role": "Роль: admin, editor, viewer или requester (портал заявителя)", "user_id": "Пользователь CMDB: users_data.user_id (для роли requester)",
            "password_hash": "Хеш пароля (PBKDF2-HMAC-SHA256)",
            "password_salt": "Соль хеша пароля",
            "is_active": "1 — вход разрешён",
            "created_at": "Дата создания записи (UTC)",
            "last_login": "Последний успешный вход (UTC)",
            "must_change_password": "1 — пароль надо сменить при входе",
            "password_changed_at": "Когда пароль менялся (UTC)",
            "failed_count": "Неудачных попыток входа подряд",
            "locked_until": "Блокировка до (UTC); NULL — не заблокирована",
            "password_algo": "Алгоритм хеша пароля",
            "password_iterations": "Число повторов хеширования",
            "reset_keyword_hash": "Хеш ключевого слова для сброса пароля",
            "reset_keyword_salt": "Соль хеша ключевого слова",
            "allow_admin_reset": "1 — администратор может сбросить пароль одноразово",
            "totp_enabled": "1 — включена двухфакторная аутентификация TOTP",
            "totp_secret": "Секрет TOTP (отдельное поле)",
            "totp_confirmed_at": "Когда 2FA подтверждена (UTC)",
            "totp_failed_count": "Неудачных попыток кода 2FA подряд",
            "totp_locked_until": "Блокировка 2FA до (UTC)",
        },
    ),
    "user_recovery_codes": (
        "Одноразовые коды восстановления 2FA (хранятся хешем).",
        {
            "code_id": "Номер кода",
            "login": "Логин учётной записи",
            "code_hash": "Хеш кода восстановления",
            "used": "1 — код уже использован",
            "used_at": "Когда код использован (UTC)",
            "created_at": "Когда код создан (UTC)",
        },
    ),
    "web_sessions": (
        "Сеансы веб-версии: вход хранится на сервере и отзывается.",
        {
            "session_id": "Случайный номер сеанса",
            "login": "Логин учётной записи",
            "created_at": "Когда сеанс открыт (UTC)",
            "last_seen": "Последний запрос (UTC): бездействие",
            "expires_at": "Абсолютный срок сеанса (UTC)",
            "address": "Адрес клиента",
            "user_agent": "Браузер клиента",
            "csrf_token": "Номер формы, привязанный к сеансу",
            "revoked": "1 — сеанс отозван",
        },
    ),
    "login_attempts": (
        "Попытки входа: по ним виден и ограничивается перебор.",
        {
            "attempt_id": "Номер попытки",
            "login": "Логин, под которым пытались войти",
            "attempted_at": "Когда была попытка (UTC)",
            "address": "Адрес клиента",
            "result": "Итог: ok, fail, locked",
            "reason": "Причина отказа",
        },
    ),
    "auth_events": (
        "События учётных записей: вход, блокировка, смена пароля.",
        {
            "event_id": "Номер события",
            "occurred_at": "Когда случилось (UTC)",
            "event_type": "Вид: login, logout, locked, password_changed и другие",
            "actor": "Кто выполнил действие",
            "target": "С кем или с чем действие",
            "address": "Адрес клиента",
            "details": "Подробности",
        },
    ),
    "password_history": (
        "Прежние хеши паролей: повтор последних трёх запрещён.",
        {
            "history_id": "Номер записи",
            "login": "Логин учётной записи",
            "password_hash": "Хеш прежнего пароля",
            "password_salt": "Соль прежнего пароля",
            "algorithm": "Алгоритм хеша",
            "iterations": "Число повторов хеширования",
            "created_at": "Когда пароль был установлен (UTC)",
        },
    ),
    "attachments": (
        "Вложения записей: скан акта, фото, паспорт техники.",
        {
            "attachment_id": "Номер вложения",
            "entity": "Раздел записи: computers, users, workplaces и другие",
            "entity_key": "Ключ записи: инвентарный номер, код РМ, логин",
            "file_name": "Исходное имя файла",
            "stored_name": "Имя файла в каталоге attachments",
            "caption": "Подпись к вложению",
            "size": "Размер файла, байт",
            "created_at": "Когда добавлено (UTC)",
            "created_by": "Кто добавил",
            "av_status": "Проверка антивирусом: pending, clean, infected",
            "av_checked_at": "Когда проверено (UTC)",
            "av_details": "Подробности проверки",
        },
    ),
    "software": (
        "Программы: что установлено в организации.",
        {
            "software_id": "Номер программы",
            "name": "Название программы",
            "vendor": "Изготовитель",
            "kind": "Вид: os, office, utility, other",
            "notes": "Примечание",
            "is_active": "1 — учёт ведётся",
            "created_at": "Когда добавлено (UTC)",
            "created_by": "Кто добавил",
        },
    ),
    "licenses": (
        "Лицензии программ: ключ, число мест и срок.",
        {
            "license_id": "Номер лицензии",
            "software_id": "Программа: software.software_id",
            "license_key": "Ключ или номер лицензии",
            "seats": "Сколько мест оплачено",
            "valid_until": "Лицензия действует до",
            "purchase_date": "Дата покупки",
            "notes": "Примечание",
            "is_active": "1 — лицензия учитывается",
            "deleted": "1 — лицензия удалена и скрыта",
            "created_at": "Когда добавлено (UTC)",
            "created_by": "Кто добавил",
        },
    ),
    "license_devices": (
        "На каких устройствах стоит лицензия.",
        {
            "license_device_id": "Номер связи",
            "license_id": "Лицензия: licenses.license_id",
            "device_type": "Вид техники: pc, laptop, printer, monitor, phone",
            "inventory_no": "Инвентарный номер устройства",
            "assigned_at": "Когда поставлено устройству (UTC)",
            "created_by": "Кто поставил",
        },
    ),
    "ci_relation_types": (
        "Справочник типов связей между КЕ (оборудованием).",
        {
            "relation_type_id": "Номер типа связи",
            "code": "Код типа: connected_to, powered_by, mounted_in, depends_on",
            "name": "Название связи (исходящая)",
            "reverse_name": "Название обратной связи (входящая)",
            "deleted": "1 — тип связи удалён и скрыт",
        },
    ),
    "ci_relationships_data": (
        "Версионные связи графа КЕ (SCD2).",
        {
            "row_id": "Номер версии связи",
            "relation_id": "Постоянный номер связи",
            "parent_device_id": "Родительское устройство: devices_data.device_id",
            "child_device_id": "Дочернее устройство: devices_data.device_id",
            "relation_type_id": "Тип связи: ci_relation_types.relation_type_id",
            "comment": "Комментарий к связи",
            "created_by": "Кто создал версию",
            "valid_from": "Начало действия версии (UTC)",
            "valid_to": "Конец действия версии; NULL — связь актуальна",
        },
    ),
    "departments": (
        "Иерархический справочник подразделений.",
        {
            "department_id": "Номер подразделения",
            "parent_id": "Родительское подразделение; NULL — верхний уровень",
            "code": "Код подразделения",
            "name": "Название подразделения",
            "deleted": "1 — подразделение удалено и скрыто",
        },
    ),
    "locations": (
        "Иерархический справочник локаций и помещений.",
        {
            "location_id": "Номер локации",
            "parent_id": "Родительская локация; NULL — верхний уровень",
            "location_type": "Тип локации: room, building, floor и другие",
            "name": "Название локации",
            "deleted": "1 — локация удалена и скрыта",
        },
    ),
    "assignment_groups": (
        "Рабочие группы ITSM: первая и вторая линия, группы изменений.",
        {
            "group_id": "Номер группы",
            "code": "Код группы",
            "name": "Название группы",
            "description": "Описание группы",
            "support_line": "Линия поддержки группы (1, 2, ...)",
            "default_sla_rule_id": "SLA по умолчанию: sla_rules.rule_id",
            "deleted": "1 — группа удалена и скрыта",
        },
    ),
    "assignment_group_members": (
        "Состав рабочих групп: кто входит и кто руководитель.",
        {
            "group_id": "Группа: assignment_groups.group_id",
            "app_user_id": "Учётная запись: app_users.id",
            "is_lead": "1 — руководитель группы",
        },
    ),
    "sla_rules": (
        "Нормативы SLA по типу тикета и приоритету.",
        {
            "rule_id": "Номер правила",
            "ticket_type": "Тип тикета: interaction, incident, change",
            "priority": "Приоритет: critical, high, medium, low",
            "response_minutes": "Норматив реакции, минут",
            "resolution_minutes": "Норматив решения, минут",
            "active": "1 — правило действует",
            "description": "Описание правила SLA для этого типа и приоритета",
        },
    ),
    "ticket_counters": (
        "Счётчики номеров тикетов по типам: HD, INC, CHG.",
        {
            "ticket_type": "Тип тикета: interaction, incident, change",
            "last_number": "Последний выданный номер",
        },
    ),
    "tickets_data": (
        "Версионные тикеты ITSM (SCD2): обращения, инциденты, изменения.",
        {
            "row_id": "Номер версии тикета",
            "ticket_id": "Постоянный номер тикета",
            "ticket_number": "Номер для людей: HD-00001, INC-00001, CHG-00001",
            "ticket_type": "Тип: interaction, incident, change",
            "title": "Краткое описание",
            "description": "Полное описание",
            "status": "Статус жизненного цикла",
            "priority": "Приоритет",
            "requester_user_id": "Заявитель: users_data.user_id",
            "assignment_group_id": "Группа: assignment_groups.group_id",
            "cartridge_id": "Картридж: cartridges.cartridge_id",
            "assignee_app_user_id": "Исполнитель: app_users.id",
            "parent_ticket_id": "Родительский тикет: tickets_data.ticket_id",
            "sla_due_at": "Срок решения по SLA (UTC)",
            "sla_paused_at": "Когда SLA поставлен на паузу (UTC)",
            "resolution_summary": "Текст решения",
            "change_risk": "Риск изменения",
            "rollback_plan": "План отката изменения",
            "created_by": "Кто создал версию",
            "valid_from": "Начало действия версии (UTC)",
            "valid_to": "Конец действия версии; NULL — версия актуальна",
        },
    ),
    "ticket_devices_data": (
        "Версионные связи тикета с КЕ (оборудованием).",
        {
            "row_id": "Номер версии связи",
            "ticket_id": "Тикет: tickets_data.ticket_id",
            "device_id": "Устройство: devices_data.device_id",
            "valid_from": "Начало действия версии (UTC)",
            "valid_to": "Конец действия версии; NULL — связь актуальна",
        },
    ),
    "ticket_activities": (
        "Ход работ по тикету: комментарии, смена статусов и групп, эскалации.",
        {
            "activity_id": "Номер записи",
            "ticket_id": "Тикет: tickets_data.ticket_id",
            "activity_type": "Вид: comment, status_change, group_change, escalation, approval",
            "author_login": "Автор записи",
            "message": "Текст записи",
            "created_at": "Когда создано (UTC)",
            "is_public": "1 — запись видна заявителю на портале",
        },
    ),
    "service_catalog_items": (
        "Шаблоны заявок портала самообслуживания.",
        {
            "item_id": "Номер шаблона",
            "code": "Код шаблона",
            "name": "Название шаблона",
            "category": "Категория шаблона",
            "description": "Описание для заявителя",
            "assignment_group_id": "Группа первой линии",
            "priority": "Приоритет создаваемого тикета",
            "auto_escalate_to_incident": "1 — сразу создать инцидент",
            "active": "1 — шаблон доступен на портале",
        },
    ),
    "device_acts": (
        "История актов приёма-передачи техники: выдача и возврат.",
        {
            "act_id": "Номер записи акта",
            "device_id": "Устройство: devices_data.device_id",
            "act_type": "Тип акта: issue (выдача) или return (возврат)",
            "act_no": "Номер акта: АКТ-YYYY-NN",
            "act_date": "Дата составления акта",
            "created_at": "Когда создано (UTC)",
            "created_by": "Кто создал",
        },
    ),
    "act_sequence": (
        "Счётчик номеров актов по году составления.",
        {
            "year": "Год акта",
            "last_number": "Последний выданный номер за этот год",
        },
    ),
    "schema_docs": (
        "Описания таблиц, колонок и представлений этой базы.",
        {
            "kind": "Вид объекта: table, column или view",
            "object_name": "Имя таблицы или представления",
            "column_name": "Имя колонки; пусто для таблицы и представления",
            "description": "Описание на русском языке",
        },
    ),
}

#: Представления: имя → описание.
VIEWS: dict[str, str] = {
    "devices": "Вся техника с текстовыми реквизитами.",
    "computers": "Только компьютеры из devices (только чтение).",
    "laptops": "Только ноутбуки из devices (только чтение).",
    "printers": "Только принтеры из devices (только чтение).",
    "monitors": "Только мониторы из devices (только чтение).",
    "phones": "Только телефоны из devices (только чтение).",
    "users": "Пользователи с текстовыми реквизитами.",
    "workplaces": "Рабочие места с кодом, местом и ответственным.",
    "workplace_equipment": "Размещения с кодом РМ и инвентарным номером.",
    "workplace_users": "Пользователи рабочего места.",
    "user_equipment": "Выдачи с логином и инвентарным номером.",
    "equipment_kit": "Комплекты с номерами основного устройства и аксессуара.",
    "service_jobs": "Журнал обслуживания с номером устройства.",
    "v_printer_cartridges": "Совместимые картриджи принтеров с номерами и моделями.",
    "inventory_checks": "Отметки инвентаризации с номерами устройства и РМ.",
    "v_workplaces_current": "Актуальные версии рабочих мест.",
    "v_users_current": "Актуальные версии пользователей.",
    "v_computers_current": "Актуальные компьютеры.",
    "v_laptops_current": "Актуальные ноутбуки.",
    "v_printers_current": "Актуальные принтеры.",
    "v_monitors_current": "Актуальные мониторы.",
    "v_phones_current": "Актуальные телефоны.",
    "v_workplace_devices": "Активные размещения с реквизитами рабочего места.",
    "v_user_equipment_active": "Активные выдачи с ФИО и подразделением.",
    "v_workplaces_history": "История РМ с признаком «актуально/архив».",
    "v_users_history": "История пользователей.",
    "v_computers_history": "История компьютеров.",
    "v_laptops_history": "История ноутбуков.",
    "v_printers_history": "История принтеров.",
    "v_monitors_history": "История мониторов.",
    "v_phones_history": "История телефонов.",
    "v_workplace_equipment_history": "История размещений.",
    "v_user_equipment_history": "История выдач.",
    "ci_relationships": "Связи КЕ с текстовыми номерами, типами и обратными названиями.",
    "tickets": "Тикеты с типом, статусом, группой, исполнителем и SLA.",
    "ticket_devices": "Связанные с тикетом КЕ с инвентарными номерами.",
}

#: Короткие описания атрибутов для таблиц attr_<код>.
_ATTR_DESCRIPTIONS = {
    "model": "Модели техники: ПК, принтеры, мониторы, телефоны.",
    "inv_no": "Инвентарные номера техники.",
    "serial": "Серийные номера техники.",
    "barcode": "Штрихкоды техники.",
    "ip": "IP-адреса техники.",
    "mac": "MAC-адреса техники.",
    "hostname": "Сетевые имена устройств.",
    "imei": "IMEI телефонов.",
    "phone_number": "Номера телефонов: техники и пользователей.",
    "login": "Логины пользователей.",
    "fio": "ФИО: пользователей и ответственных.",
    "email": "Адреса почты.",
    "workplace_code": "Коды рабочих мест.",
    "workplace_name": "Наименования рабочих мест.",
    "room": "Помещения и кабинеты.",
    "name": "Названия техники.",
    "cpu": "Процессоры.",
    "os": "Операционные системы.",
    "position": "Должности.",
    "department": "Подразделения.",
    "ke": "Номера КЕ.",
    "profile_url": "Ссылки на профили.",
    "storage_place": "Места хранения техники.",
    "web_url": "Веб-интерфейсы техники.",
}

#: Плоский словарь колонок: (таблица, колонка) → описание.
COLUMNS: dict[tuple[str, str], str] = {}
for _table, (_title, _columns) in TABLES.items():
    for _column, _text in _columns.items():
        COLUMNS[(_table, _column)] = _text
for _code, _title in ATTRS.items():
    _table = attr_table(_code)
    for _column, _text in ATTR_COLUMNS.items():
        COLUMNS[(_table, _column)] = _text


def _attr_table_description(code: str) -> str:
    """Описание таблицы атрибута: «Значения: модели техники…»."""
    return f"Значения атрибута «{ATTRS[code]}». " + _ATTR_DESCRIPTIONS.get(code, "")


def ensure_schema_docs(conn: sqlite3.Connection) -> int:
    """Создаёт и заполняет таблицу описаний. Безопасно повторять.

    Каждый запуск описания перезаписываются: так они совпадают с кодом.
    Возвращает число записанных строк.
    """
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_docs ("
        " kind TEXT NOT NULL,"
        " object_name TEXT NOT NULL,"
        " column_name TEXT NOT NULL DEFAULT '',"
        " description TEXT NOT NULL,"
        " PRIMARY KEY (kind, object_name, column_name))"
    )
    # В Oracle пустая строка — NULL, а column_name входит в первичный ключ.
    # Поэтому для Oracle пустое имя колонки хранится как пробел.
    empty_column = " " if getattr(conn, "engine", "") == "oracle" else ""
    rows: list[tuple[str, str, str, str]] = []
    for table, (title, columns) in TABLES.items():
        rows.append(("table", table, empty_column, title))
        for column, text in columns.items():
            rows.append(("column", table, column, text))
    for code in ATTRS:
        table = attr_table(code)
        rows.append(("table", table, empty_column,
                     _attr_table_description(code)))
        for column, text in ATTR_COLUMNS.items():
            rows.append(("column", table, column, text))
    for view, text in VIEWS.items():
        rows.append(("view", view, empty_column, text))
    conn.execute("DELETE FROM schema_docs")
    conn.executemany(
        "INSERT INTO schema_docs(kind, object_name, column_name, description)"
        " VALUES (?,?,?,?)",
        rows,
    )
    return len(rows)
