-- Схема БД CMDB. SCD Type 2 для всех сущностей.
--
-- Таблицы записи хранят номера: вид техники — device_type, текст реквизита —
-- номер значения в attr-таблице, связи — номера записей (device_id, user_id,
-- workplace_id). Представления с привычными именами (devices, users,
-- workplaces, workplace_equipment…) собирают из номеров текст; см.
-- db/schema_views.sql.
--
-- Описание каждой таблицы, колонки и представления лежит в таблице
-- schema_docs (см. db/schema_docs.py): SELECT * FROM schema_docs.
-- Каждая строка версионной таблицы — версия, действовавшая в интервале
-- [valid_from, valid_to). valid_to IS NULL — актуальная версия.
-- Частичные UNIQUE-индексы гарантируют ровно одну актуальную версию
-- на бизнес-ключ. Физических DELETE нет: удаление = закрытие интервала.
--
-- Версия 2 добавила: справочник пользователей, ноутбуки, телефоны,
-- версионную выдачу техники пользователям (user_equipment) и разрешила
-- несколько устройств одного типа на одном рабочем месте.

-- 1. Рабочие места ---------------------------------------------------------
-- Реквизиты хранятся номерами значений в attr-таблицах. Стабильный номер
-- записи — workplace_id: он один для всех версий РМ.
CREATE TABLE IF NOT EXISTS workplaces_data (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    workplace_id  INTEGER NOT NULL,
    code_attr_id  INTEGER,
    location_attr_id INTEGER,
    user_id       INTEGER,
    status        TEXT NOT NULL DEFAULT 'active',
    is_draft      INTEGER NOT NULL DEFAULT 0,
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_workplaces_code_current
    ON workplaces_data(code_attr_id) WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_workplaces_entity_current
    ON workplaces_data(workplace_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_workplaces_history
    ON workplaces_data(code_attr_id, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_workplaces_valid_to
    ON workplaces_data(code_attr_id, valid_to);

-- 2. Пользователи (справочник) --------------------------------------------
CREATE TABLE IF NOT EXISTS users_data (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    login_attr_id INTEGER,
    fio_attr_id   INTEGER,
    position_attr_id INTEGER,
    department_attr_id INTEGER,
    phone_attr_id INTEGER,
    email_attr_id INTEGER,
    cabinet_attr_id INTEGER,
    ke_attr_id    INTEGER,
    profile_url_attr_id INTEGER,
    status        TEXT NOT NULL DEFAULT 'active',
    is_draft      INTEGER NOT NULL DEFAULT 0,
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_users_login_current
    ON users_data(login_attr_id) WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_users_entity_current
    ON users_data(user_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_users_history
    ON users_data(login_attr_id, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_users_valid_to
    ON users_data(login_attr_id, valid_to);

-- 3. Техника: компьютеры, ноутбуки, принтеры, мониторы и телефоны --------
-- Одна таблица для всех устройств. Вид устройства — колонка device_type.
-- Текстовые реквизиты — номера значений attr-таблиц, числа и даты — колонки.
CREATE TABLE IF NOT EXISTS devices_data (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id     INTEGER NOT NULL,
    device_type   TEXT NOT NULL
                  CHECK (device_type IN ('pc','laptop','printer','monitor','phone')),
    inventory_no_attr_id INTEGER,
    name_attr_id  INTEGER,
    model_attr_id INTEGER,
    cpu_attr_id   INTEGER,
    ram_gb        INTEGER,
    disk_gb       INTEGER,
    os_attr_id    INTEGER,
    ip_attr_id    INTEGER,
    mac_attr_id   INTEGER,
    serial_no_attr_id INTEGER,
    owner_attr_id INTEGER,
    former_owner_attr_id INTEGER,
    cabinet_attr_id INTEGER,
    profile_url_attr_id INTEGER,
    host_name_attr_id INTEGER,
    manufacture_date TEXT,
    inventory_date   TEXT,
    ke_attr_id    INTEGER,
    decommissioned_on TEXT,
    location_attr_id INTEGER,
    web_url_attr_id INTEGER,
    page_count    INTEGER,
    cartridge_id  INTEGER,
    diagonal      REAL,
    phone_number_attr_id INTEGER,
    imei_attr_id  INTEGER,
    warranty_until TEXT,
    storage_place_attr_id INTEGER,
    reserved_for_id INTEGER,
    status        TEXT NOT NULL DEFAULT 'active',
    is_draft      INTEGER NOT NULL DEFAULT 0,
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (ram_gb IS NULL OR ram_gb > 0),
    CHECK (disk_gb IS NULL OR disk_gb > 0),
    CHECK (diagonal IS NULL OR diagonal > 0),
    CHECK (page_count IS NULL OR page_count >= 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_devices_inv_current
    ON devices_data(inventory_no_attr_id) WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_devices_entity_current
    ON devices_data(device_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_devices_history
    ON devices_data(inventory_no_attr_id, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_devices_valid_to
    ON devices_data(inventory_no_attr_id, valid_to);
CREATE INDEX IF NOT EXISTS ix_devices_type
    ON devices_data(device_type, valid_to);

-- 8. Размещение техники на РМ (версионная связь) --------------------------
-- Связь хранит номера записей: РМ и устройство.
CREATE TABLE IF NOT EXISTS workplace_equipment_data (
    row_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    workplace_id    INTEGER NOT NULL,
    device_id       INTEGER NOT NULL,
    valid_from      TEXT NOT NULL,
    valid_to        TEXT,
    comment         TEXT,
    created_by      TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_wp_equipment_pair
    ON workplace_equipment_data(workplace_id, device_id) WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_equipment_active_owner
    ON workplace_equipment_data(device_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_wp_equipment_history
    ON workplace_equipment_data(workplace_id, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_wp_equipment_device
    ON workplace_equipment_data(device_id, valid_from DESC);

-- 9. Выдача техники пользователям (версионная связь, много-ко-многим) ------
CREATE TABLE IF NOT EXISTS user_equipment_data (
    row_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    device_id       INTEGER NOT NULL,
    relation        TEXT NOT NULL DEFAULT 'owner',  -- owner | shared | responsible
    valid_from      TEXT NOT NULL,
    valid_to        TEXT,
    comment         TEXT,
    created_by      TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_user_equipment_pair
    ON user_equipment_data(user_id, device_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_user_equipment_device
    ON user_equipment_data(device_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_user_equipment_history
    ON user_equipment_data(user_id, valid_from DESC);

-- 10. Журнал действий (не источник истории) -------------------------------
CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name   TEXT NOT NULL,
    business_key TEXT NOT NULL,
    action       TEXT NOT NULL,   -- CREATE | UPDATE | DELETE | ATTACH | DETACH
    changed_at   TEXT NOT NULL,
    changed_by   TEXT NOT NULL,
    details      TEXT,            -- JSON: {поле: [было, стало]}
    device_id    INTEGER          -- ID техники для быстрого фильтра
);
CREATE INDEX IF NOT EXISTS ix_audit_key
    ON audit_log(table_name, business_key, changed_at DESC);
CREATE INDEX IF NOT EXISTS ix_audit_time
    ON audit_log(changed_at DESC);

-- 11. Справочник статусов -------------------------------------------------
-- Не версионная таблица: это настройка. code — значение поля status
-- сущностей, label — подпись в интерфейсе, applies_to — к какому объекту
-- относится статус: equipment (техника), user (пользователь), workplace
-- (рабочее место), all (любой).
CREATE TABLE IF NOT EXISTS statuses (
    status_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT NOT NULL UNIQUE,
    label         TEXT NOT NULL,
    applies_to    TEXT NOT NULL DEFAULT 'all'
                  CHECK (applies_to IN ('equipment','user','workplace','all')),
    sort_order    INTEGER NOT NULL DEFAULT 0,
    comment       TEXT,
    is_system     INTEGER NOT NULL DEFAULT 0,
    deleted       INTEGER NOT NULL DEFAULT 0,
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_statuses_scope
    ON statuses(applies_to, sort_order);
INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order) VALUES
    ('active',      'Активен',   'all',       10),
    ('repair',      'В ремонте', 'equipment', 20),
    ('storage',     'На складе', 'equipment', 30),
    ('written_off', 'Списан',    'equipment', 40),
    ('works',       'Работает',  'user',      50),
    ('fired',       'Уволен',    'user',      60);
-- Служебный статус «Удалён» добавляет миграция v6: на старой базе колонки
-- is_system ещё нет, и вставка здесь упала бы до миграций.
-- Он ставится при удалении записи и в формах не выбирается.

-- 12. Справочник значений атрибутов ---------------------------------------
-- Значения атрибутов живут в общих таблицах attr_<код> (раздел 18).
-- Отдельная таблица attribute_values больше не нужна: миграция v11 её удаляет.

-- 13. Комплект техники ------------------------------------------------
-- Аксессуар закреплён за системным блоком или ноутбуком: монитор, принтер,
-- телефон. Аксессуар входит в один комплект; у устройства много аксессуаров.
CREATE TABLE IF NOT EXISTS equipment_kit_data (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id     INTEGER NOT NULL,
    part_id       INTEGER NOT NULL,
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_kit_part
    ON equipment_kit_data(part_id) WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_kit_pair
    ON equipment_kit_data(device_id, part_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_kit_device
    ON equipment_kit_data(device_id, valid_from DESC);

-- 14. Журнал обслуживания техники ---------------------------------------
-- Ремонт, замена расходников, проверка: что сделали, когда, кем и за сколько.
-- Это не версионная таблица: записи журнала не переписываются.
CREATE TABLE IF NOT EXISTS service_jobs_data (
    job_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id     INTEGER NOT NULL,
    job_date      TEXT NOT NULL,
    kind          TEXT NOT NULL DEFAULT 'repair',
    description   TEXT,
    cost          REAL,
    performed_by  TEXT,
    performed_by_employee INTEGER NOT NULL DEFAULT 0,
    cartridge_model TEXT,
    created_at    TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_service_jobs_device
    ON service_jobs_data(device_id, job_date DESC);

-- 14a. Картриджи принтеров ------------------------------------------------
-- Справочник моделей картриджей. Принтер ссылается на модель картриджа,
-- замена картриджа пишется в журнал обслуживания с моделью и датой.
CREATE TABLE IF NOT EXISTS cartridges (
    cartridge_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    model         TEXT NOT NULL,
    printer_model TEXT,
    comment       TEXT,
    created_at    TEXT NOT NULL DEFAULT '',
    created_by    TEXT,
    deleted       INTEGER NOT NULL DEFAULT 0
);

-- 14b. Совместимые картриджи конкретного принтера ----------------------
-- Принтер ссылается на несколько моделей картриджей. При замене картриджа
-- список моделей строится только из связей выбранного принтера.
CREATE TABLE IF NOT EXISTS printer_cartridges (
    link_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id     INTEGER NOT NULL,
    cartridge_id  INTEGER NOT NULL,
    created_at    TEXT NOT NULL DEFAULT '',
    created_by    TEXT,
    UNIQUE (device_id, cartridge_id)
);
CREATE INDEX IF NOT EXISTS ix_printer_cartridges_device
    ON printer_cartridges(device_id);
CREATE INDEX IF NOT EXISTS ix_printer_cartridges_cartridge
    ON printer_cartridges(cartridge_id);

-- 14c. Справочник моделей техники ----------------------------------------
-- Модель уникальна среди активных записей. Тип определяет раздел техники,
-- к которому относится модель. Дата гарантии вычисляется как дата
-- производства плюс срок гарантии в месяцах.
CREATE TABLE IF NOT EXISTS device_models (
    model_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    model          TEXT NOT NULL,
    device_type    TEXT NOT NULL
                   CHECK (device_type IN ('pc','laptop','printer','monitor','phone')),
    diagonal       REAL,
    cpu            TEXT,
    disk_gb        INTEGER,
    manufacture_date TEXT,
    warranty_months INTEGER NOT NULL DEFAULT 12,
    comment        TEXT,
    created_at     TEXT NOT NULL DEFAULT '',
    created_by     TEXT,
    deleted        INTEGER NOT NULL DEFAULT 0,
    CHECK (diagonal IS NULL OR diagonal > 0),
    CHECK (disk_gb IS NULL OR disk_gb > 0),
    CHECK (warranty_months IS NULL OR warranty_months >= 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_device_models_active
    ON device_models(model) WHERE deleted = 0;
CREATE INDEX IF NOT EXISTS ix_device_models_type
    ON device_models(device_type, deleted);

-- 14d. Совместимые картриджи модели принтера ------------------------------
CREATE TABLE IF NOT EXISTS device_model_cartridges (
    model_id      INTEGER NOT NULL,
    cartridge_id  INTEGER NOT NULL,
    created_at    TEXT NOT NULL DEFAULT '',
    created_by    TEXT,
    PRIMARY KEY (model_id, cartridge_id)
);
CREATE INDEX IF NOT EXISTS ix_device_model_cartridges_cartridge
    ON device_model_cartridges(cartridge_id);

-- 15. Инвентаризация -----------------------------------------------------
-- Сессия — одна проверка (кабинет, кабинет и этаж или вся база). Отметка
-- проверки говорит, что устройство нашли на месте, не нашли или нашли
-- лишнее. Проверка не меняет реквизиты: она только фиксирует факт.
CREATE TABLE IF NOT EXISTS inventory_sessions (
    session_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT NOT NULL,
    scope         TEXT,
    started_at    TEXT NOT NULL,
    closed_at     TEXT,
    created_by    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS inventory_checks_data (
    check_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id     INTEGER NOT NULL,
    device_id      INTEGER NOT NULL,
    workplace_id   INTEGER,
    result         TEXT NOT NULL DEFAULT 'ok'
                   CHECK (result IN ('ok','missing','extra')),
    checked_at     TEXT NOT NULL,
    checked_by     TEXT NOT NULL DEFAULT '',
    comment        TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_inventory_check
    ON inventory_checks_data(session_id, device_id);
CREATE INDEX IF NOT EXISTS ix_inventory_checks_session
    ON inventory_checks_data(session_id, result);

-- 16. Кто сейчас работает с базой (сетевой режим) ------------------------
CREATE TABLE IF NOT EXISTS app_sessions (
    session_id  TEXT PRIMARY KEY,
    user_login  TEXT NOT NULL,
    host_name   TEXT NOT NULL DEFAULT '',
    started_at  TEXT NOT NULL,
    heartbeat   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_app_sessions_heartbeat
    ON app_sessions(heartbeat DESC);

-- 17. Версия схемы --------------------------------------------------------
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL, app_version TEXT);

-- 17a. Память фильтров ---------------------------------------------------
-- Последние условия поиска: раздел плюс логин. Кнопка «Сбросить» стирает.
CREATE TABLE IF NOT EXISTS filter_state (
    entity      TEXT NOT NULL,
    login       TEXT NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (entity, login)
);

-- 17c. Сохранённые условия поиска ----------------------------------------
-- Именованные наборы условий привязаны к логину: у каждого пользователя свои.
CREATE TABLE IF NOT EXISTS saved_filters (
    filter_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    entity      TEXT NOT NULL,
    login       TEXT NOT NULL,
    name        TEXT NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (entity, login, name)
);
CREATE INDEX IF NOT EXISTS ix_saved_filters_owner
    ON saved_filters(entity, login);

-- ============================================================
-- 18. Нормализованный слой атрибутов
--     Одна таблица на атрибут, общая для всех типов сущностей.
--     SCD Type 2: valid_to IS NULL => актуальная версия.
-- ============================================================

-- 17b. Безопасность: сеансы веб-версии, журнал входов и событий -------
-- Сеанс хранится на сервере: его можно отозвать, он истекает по
-- бездействию и по абсолютному сроку. Cookie содержит только номер.
CREATE TABLE IF NOT EXISTS web_sessions (
    session_id  TEXT PRIMARY KEY,
    login       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    address     TEXT,
    user_agent  TEXT,
    csrf_token  TEXT NOT NULL DEFAULT '',
    revoked     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_web_sessions_login
    ON web_sessions(login);
CREATE INDEX IF NOT EXISTS ix_web_sessions_expires
    ON web_sessions(expires_at);

-- Попытки входа: перебор виден и ограничивается по времени.
CREATE TABLE IF NOT EXISTS login_attempts (
    attempt_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    login        TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    address      TEXT,
    result       TEXT NOT NULL,
    reason       TEXT
);
CREATE INDEX IF NOT EXISTS ix_login_attempts_login
    ON login_attempts(login, attempted_at DESC);

-- События учётных записей: только добавление строк.
CREATE TABLE IF NOT EXISTS auth_events (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    event_type  TEXT NOT NULL,
    actor       TEXT,
    target      TEXT,
    address     TEXT,
    details     TEXT
);
CREATE INDEX IF NOT EXISTS ix_auth_events_time
    ON auth_events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_auth_events_target
    ON auth_events(target, occurred_at DESC);

-- История паролей: запрет повтора последних трёх.
CREATE TABLE IF NOT EXISTS password_history (
    history_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    algorithm     TEXT NOT NULL DEFAULT 'pbkdf2_sha256',
    iterations    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_password_history_login
    ON password_history(login, created_at DESC);

CREATE TABLE IF NOT EXISTS entity_types (
    code  TEXT PRIMARY KEY,
    title TEXT NOT NULL
);
INSERT OR IGNORE INTO entity_types(code, title) VALUES
    ('pc',        'ПК'),
    ('laptop',    'Ноутбук'),
    ('printer',   'Принтер'),
    ('monitor',   'Монитор'),
    ('phone',     'Телефон'),
    ('user',      'Пользователь'),
    ('workplace', 'Рабочее место');

-- Применимость статусов к типам сущностей.
CREATE TABLE IF NOT EXISTS status_applies (
    status_id   INTEGER NOT NULL REFERENCES statuses(status_id) ON DELETE CASCADE,
    entity_type TEXT    NOT NULL REFERENCES entity_types(code),
    PRIMARY KEY (status_id, entity_type)
);
CREATE INDEX IF NOT EXISTS ix_status_applies_entity
    ON status_applies(entity_type);

CREATE TABLE IF NOT EXISTS attr_model (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_model_current_value
    ON attr_model(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_model_valid
    ON attr_model(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_inv_no (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_inv_no_current_value
    ON attr_inv_no(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_inv_no_valid
    ON attr_inv_no(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_serial (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_serial_current_value
    ON attr_serial(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_serial_valid
    ON attr_serial(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_barcode (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_barcode_current_value
    ON attr_barcode(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_barcode_valid
    ON attr_barcode(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_ip (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_ip_current_value
    ON attr_ip(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_ip_valid
    ON attr_ip(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_mac (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_mac_current_value
    ON attr_mac(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_mac_valid
    ON attr_mac(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_hostname (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_hostname_current_value
    ON attr_hostname(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_hostname_valid
    ON attr_hostname(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_imei (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_imei_current_value
    ON attr_imei(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_imei_valid
    ON attr_imei(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_phone_number (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_phone_number_current_value
    ON attr_phone_number(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_phone_number_valid
    ON attr_phone_number(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_login (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_login_current_value
    ON attr_login(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_login_valid
    ON attr_login(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_fio (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_fio_current_value
    ON attr_fio(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_fio_valid
    ON attr_fio(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_email (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_email_current_value
    ON attr_email(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_email_valid
    ON attr_email(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_workplace_code (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_workplace_code_current_value
    ON attr_workplace_code(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_workplace_code_valid
    ON attr_workplace_code(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_workplace_name (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_workplace_name_current_value
    ON attr_workplace_name(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_workplace_name_valid
    ON attr_workplace_name(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS attr_room (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attr_room_current_value
    ON attr_room(value_text) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_attr_room_valid
    ON attr_room(valid_from, valid_to);

-- Применимость значений атрибутов к типам сущностей.
CREATE TABLE IF NOT EXISTS attr_applies (
    attr_table  TEXT    NOT NULL,              -- 'attr_model'
    attr_id     INTEGER NOT NULL,              -- attr_model.id
    entity_type TEXT    NOT NULL REFERENCES entity_types(code),
    PRIMARY KEY (attr_table, attr_id, entity_type)
);
CREATE INDEX IF NOT EXISTS ix_attr_applies_entity
    ON attr_applies(entity_type, attr_table);
CREATE INDEX IF NOT EXISTS ix_attr_applies_attr
    ON attr_applies(attr_table, attr_id);

-- Реестр атрибутов (UI / валидация). Применимость — в attr_applies.
CREATE TABLE IF NOT EXISTS attr_registry (
    attr_table   TEXT NOT NULL,
    entity_type  TEXT NOT NULL REFERENCES entity_types(code),
    column_name  TEXT NOT NULL,
    title        TEXT NOT NULL,
    data_type    TEXT NOT NULL,
    is_required  INTEGER NOT NULL DEFAULT 0,
    validator    TEXT,
    sort_order   INTEGER NOT NULL DEFAULT 100,
    PRIMARY KEY (attr_table, entity_type)
);

-- 15. Граф связей между КЕ (CIRELATIONSHIPM1) -----------------------------
CREATE TABLE IF NOT EXISTS ci_relation_types (
    relation_type_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code             TEXT NOT NULL UNIQUE,
    name             TEXT NOT NULL,
    reverse_name     TEXT NOT NULL,
    deleted          INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO ci_relation_types(code, name, reverse_name) VALUES
    ('connected_to', 'Подключено к',  'Связано с'),
    ('powered_by',   'Питается от',  'Питает'),
    ('mounted_in',   'Установлено в', 'Содержит'),
    ('depends_on',   'Зависит от',    'От чего зависит');

CREATE TABLE IF NOT EXISTS ci_relationships_data (
    row_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    relation_id      INTEGER NOT NULL,
    parent_device_id INTEGER NOT NULL,
    child_device_id  INTEGER NOT NULL,
    relation_type_id INTEGER NOT NULL,
    comment          TEXT,
    created_by       TEXT NOT NULL,
    valid_from       TEXT NOT NULL,
    valid_to         TEXT,
    CHECK (parent_device_id <> child_device_id),
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ci_rel_active
    ON ci_relationships_data(relation_id) WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_ci_rel_pair_active
    ON ci_relationships_data(parent_device_id, child_device_id, relation_type_id)
    WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_ci_rel_parent
    ON ci_relationships_data(parent_device_id, valid_to);
CREATE INDEX IF NOT EXISTS ix_ci_rel_child
    ON ci_relationships_data(child_device_id, valid_to);

-- 16. Иерархия подразделений и локаций (DEPTM1 / LOCATIONM1) ---------------
CREATE TABLE IF NOT EXISTS departments (
    department_id INTEGER PRIMARY KEY,
    parent_id     INTEGER,
    code          TEXT NOT NULL,
    name          TEXT NOT NULL,
    deleted       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_departments_parent ON departments(parent_id);

CREATE TABLE IF NOT EXISTS locations (
    location_id   INTEGER PRIMARY KEY,
    parent_id     INTEGER,
    location_type TEXT NOT NULL DEFAULT 'room',
    name          TEXT NOT NULL,
    deleted       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_locations_parent ON locations(parent_id);

-- 17. ITSM-контур: Interactions / Incidents / Changes ----------------------
CREATE TABLE IF NOT EXISTS assignment_groups (
    group_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL,
    description         TEXT,
    support_line        TEXT NOT NULL DEFAULT '',
    default_sla_rule_id INTEGER,
    deleted             INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS assignment_group_members (
    group_id    INTEGER NOT NULL,
    app_user_id INTEGER NOT NULL,
    is_lead     INTEGER NOT NULL DEFAULT 0,
    UNIQUE (group_id, app_user_id)
);
CREATE TABLE IF NOT EXISTS sla_rules (
    rule_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_type        TEXT NOT NULL,
    priority           TEXT NOT NULL,
    response_minutes   INTEGER NOT NULL,
    resolution_minutes INTEGER NOT NULL,
    active             INTEGER NOT NULL DEFAULT 1,
    description        TEXT NOT NULL DEFAULT '',
    UNIQUE (ticket_type, priority)
);
-- Стартовая запись без нового поля description: старые БД ещё не имеют
-- этой колонки, её добавляет миграция v31 вместе с описаниями.
INSERT OR IGNORE INTO sla_rules
    (ticket_type, priority, response_minutes, resolution_minutes, active) VALUES
    ('incident',    'critical', 240, 240,  1),
    ('incident',    'high',     240, 480,  1),
    ('incident',    'medium',   480, 1440, 1),
    ('incident',    'low',      1440, 2880, 1),
    ('interaction', 'critical', 120, 480,  1),
    ('interaction', 'high',     120, 480,  1),
    ('interaction', 'medium',   120, 480,  1),
    ('interaction', 'low',      240, 480,  1),
    ('change',      'critical', 240, 4320, 1),
    ('change',      'high',     240, 4320, 1),
    ('change',      'medium',   240, 4320, 1),
    ('change',      'low',      480, 4320, 1);

CREATE TABLE IF NOT EXISTS ticket_counters (
    ticket_type TEXT PRIMARY KEY,
    last_number INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tickets_data (
    row_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id           INTEGER NOT NULL,
    ticket_number       TEXT NOT NULL,
    ticket_type         TEXT NOT NULL
                        CHECK (ticket_type IN ('interaction','incident','change')),
    title               TEXT NOT NULL,
    description         TEXT,
    status              TEXT NOT NULL DEFAULT 'new',
    priority            TEXT NOT NULL DEFAULT 'medium',
    requester_user_id   INTEGER,
    assignment_group_id INTEGER,
    cartridge_id        INTEGER,
    assignee_app_user_id INTEGER,
    parent_ticket_id    INTEGER,
    sla_due_at          TEXT,
    sla_paused_at       TEXT,
    resolution_summary  TEXT,
    change_risk         TEXT,
    rollback_plan       TEXT,
    created_by          TEXT NOT NULL,
    valid_from          TEXT NOT NULL,
    valid_to            TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tickets_number_active
    ON tickets_data(ticket_number) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_tickets_type
    ON tickets_data(ticket_type, valid_to);
CREATE INDEX IF NOT EXISTS ix_tickets_parent
    ON tickets_data(parent_ticket_id, valid_to);

CREATE TABLE IF NOT EXISTS ticket_devices_data (
    row_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id  INTEGER NOT NULL,
    device_id  INTEGER NOT NULL,
    valid_from TEXT NOT NULL,
    valid_to   TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ticket_devices_active
    ON ticket_devices_data(ticket_id, device_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_ticket_devices_device
    ON ticket_devices_data(device_id, valid_to);

CREATE TABLE IF NOT EXISTS ticket_activities (
    activity_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id     INTEGER NOT NULL,
    activity_type TEXT NOT NULL,
    author_login  TEXT NOT NULL,
    message       TEXT,
    created_at    TEXT NOT NULL,
    is_public     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_ticket_activities_ticket
    ON ticket_activities(ticket_id, created_at);

-- 18. Портал заявителя ----------------------------------------------------
CREATE TABLE IF NOT EXISTS service_catalog_items (
    item_id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    code                      TEXT NOT NULL UNIQUE,
    name                      TEXT NOT NULL,
    category                  TEXT,
    description               TEXT,
    assignment_group_id       INTEGER,
    priority                  TEXT NOT NULL DEFAULT 'medium',
    auto_escalate_to_incident INTEGER NOT NULL DEFAULT 0,
    active                    INTEGER NOT NULL DEFAULT 1
);
INSERT OR IGNORE INTO service_catalog_items
    (code, name, category, description, priority, auto_escalate_to_incident, active)
    VALUES
    ('request', 'Заявка на обслуживание', 'Общие',
     'Вопрос или заявка на работу с техникой', 'medium', 0, 1),
    ('incident', 'Не работает техника', 'Инциденты',
     'Оборудование или программа не работают', 'high', 1, 1);

-- Акты приёма-передачи оборудования
CREATE TABLE IF NOT EXISTS device_acts (
    act_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   INTEGER NOT NULL,
    act_type    TEXT NOT NULL CHECK (act_type IN ('issue', 'return')),
    act_no      TEXT NOT NULL,
    act_date    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    created_by  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_device_acts_device ON device_acts(device_id, act_type, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_device_acts_no ON device_acts(act_no);

CREATE TABLE IF NOT EXISTS act_sequence (
    year         INTEGER PRIMARY KEY,
    last_number  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS workplace_users (
    workplace_code TEXT NOT NULL,
    user_id        INTEGER NOT NULL,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (workplace_code, user_id)
);
CREATE INDEX IF NOT EXISTS ix_workplace_users_code ON workplace_users(workplace_code);
CREATE INDEX IF NOT EXISTS ix_workplace_users_user ON workplace_users(user_id);
