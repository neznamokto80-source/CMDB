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
-- Значения, которые пользователь добавил кнопкой «…» в форме. Нужны, чтобы
-- значение было в списке, даже когда ни одна запись его ещё не использует.
CREATE TABLE IF NOT EXISTS attribute_values (
    value_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    entity        TEXT NOT NULL,
    field         TEXT NOT NULL,
    value         TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_attribute_values
    ON attribute_values(entity, field, value);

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

-- 18. Нормализованный слой атрибутов ---------------------------------------
-- Таблицы attr_<код> (attr_model, attr_serial, attr_barcode, attr_ip,
-- attr_room…), применимость значений attr_applies, применимость статусов
-- status_applies и реестр полей attr_registry создаёт модуль db/attrs.py.
-- Причина: DDL повторяется для 15 атрибутов, и один источник текста не даёт
-- схеме разойтись с миграцией v10. Модуль вызывается при каждом запуске:
-- он создаёт таблицы и дописывает значения из записей.
