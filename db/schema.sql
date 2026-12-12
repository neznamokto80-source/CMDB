-- Схема БД CMDB версии 2: SCD Type 2 для всех сущностей.
-- Каждая строка версионной таблицы — версия, действовавшая в интервале
-- [valid_from, valid_to). valid_to IS NULL — актуальная версия.
-- Частичные UNIQUE-индексы гарантируют ровно одну актуальную версию
-- на бизнес-ключ. Физических DELETE нет: удаление = закрытие интервала.
--
-- Версия 2 добавила: справочник пользователей, ноутбуки, телефоны,
-- версионную выдачу техники пользователям (user_equipment) и разрешила
-- несколько устройств одного типа на одном рабочем месте.

-- 1. Рабочие места ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS workplaces (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT NOT NULL,
    location      TEXT,
    user_login    TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_workplaces_current
    ON workplaces(code) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_workplaces_history
    ON workplaces(code, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_workplaces_valid_to
    ON workplaces(code, valid_to);

-- 2. Пользователи (справочник) --------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT NOT NULL,
    fio           TEXT,
    position      TEXT,
    department    TEXT,
    phone         TEXT,
    email         TEXT,
    cabinet       TEXT,
    ke            TEXT,
    profile_url   TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_users_current
    ON users(login) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_users_history
    ON users(login, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_users_valid_to
    ON users(login, valid_to);

-- 3. Компьютеры -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS computers (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_no  TEXT NOT NULL,
    model         TEXT,
    cpu           TEXT,
    ram_gb        INTEGER,
    disk_gb       INTEGER,
    os            TEXT,
    ip            TEXT,
    serial_no     TEXT,
    owner         TEXT,
    name          TEXT,
    cabinet       TEXT,
    profile_url   TEXT,
    manufacture_date TEXT,
    inventory_date   TEXT,
    ke            TEXT,
    decommissioned_on TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (ram_gb IS NULL OR ram_gb > 0),
    CHECK (disk_gb IS NULL OR disk_gb > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_computers_current
    ON computers(inventory_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_computers_history
    ON computers(inventory_no, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_computers_valid_to
    ON computers(inventory_no, valid_to);

-- 4. Ноутбуки -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS laptops (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_no  TEXT NOT NULL,
    model         TEXT,
    cpu           TEXT,
    ram_gb        INTEGER,
    disk_gb       INTEGER,
    os            TEXT,
    ip            TEXT,
    serial_no     TEXT,
    owner         TEXT,
    name          TEXT,
    cabinet       TEXT,
    profile_url   TEXT,
    manufacture_date TEXT,
    inventory_date   TEXT,
    ke            TEXT,
    decommissioned_on TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (ram_gb IS NULL OR ram_gb > 0),
    CHECK (disk_gb IS NULL OR disk_gb > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_laptops_current
    ON laptops(inventory_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_laptops_history
    ON laptops(inventory_no, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_laptops_valid_to
    ON laptops(inventory_no, valid_to);

-- 5. Принтеры -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS printers (
    row_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_no    TEXT NOT NULL,
    name            TEXT,
    model           TEXT,
    host_name       TEXT,
    manufacture_date TEXT,
    location        TEXT,
    cabinet         TEXT,
    ip              TEXT,
    web_url         TEXT,
    serial_no       TEXT,
    page_count      INTEGER,
    inventory_date  TEXT,
    cartridge_model TEXT,
    decommissioned_on TEXT,
    status          TEXT NOT NULL DEFAULT 'active',
    valid_from      TEXT NOT NULL,
    valid_to        TEXT,
    created_by      TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_printers_current
    ON printers(inventory_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_printers_history
    ON printers(inventory_no, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_printers_valid_to
    ON printers(inventory_no, valid_to);

-- 6. Мониторы -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS monitors (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_no  TEXT NOT NULL,
    name          TEXT,
    model         TEXT,
    diagonal      REAL,
    cabinet       TEXT,
    manufacture_date TEXT,
    owner         TEXT,
    serial_no     TEXT,
    ke            TEXT,
    decommissioned_on TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (diagonal IS NULL OR diagonal > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_monitors_current
    ON monitors(inventory_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_monitors_history
    ON monitors(inventory_no, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_monitors_valid_to
    ON monitors(inventory_no, valid_to);

-- 7. Телефоны -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS phones (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_no  TEXT NOT NULL,
    model         TEXT,
    phone_number  TEXT,
    imei          TEXT,
    serial_no     TEXT,
    cabinet       TEXT,
    decommissioned_on TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_phones_current
    ON phones(inventory_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_phones_history
    ON phones(inventory_no, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_phones_valid_to
    ON phones(inventory_no, valid_to);

-- 8. Размещение техники на РМ (версионная связь) --------------------------
CREATE TABLE IF NOT EXISTS workplace_equipment (
    row_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    workplace_code  TEXT NOT NULL,
    equipment_type  TEXT NOT NULL
                    CHECK (equipment_type IN ('pc','laptop','printer','monitor','phone')),
    equipment_no    TEXT NOT NULL,
    valid_from      TEXT NOT NULL,
    valid_to        TEXT,
    comment         TEXT,
    created_by      TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
-- Одна и та же пара «РМ — устройство» не дублируется; устройств одного типа
-- на РМ может быть несколько (два монитора, принтер и МФУ и т.п.).
CREATE UNIQUE INDEX IF NOT EXISTS ux_wp_equipment_pair
    ON workplace_equipment(workplace_code, equipment_type, equipment_no)
    WHERE valid_to IS NULL;
-- Устройство стоит на одном рабочем месте (сетевой принтер обслуживает
-- нескольких пользователей — это отдельная связь в user_equipment).
CREATE UNIQUE INDEX IF NOT EXISTS ux_equipment_active_owner
    ON workplace_equipment(equipment_type, equipment_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_wp_equipment_history
    ON workplace_equipment(workplace_code, equipment_type, valid_from DESC);
CREATE INDEX IF NOT EXISTS ix_wp_equipment_device
    ON workplace_equipment(equipment_type, equipment_no, valid_from DESC);

-- 9. Выдача техники пользователям (версионная связь, много-ко-многим) ------
CREATE TABLE IF NOT EXISTS user_equipment (
    row_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_login      TEXT NOT NULL,
    equipment_type  TEXT NOT NULL
                    CHECK (equipment_type IN ('pc','laptop','printer','monitor','phone')),
    equipment_no    TEXT NOT NULL,
    relation        TEXT NOT NULL DEFAULT 'owner',  -- owner | shared | responsible
    valid_from      TEXT NOT NULL,
    valid_to        TEXT,
    comment         TEXT,
    created_by      TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
-- Повторная выдача той же техники тому же пользователю запрещена.
CREATE UNIQUE INDEX IF NOT EXISTS ux_user_equipment_pair
    ON user_equipment(user_login, equipment_type, equipment_no)
    WHERE valid_to IS NULL;
-- У устройства может быть несколько пользователей (сетевой принтер),
-- поэтому уникальности по устройству здесь нет — только индекс.
CREATE INDEX IF NOT EXISTS ix_user_equipment_device
    ON user_equipment(equipment_type, equipment_no) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_user_equipment_history
    ON user_equipment(user_login, equipment_type, valid_from DESC);

-- 10. Журнал действий (не источник истории) -------------------------------
CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name   TEXT NOT NULL,
    business_key TEXT NOT NULL,
    action       TEXT NOT NULL,   -- CREATE | UPDATE | DELETE | ATTACH | DETACH
    changed_at   TEXT NOT NULL,
    changed_by   TEXT NOT NULL,
    details      TEXT             -- JSON: {поле: [было, стало]}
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
CREATE TABLE IF NOT EXISTS equipment_kit (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_type   TEXT NOT NULL
                  CHECK (device_type IN ('pc','laptop','printer','monitor','phone')),
    device_no     TEXT NOT NULL,
    part_type     TEXT NOT NULL
                  CHECK (part_type IN ('pc','laptop','printer','monitor','phone')),
    part_no       TEXT NOT NULL,
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_kit_part
    ON equipment_kit(part_type, part_no) WHERE valid_to IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_kit_pair
    ON equipment_kit(device_type, device_no, part_type, part_no)
    WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_kit_device
    ON equipment_kit(device_type, device_no, valid_from DESC);

-- 14. Журнал обслуживания техники ---------------------------------------
-- Ремонт, замена расходников, проверка: что сделали, когда, кем и за сколько.
-- Это не версионная таблица: записи журнала не переписываются.
CREATE TABLE IF NOT EXISTS service_jobs (
    job_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_type   TEXT NOT NULL
                  CHECK (device_type IN ('pc','laptop','printer','monitor','phone')),
    device_no     TEXT NOT NULL,
    job_date      TEXT NOT NULL,
    kind          TEXT NOT NULL DEFAULT 'repair',
    description   TEXT,
    cost          REAL,
    performed_by  TEXT,
    created_at    TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_service_jobs_device
    ON service_jobs(device_type, device_no, job_date DESC);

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

CREATE TABLE IF NOT EXISTS inventory_checks (
    check_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id     INTEGER NOT NULL,
    equipment_type TEXT NOT NULL
                   CHECK (equipment_type IN ('pc','laptop','printer','monitor','phone')),
    equipment_no   TEXT NOT NULL,
    workplace_code TEXT,
    result         TEXT NOT NULL DEFAULT 'ok'
                   CHECK (result IN ('ok','missing','extra')),
    checked_at     TEXT NOT NULL,
    checked_by     TEXT NOT NULL DEFAULT '',
    comment        TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_inventory_check
    ON inventory_checks(session_id, equipment_type, equipment_no);
CREATE INDEX IF NOT EXISTS ix_inventory_checks_session
    ON inventory_checks(session_id, result);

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
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

-- ============================================================
-- 18. Нормализованный слой атрибутов
--     Одна таблица на атрибут, общая для всех типов сущностей.
--     SCD Type 2: valid_to IS NULL => актуальная версия.
-- ============================================================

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

INSERT OR IGNORE INTO attr_registry(attr_table, entity_type, column_name, title, data_type, is_required, validator, sort_order) VALUES
    ('attr_inv_no',        'pc',        'inv_no_attr_id',   'Инв. номер',   'text',  1, 'inv_no',  10),
    ('attr_serial',        'pc',        'serial_attr_id',   'Серийный',     'text',  1, 'serial',  20),
    ('attr_model',         'pc',        'model_attr_id',    'Модель',       'text',  1, NULL,      30),
    ('attr_barcode',       'pc',        'barcode_attr_id',  'Штрихкод',     'text',  0, NULL,      40),
    ('attr_ip',            'pc',        'ip_attr_id',       'IP',           'ip',    0, 'ip',      50),
    ('attr_mac',           'pc',        'mac_attr_id',      'MAC',          'mac',   0, 'mac',     60),
    ('attr_hostname',      'pc',        'hostname_attr_id', 'Hostname',     'text',  0, NULL,      70),

    ('attr_inv_no',        'laptop',    'inv_no_attr_id',   'Инв. номер',   'text',  1, 'inv_no',  10),
    ('attr_serial',        'laptop',    'serial_attr_id',   'Серийный',     'text',  1, 'serial',  20),
    ('attr_model',         'laptop',    'model_attr_id',    'Модель',       'text',  1, NULL,      30),
    ('attr_barcode',       'laptop',    'barcode_attr_id',  'Штрихкод',     'text',  0, NULL,      40),
    ('attr_ip',            'laptop',    'ip_attr_id',       'IP',           'ip',    0, 'ip',      50),
    ('attr_mac',           'laptop',    'mac_attr_id',      'MAC',          'mac',   0, 'mac',     60),
    ('attr_hostname',      'laptop',    'hostname_attr_id', 'Hostname',     'text',  0, NULL,      70),

    ('attr_inv_no',        'printer',   'inv_no_attr_id',   'Инв. номер',   'text',  1, 'inv_no',  10),
    ('attr_serial',        'printer',   'serial_attr_id',   'Серийный',     'text',  1, 'serial',  20),
    ('attr_model',         'printer',   'model_attr_id',    'Модель',       'text',  1, NULL,      30),
    ('attr_barcode',       'printer',   'barcode_attr_id',  'Штрихкод',     'text',  0, NULL,      40),
    ('attr_ip',            'printer',   'ip_attr_id',       'IP',           'ip',    0, 'ip',      50),
    ('attr_mac',           'printer',   'mac_attr_id',      'MAC',          'mac',   0, 'mac',     60),

    ('attr_inv_no',        'monitor',   'inv_no_attr_id',   'Инв. номер',   'text',  1, 'inv_no',  10),
    ('attr_serial',        'monitor',   'serial_attr_id',   'Серийный',     'text',  1, 'serial',  20),
    ('attr_model',         'monitor',   'model_attr_id',    'Модель',       'text',  1, NULL,      30),
    ('attr_barcode',       'monitor',   'barcode_attr_id',  'Штрихкод',     'text',  0, NULL,      40),

    ('attr_serial',        'phone',     'serial_attr_id',   'Серийный',     'text',  0, 'serial',  10),
    ('attr_model',         'phone',     'model_attr_id',    'Модель',       'text',  1, NULL,      20),
    ('attr_imei',          'phone',     'imei_attr_id',     'IMEI',         'imei',  1, 'imei',    30),
    ('attr_phone_number',  'phone',     'phone_attr_id',    'Номер',        'phone', 0, 'phone',   40),

    ('attr_login',         'user',      'login_attr_id',    'Логин',        'text',  1, 'login',   10),
    ('attr_fio',           'user',      'fio_attr_id',      'ФИО',          'text',  1, NULL,      20),
    ('attr_email',         'user',      'email_attr_id',    'Email',        'email', 0, 'email',   30),
    ('attr_phone_number',  'user',      'phone_attr_id',    'Телефон',      'phone', 0, 'phone',   40),

    ('attr_workplace_code','workplace', 'code_attr_id',     'Код',          'text',  1, 'wp_code', 10),
    ('attr_workplace_name','workplace', 'name_attr_id',     'Наименование', 'text',  1, NULL,      20),
    ('attr_room',          'workplace', 'room_attr_id',     'Помещение',    'text',  0, NULL,      30);
