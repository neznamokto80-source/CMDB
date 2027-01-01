-- Полная схема CMDB для внешних СУБД.
-- Сгенерировано tools/make_external_schema.py (схема v39).
-- Не правьте вручную: пересоберите скриптом.

CREATE TABLE workplaces_data (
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

CREATE TABLE users_data (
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

CREATE TABLE devices_data (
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

CREATE TABLE workplace_equipment_data (
    row_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    workplace_id    INTEGER NOT NULL,
    device_id       INTEGER NOT NULL,
    valid_from      TEXT NOT NULL,
    valid_to        TEXT,
    comment         TEXT,
    created_by      TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE TABLE user_equipment_data (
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

CREATE TABLE audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name   TEXT NOT NULL,
    business_key TEXT NOT NULL,
    action       TEXT NOT NULL,   -- CREATE | UPDATE | DELETE | ATTACH | DETACH
    changed_at   TEXT NOT NULL,
    changed_by   TEXT NOT NULL,
    details      TEXT,            -- JSON: {поле: [было, стало]}
    device_id    INTEGER          -- ID техники для быстрого фильтра
);

CREATE TABLE statuses (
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

CREATE TABLE equipment_kit_data (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id     INTEGER NOT NULL,
    part_id       INTEGER NOT NULL,
    comment       TEXT,
    valid_from    TEXT NOT NULL,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE TABLE service_jobs_data (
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

CREATE TABLE printer_cartridges (
    link_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id     INTEGER NOT NULL,
    cartridge_id  INTEGER NOT NULL,
    created_at    TEXT NOT NULL DEFAULT '',
    created_by    TEXT,
    UNIQUE (device_id, cartridge_id)
);

CREATE TABLE device_models (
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

CREATE TABLE device_model_cartridges (
    model_id      INTEGER NOT NULL,
    cartridge_id  INTEGER NOT NULL,
    created_at    TEXT NOT NULL DEFAULT '',
    created_by    TEXT,
    PRIMARY KEY (model_id, cartridge_id)
);

CREATE TABLE inventory_sessions (
    session_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT NOT NULL,
    scope         TEXT,
    started_at    TEXT NOT NULL,
    closed_at     TEXT,
    created_by    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE inventory_checks_data (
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

CREATE TABLE app_sessions (
    session_id  TEXT PRIMARY KEY,
    user_login  TEXT NOT NULL,
    host_name   TEXT NOT NULL DEFAULT '',
    started_at  TEXT NOT NULL,
    heartbeat   TEXT NOT NULL
);

CREATE TABLE schema_version (version INTEGER NOT NULL, app_version TEXT);

CREATE TABLE filter_state (
    entity      TEXT NOT NULL,
    login       TEXT NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (entity, login)
);

CREATE TABLE saved_filters (
    filter_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    entity      TEXT NOT NULL,
    login       TEXT NOT NULL,
    name        TEXT NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (entity, login, name)
);

CREATE TABLE web_sessions (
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

CREATE TABLE login_attempts (
    attempt_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    login        TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    address      TEXT,
    result       TEXT NOT NULL,
    reason       TEXT
);

CREATE TABLE auth_events (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    event_type  TEXT NOT NULL,
    actor       TEXT,
    target      TEXT,
    address     TEXT,
    details     TEXT
);

CREATE TABLE password_history (
    history_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    algorithm     TEXT NOT NULL DEFAULT 'pbkdf2_sha256',
    iterations    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);

CREATE TABLE entity_types (
    code  TEXT PRIMARY KEY,
    title TEXT NOT NULL
);

CREATE TABLE status_applies (
    status_id   INTEGER NOT NULL REFERENCES statuses(status_id) ON DELETE CASCADE,
    entity_type TEXT    NOT NULL REFERENCES entity_types(code),
    PRIMARY KEY (status_id, entity_type)
);

CREATE TABLE attr_model (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_inv_no (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_serial (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_barcode (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_ip (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_mac (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_hostname (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_imei (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_phone_number (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_login (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_fio (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_email (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_workplace_code (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_workplace_name (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_room (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT, manufacturer TEXT, operator TEXT, ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_applies (
    attr_table  TEXT    NOT NULL,              -- 'attr_model'
    attr_id     INTEGER NOT NULL,              -- attr_model.id
    entity_type TEXT    NOT NULL REFERENCES entity_types(code),
    PRIMARY KEY (attr_table, attr_id, entity_type)
);

CREATE TABLE attr_registry (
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

CREATE TABLE ci_relation_types (
    relation_type_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code             TEXT NOT NULL UNIQUE,
    name             TEXT NOT NULL,
    reverse_name     TEXT NOT NULL,
    deleted          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE ci_relationships_data (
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

CREATE TABLE departments (
    department_id INTEGER PRIMARY KEY,
    parent_id     INTEGER,
    code          TEXT NOT NULL,
    name          TEXT NOT NULL,
    deleted       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE locations (
    location_id   INTEGER PRIMARY KEY,
    parent_id     INTEGER,
    location_type TEXT NOT NULL DEFAULT 'room',
    name          TEXT NOT NULL,
    deleted       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE assignment_groups (
    group_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL,
    description         TEXT,
    support_line        TEXT NOT NULL DEFAULT '',
    default_sla_rule_id INTEGER,
    deleted             INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE assignment_group_members (
    group_id    INTEGER NOT NULL,
    app_user_id INTEGER NOT NULL,
    is_lead     INTEGER NOT NULL DEFAULT 0,
    UNIQUE (group_id, app_user_id)
);

CREATE TABLE sla_rules (
    rule_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_type        TEXT NOT NULL,
    priority           TEXT NOT NULL,
    response_minutes   INTEGER NOT NULL,
    resolution_minutes INTEGER NOT NULL,
    active             INTEGER NOT NULL DEFAULT 1,
    description        TEXT NOT NULL DEFAULT '',
    UNIQUE (ticket_type, priority)
);

CREATE TABLE ticket_counters (
    ticket_type TEXT PRIMARY KEY,
    last_number INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE tickets_data (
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

CREATE TABLE ticket_devices_data (
    row_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id  INTEGER NOT NULL,
    device_id  INTEGER NOT NULL,
    valid_from TEXT NOT NULL,
    valid_to   TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE TABLE ticket_activities (
    activity_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id     INTEGER NOT NULL,
    activity_type TEXT NOT NULL,
    author_login  TEXT NOT NULL,
    message       TEXT,
    created_at    TEXT NOT NULL,
    is_public     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE service_catalog_items (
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

CREATE TABLE device_acts (
    act_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   INTEGER NOT NULL,
    act_type    TEXT NOT NULL CHECK (act_type IN ('issue', 'return')),
    act_no      TEXT NOT NULL,
    act_date    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    created_by  TEXT NOT NULL DEFAULT ''
);

CREATE TABLE act_sequence (
    year         INTEGER PRIMARY KEY,
    last_number  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE workplace_users (
    workplace_code TEXT NOT NULL,
    user_id        INTEGER NOT NULL,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (workplace_code, user_id)
);

CREATE TABLE attr_name (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_cpu (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_os (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_position (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_department (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_ke (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_profile_url (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_storage_place (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE attr_web_url (
    id          INTEGER PRIMARY KEY,
    value_text  TEXT NOT NULL,
    valid_from  TEXT NOT NULL,
    valid_to    TEXT,
    created_by  TEXT,
    comment     TEXT,
    manufacturer TEXT,
    operator     TEXT,
    ownership_type TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK (length(trim(value_text)) > 0)
);

CREATE TABLE schema_docs ( kind TEXT NOT NULL, object_name TEXT NOT NULL, column_name TEXT NOT NULL DEFAULT '', description TEXT NOT NULL, PRIMARY KEY (kind, object_name, column_name));

CREATE TABLE attachments (
    attachment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity        TEXT NOT NULL,
    entity_key    TEXT NOT NULL,
    file_name     TEXT NOT NULL,
    stored_name   TEXT NOT NULL UNIQUE,
    caption       TEXT,
    size          INTEGER,
    created_at    TEXT NOT NULL,
    created_by    TEXT
, av_status TEXT NOT NULL DEFAULT 'pending', av_checked_at TEXT, av_details TEXT);

CREATE TABLE software (
    software_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    vendor      TEXT,
    kind        TEXT,
    notes       TEXT,
    is_active   INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    created_by  TEXT,
    UNIQUE (name, vendor)
);

CREATE TABLE licenses (
    license_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    software_id   INTEGER NOT NULL
                  REFERENCES software(software_id) ON DELETE CASCADE,
    license_key   TEXT,
    seats         INTEGER NOT NULL DEFAULT 1
                  CHECK (seats >= 0),
    valid_until   TEXT,
    purchase_date TEXT,
    notes         TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    created_by    TEXT
, deleted INTEGER NOT NULL DEFAULT 0);

CREATE TABLE license_devices (
    license_device_id INTEGER PRIMARY KEY AUTOINCREMENT,
    license_id        INTEGER NOT NULL
                      REFERENCES licenses(license_id) ON DELETE CASCADE,
    device_type       TEXT NOT NULL
                      CHECK (device_type IN
                        ('pc','laptop','printer','monitor','phone')),
    inventory_no      TEXT NOT NULL,
    assigned_at       TEXT NOT NULL,
    created_by        TEXT,
    UNIQUE (license_id, device_type, inventory_no)
);

CREATE TABLE cartridges (
                cartridge_id  INTEGER PRIMARY KEY AUTOINCREMENT,
                model         TEXT NOT NULL,
                printer_model TEXT,
                comment       TEXT,
                created_at    TEXT NOT NULL DEFAULT '',
                created_by    TEXT,
                deleted       INTEGER NOT NULL DEFAULT 0
            );

CREATE TABLE "app_users" ( id INTEGER PRIMARY KEY AUTOINCREMENT, login TEXT NOT NULL UNIQUE, full_name TEXT, department TEXT, role TEXT NOT NULL DEFAULT 'viewer' CHECK (role IN ('admin','editor','viewer','requester')), password_hash TEXT NOT NULL, password_salt TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, last_login TEXT, must_change_password INTEGER NOT NULL DEFAULT 0, password_changed_at TEXT, failed_count INTEGER NOT NULL DEFAULT 0, locked_until TEXT, password_algo TEXT NOT NULL DEFAULT 'pbkdf2_sha256', password_iterations INTEGER NOT NULL DEFAULT 0, reset_keyword_hash TEXT, reset_keyword_salt TEXT, allow_admin_reset INTEGER NOT NULL DEFAULT 1, user_id INTEGER, totp_enabled INTEGER NOT NULL DEFAULT 0, totp_secret TEXT, totp_confirmed_at TEXT, totp_failed_count INTEGER NOT NULL DEFAULT 0, totp_locked_until TEXT);

CREATE TABLE user_recovery_codes (
            code_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            login      TEXT NOT NULL,
            code_hash  TEXT NOT NULL,
            used       INTEGER NOT NULL DEFAULT 0,
            used_at    TEXT,
            created_at TEXT NOT NULL DEFAULT ''
        );

INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order, comment, is_system, deleted, created_by) VALUES ('active', 'Активен', 'all', 10, NULL, 0, 0, '');
INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order, comment, is_system, deleted, created_by) VALUES ('repair', 'В ремонте', 'equipment', 20, NULL, 0, 0, '');
INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order, comment, is_system, deleted, created_by) VALUES ('storage', 'На складе', 'equipment', 30, NULL, 0, 0, '');
INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order, comment, is_system, deleted, created_by) VALUES ('written_off', 'Списан', 'equipment', 40, NULL, 0, 0, '');
INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order, comment, is_system, deleted, created_by) VALUES ('works', 'Работает', 'user', 50, NULL, 0, 0, '');
INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order, comment, is_system, deleted, created_by) VALUES ('fired', 'Уволен', 'user', 60, NULL, 0, 0, '');
INSERT OR IGNORE INTO statuses(code, label, applies_to, sort_order, comment, is_system, deleted, created_by) VALUES ('deleted', 'Удалён', 'all', 900, NULL, 1, 0, '');

INSERT OR IGNORE INTO entity_types(code, title) VALUES ('pc', 'ПК');
INSERT OR IGNORE INTO entity_types(code, title) VALUES ('laptop', 'Ноутбук');
INSERT OR IGNORE INTO entity_types(code, title) VALUES ('printer', 'Принтер');
INSERT OR IGNORE INTO entity_types(code, title) VALUES ('monitor', 'Монитор');
INSERT OR IGNORE INTO entity_types(code, title) VALUES ('phone', 'Телефон');
INSERT OR IGNORE INTO entity_types(code, title) VALUES ('user', 'Пользователь');
INSERT OR IGNORE INTO entity_types(code, title) VALUES ('workplace', 'Рабочее место');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('incident', 'critical', 240, 240, 1, 'Критический инцидент: полная недоступность сервиса или массовый сбой; реакция и решение 4 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('incident', 'high', 240, 480, 1, 'Высокий инцидент: важный сервис сильно нарушен; реакция 4 ч, решение 8 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('incident', 'medium', 480, 1440, 1, 'Средний инцидент: сбой у одного пользователя или некритичной функции; реакция 8 ч, решение 24 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('incident', 'low', 1440, 2880, 1, 'Низкий инцидент: неудобство без потери работы; реакция 24 ч, решение 48 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('interaction', 'critical', 120, 480, 1, 'Критическое обращение: срочная заявка с остановкой работы; реакция 2 ч, решение 8 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('interaction', 'high', 120, 480, 1, 'Высокое обращение: срочная заявка; реакция 2 ч, решение 8 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('interaction', 'medium', 120, 480, 1, 'Обычное обращение: плановая заявка или вопрос; реакция 2 ч, решение 8 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('interaction', 'low', 240, 480, 1, 'Низкое обращение: несрочный запрос; реакция 4 ч, решение 8 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('change', 'critical', 240, 4320, 1, 'Критическое изменение: аварийные работы с максимальным риском; согласование 4 ч, решение 72 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('change', 'high', 240, 4320, 1, 'Высокое изменение: работы с высоким риском; согласование 4 ч, решение 72 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('change', 'medium', 240, 4320, 1, 'Среднее изменение: плановые работы; согласование 4 ч, решение 72 ч.');
INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('change', 'low', 480, 4320, 1, 'Низкое изменение: безопасные работы; согласование 8 ч, решение 72 ч.');

INSERT OR IGNORE INTO ci_relation_types(code, name, reverse_name, deleted) VALUES ('connected_to', 'Подключено к', 'Связано с', 0);
INSERT OR IGNORE INTO ci_relation_types(code, name, reverse_name, deleted) VALUES ('powered_by', 'Питается от', 'Питает', 0);
INSERT OR IGNORE INTO ci_relation_types(code, name, reverse_name, deleted) VALUES ('mounted_in', 'Установлено в', 'Содержит', 0);
INSERT OR IGNORE INTO ci_relation_types(code, name, reverse_name, deleted) VALUES ('depends_on', 'Зависит от', 'От чего зависит', 0);

INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('request', 'Заявка на обслуживание', 'Общие', 'Вопрос или заявка на работу с техникой', NULL, 'medium', 0, 1);
INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('incident', 'Не работает техника', 'Инциденты', 'Оборудование или программа не работают', NULL, 'high', 1, 1);
INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('password-reset', 'Сброс пароля', 'Доступ', 'Сброс или восстановление пароля учётной записи', NULL, 'medium', 0, 1);
INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('hardware-failure', 'Неработоспособность техники', 'Инциденты', 'Техника или программа не работает', NULL, 'high', 1, 1);
INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('cartridge-replacement', 'Замена картриджа', 'Расходные материалы', 'Замена картриджа в принтере', NULL, 'medium', 0, 1);

CREATE UNIQUE INDEX ux_workplaces_code_current
    ON workplaces_data(code_attr_id) WHERE valid_to IS NULL;

CREATE UNIQUE INDEX ux_workplaces_entity_current
    ON workplaces_data(workplace_id) WHERE valid_to IS NULL;

CREATE INDEX ix_workplaces_history
    ON workplaces_data(code_attr_id, valid_from DESC);

CREATE INDEX ix_workplaces_valid_to
    ON workplaces_data(code_attr_id, valid_to);

CREATE UNIQUE INDEX ux_users_login_current
    ON users_data(login_attr_id) WHERE valid_to IS NULL;

CREATE UNIQUE INDEX ux_users_entity_current
    ON users_data(user_id) WHERE valid_to IS NULL;

CREATE INDEX ix_users_history
    ON users_data(login_attr_id, valid_from DESC);

CREATE INDEX ix_users_valid_to
    ON users_data(login_attr_id, valid_to);

CREATE UNIQUE INDEX ux_devices_inv_current
    ON devices_data(inventory_no_attr_id) WHERE valid_to IS NULL;

CREATE UNIQUE INDEX ux_devices_entity_current
    ON devices_data(device_id) WHERE valid_to IS NULL;

CREATE INDEX ix_devices_history
    ON devices_data(inventory_no_attr_id, valid_from DESC);

CREATE INDEX ix_devices_valid_to
    ON devices_data(inventory_no_attr_id, valid_to);

CREATE INDEX ix_devices_type
    ON devices_data(device_type, valid_to);

CREATE UNIQUE INDEX ux_wp_equipment_pair
    ON workplace_equipment_data(workplace_id, device_id) WHERE valid_to IS NULL;

CREATE UNIQUE INDEX ux_equipment_active_owner
    ON workplace_equipment_data(device_id) WHERE valid_to IS NULL;

CREATE INDEX ix_wp_equipment_history
    ON workplace_equipment_data(workplace_id, valid_from DESC);

CREATE INDEX ix_wp_equipment_device
    ON workplace_equipment_data(device_id, valid_from DESC);

CREATE UNIQUE INDEX ux_user_equipment_pair
    ON user_equipment_data(user_id, device_id) WHERE valid_to IS NULL;

CREATE INDEX ix_user_equipment_device
    ON user_equipment_data(device_id) WHERE valid_to IS NULL;

CREATE INDEX ix_user_equipment_history
    ON user_equipment_data(user_id, valid_from DESC);

CREATE INDEX ix_audit_key
    ON audit_log(table_name, business_key, changed_at DESC);

CREATE INDEX ix_audit_time
    ON audit_log(changed_at DESC);

CREATE INDEX ix_statuses_scope
    ON statuses(applies_to, sort_order);

CREATE UNIQUE INDEX ux_kit_part
    ON equipment_kit_data(part_id) WHERE valid_to IS NULL;

CREATE UNIQUE INDEX ux_kit_pair
    ON equipment_kit_data(device_id, part_id) WHERE valid_to IS NULL;

CREATE INDEX ix_kit_device
    ON equipment_kit_data(device_id, valid_from DESC);

CREATE INDEX ix_service_jobs_device
    ON service_jobs_data(device_id, job_date DESC);

CREATE INDEX ix_printer_cartridges_device
    ON printer_cartridges(device_id);

CREATE INDEX ix_printer_cartridges_cartridge
    ON printer_cartridges(cartridge_id);

CREATE UNIQUE INDEX ux_device_models_active
    ON device_models(model) WHERE deleted = 0;

CREATE INDEX ix_device_models_type
    ON device_models(device_type, deleted);

CREATE INDEX ix_device_model_cartridges_cartridge
    ON device_model_cartridges(cartridge_id);

CREATE UNIQUE INDEX ux_inventory_check
    ON inventory_checks_data(session_id, device_id);

CREATE INDEX ix_inventory_checks_session
    ON inventory_checks_data(session_id, result);

CREATE INDEX ix_app_sessions_heartbeat
    ON app_sessions(heartbeat DESC);

CREATE INDEX ix_saved_filters_owner
    ON saved_filters(entity, login);

CREATE INDEX ix_web_sessions_login
    ON web_sessions(login);

CREATE INDEX ix_web_sessions_expires
    ON web_sessions(expires_at);

CREATE INDEX ix_login_attempts_login
    ON login_attempts(login, attempted_at DESC);

CREATE INDEX ix_auth_events_time
    ON auth_events(occurred_at DESC);

CREATE INDEX ix_auth_events_target
    ON auth_events(target, occurred_at DESC);

CREATE INDEX ix_password_history_login
    ON password_history(login, created_at DESC);

CREATE INDEX ix_status_applies_entity
    ON status_applies(entity_type);

CREATE UNIQUE INDEX ux_attr_model_current_value
    ON attr_model(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_model_valid
    ON attr_model(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_inv_no_current_value
    ON attr_inv_no(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_inv_no_valid
    ON attr_inv_no(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_serial_current_value
    ON attr_serial(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_serial_valid
    ON attr_serial(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_barcode_current_value
    ON attr_barcode(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_barcode_valid
    ON attr_barcode(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_ip_current_value
    ON attr_ip(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_ip_valid
    ON attr_ip(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_mac_current_value
    ON attr_mac(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_mac_valid
    ON attr_mac(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_hostname_current_value
    ON attr_hostname(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_hostname_valid
    ON attr_hostname(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_imei_current_value
    ON attr_imei(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_imei_valid
    ON attr_imei(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_phone_number_current_value
    ON attr_phone_number(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_phone_number_valid
    ON attr_phone_number(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_login_current_value
    ON attr_login(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_login_valid
    ON attr_login(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_fio_current_value
    ON attr_fio(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_fio_valid
    ON attr_fio(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_email_current_value
    ON attr_email(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_email_valid
    ON attr_email(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_workplace_code_current_value
    ON attr_workplace_code(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_workplace_code_valid
    ON attr_workplace_code(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_workplace_name_current_value
    ON attr_workplace_name(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_workplace_name_valid
    ON attr_workplace_name(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_room_current_value
    ON attr_room(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_room_valid
    ON attr_room(valid_from, valid_to);

CREATE INDEX ix_attr_applies_entity
    ON attr_applies(entity_type, attr_table);

CREATE INDEX ix_attr_applies_attr
    ON attr_applies(attr_table, attr_id);

CREATE UNIQUE INDEX ux_ci_rel_active
    ON ci_relationships_data(relation_id) WHERE valid_to IS NULL;

CREATE UNIQUE INDEX ux_ci_rel_pair_active
    ON ci_relationships_data(parent_device_id, child_device_id, relation_type_id)
    WHERE valid_to IS NULL;

CREATE INDEX ix_ci_rel_parent
    ON ci_relationships_data(parent_device_id, valid_to);

CREATE INDEX ix_ci_rel_child
    ON ci_relationships_data(child_device_id, valid_to);

CREATE INDEX ix_departments_parent ON departments(parent_id);

CREATE INDEX ix_locations_parent ON locations(parent_id);

CREATE UNIQUE INDEX ux_tickets_number_active
    ON tickets_data(ticket_number) WHERE valid_to IS NULL;

CREATE INDEX ix_tickets_type
    ON tickets_data(ticket_type, valid_to);

CREATE INDEX ix_tickets_parent
    ON tickets_data(parent_ticket_id, valid_to);

CREATE UNIQUE INDEX ux_ticket_devices_active
    ON ticket_devices_data(ticket_id, device_id) WHERE valid_to IS NULL;

CREATE INDEX ix_ticket_devices_device
    ON ticket_devices_data(device_id, valid_to);

CREATE INDEX ix_ticket_activities_ticket
    ON ticket_activities(ticket_id, created_at);

CREATE INDEX ix_device_acts_device ON device_acts(device_id, act_type, created_at DESC);

CREATE INDEX ix_device_acts_no ON device_acts(act_no);

CREATE INDEX ix_workplace_users_code ON workplace_users(workplace_code);

CREATE INDEX ix_workplace_users_user ON workplace_users(user_id);

CREATE UNIQUE INDEX ux_attr_name_current_value
    ON attr_name(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_name_valid
    ON attr_name(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_cpu_current_value
    ON attr_cpu(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_cpu_valid
    ON attr_cpu(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_os_current_value
    ON attr_os(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_os_valid
    ON attr_os(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_position_current_value
    ON attr_position(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_position_valid
    ON attr_position(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_department_current_value
    ON attr_department(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_department_valid
    ON attr_department(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_ke_current_value
    ON attr_ke(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_ke_valid
    ON attr_ke(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_profile_url_current_value
    ON attr_profile_url(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_profile_url_valid
    ON attr_profile_url(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_storage_place_current_value
    ON attr_storage_place(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_storage_place_valid
    ON attr_storage_place(valid_from, valid_to);

CREATE UNIQUE INDEX ux_attr_web_url_current_value
    ON attr_web_url(value_text) WHERE valid_to IS NULL;

CREATE INDEX ix_attr_web_url_valid
    ON attr_web_url(valid_from, valid_to);

CREATE INDEX ix_attachments_entity
    ON attachments(entity, entity_key);

CREATE INDEX ix_licenses_software
    ON licenses(software_id);

CREATE INDEX ix_license_devices_license
    ON license_devices(license_id);

CREATE UNIQUE INDEX ux_cartridges_model_current ON cartridges(model) WHERE deleted = 0;

CREATE INDEX ix_audit_device ON audit_log(device_id, changed_at DESC);

CREATE INDEX ix_user_recovery_codes_login
            ON user_recovery_codes(login, used);

CREATE VIEW workplaces AS
    SELECT w.row_id, w.workplace_id, c.value_text AS code,
           r.value_text AS location, u.login AS user_login,
           w.status, w.is_draft, w.comment, w.valid_from, w.valid_to, w.created_by
    FROM workplaces_data w
    LEFT JOIN attr_workplace_code c ON c.id = w.code_attr_id
    LEFT JOIN attr_room r ON r.id = w.location_attr_id
    LEFT JOIN (SELECT ud.user_id, l.value_text AS login
               FROM users_data ud
               JOIN attr_login l ON l.id = ud.login_attr_id
               WHERE ud.valid_to IS NULL) u ON u.user_id = w.user_id;

CREATE VIEW users AS
    SELECT u.row_id, u.user_id, lg.value_text AS login,
           f.value_text AS fio, p.value_text AS position,
           d.value_text AS department, ph.value_text AS phone,
           e.value_text AS email, cb.value_text AS cabinet,
           k.value_text AS ke, pu.value_text AS profile_url,
           u.status, u.is_draft, u.comment, u.valid_from, u.valid_to, u.created_by
    FROM users_data u
    LEFT JOIN attr_login lg ON lg.id = u.login_attr_id
    LEFT JOIN attr_fio f ON f.id = u.fio_attr_id
    LEFT JOIN attr_position p ON p.id = u.position_attr_id
    LEFT JOIN attr_department d ON d.id = u.department_attr_id
    LEFT JOIN attr_phone_number ph ON ph.id = u.phone_attr_id
    LEFT JOIN attr_email e ON e.id = u.email_attr_id
    LEFT JOIN attr_room cb ON cb.id = u.cabinet_attr_id
    LEFT JOIN attr_ke k ON k.id = u.ke_attr_id
    LEFT JOIN attr_profile_url pu ON pu.id = u.profile_url_attr_id;

CREATE VIEW devices AS
    SELECT d.row_id, d.device_id, d.device_type,
           inv.value_text AS inventory_no, nm.value_text AS name,
           md.value_text AS model, cp.value_text AS cpu,
           d.ram_gb, d.disk_gb, os.value_text AS os,
           ip.value_text AS ip, mac.value_text AS mac,
           sn.value_text AS serial_no,
           ow.value_text AS owner,
           COALESCE(fo.value_text, (SELECT fios.value_text
              FROM user_equipment_data uex
              JOIN users_data udx ON udx.user_id = uex.user_id
              JOIN attr_fio fios ON fios.id = udx.fio_attr_id
             WHERE uex.device_id = d.device_id
               AND uex.valid_to IS NOT NULL
             ORDER BY uex.valid_to DESC, uex.row_id DESC,
                      udx.valid_to IS NULL DESC, udx.row_id DESC
             LIMIT 1)) AS former_owner,
           COALESCE(wl.value_text, cb.value_text) AS cabinet,
           pu.value_text AS profile_url, hn.value_text AS host_name,
           d.manufacture_date, d.inventory_date, ke.value_text AS ke,
           d.decommissioned_on, loc.value_text AS location,
           web.value_text AS web_url, d.page_count,
           car.model AS cartridge_model, d.diagonal,
           phn.value_text AS phone_number, im.value_text AS imei,
           d.warranty_until, st.value_text AS storage_place,
           ru.login AS reserved_for,
           d.status, d.is_draft, d.comment, d.valid_from, d.valid_to, d.created_by
    FROM devices_data d
    LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id
    LEFT JOIN attr_name nm ON nm.id = d.name_attr_id
    LEFT JOIN attr_model md ON md.id = d.model_attr_id
    LEFT JOIN attr_cpu cp ON cp.id = d.cpu_attr_id
    LEFT JOIN attr_os os ON os.id = d.os_attr_id
    LEFT JOIN attr_ip ip ON ip.id = d.ip_attr_id
    LEFT JOIN attr_mac mac ON mac.id = d.mac_attr_id
    LEFT JOIN attr_serial sn ON sn.id = d.serial_no_attr_id
    LEFT JOIN attr_fio ow ON ow.id = d.owner_attr_id
    LEFT JOIN attr_fio fo ON fo.id = d.former_owner_attr_id
    LEFT JOIN attr_room cb ON cb.id = d.cabinet_attr_id
    LEFT JOIN workplace_equipment_data wpe
           ON wpe.device_id = d.device_id AND wpe.valid_to IS NULL
    LEFT JOIN workplaces_data wdp
           ON wdp.workplace_id = wpe.workplace_id AND wdp.valid_to IS NULL
    LEFT JOIN attr_room wl ON wl.id = wdp.location_attr_id
    LEFT JOIN attr_profile_url pu ON pu.id = d.profile_url_attr_id
    LEFT JOIN attr_hostname hn ON hn.id = d.host_name_attr_id
    LEFT JOIN attr_ke ke ON ke.id = d.ke_attr_id
    LEFT JOIN attr_room loc ON loc.id = d.location_attr_id
    LEFT JOIN attr_web_url web ON web.id = d.web_url_attr_id
    LEFT JOIN cartridges car ON car.cartridge_id = d.cartridge_id
    LEFT JOIN attr_phone_number phn ON phn.id = d.phone_number_attr_id
    LEFT JOIN attr_imei im ON im.id = d.imei_attr_id
    LEFT JOIN attr_storage_place st ON st.id = d.storage_place_attr_id
    LEFT JOIN (SELECT ud.user_id, l.value_text AS login
               FROM users_data ud
               JOIN attr_login l ON l.id = ud.login_attr_id
               WHERE ud.valid_to IS NULL) ru ON ru.user_id = d.reserved_for_id;

CREATE VIEW computers AS
    SELECT * FROM devices WHERE device_type = 'pc';

CREATE VIEW laptops AS
    SELECT * FROM devices WHERE device_type = 'laptop';

CREATE VIEW printers AS
    SELECT * FROM devices WHERE device_type = 'printer';

CREATE VIEW monitors AS
    SELECT * FROM devices WHERE device_type = 'monitor';

CREATE VIEW phones AS
    SELECT * FROM devices WHERE device_type = 'phone';

CREATE VIEW workplace_equipment AS
    SELECT e.row_id, e.workplace_id, e.device_id,
           wc.value_text AS workplace_code, d.device_type AS equipment_type,
           inv.value_text AS equipment_no, e.comment,
           e.valid_from, e.valid_to, e.created_by
    FROM workplace_equipment_data e
    LEFT JOIN workplaces_data w
           ON w.workplace_id = e.workplace_id AND w.valid_to IS NULL
    LEFT JOIN attr_workplace_code wc ON wc.id = w.code_attr_id
    LEFT JOIN devices_data d
           ON d.device_id = e.device_id AND d.valid_to IS NULL
    LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id;

CREATE VIEW user_equipment AS
    SELECT e.row_id, e.user_id, e.device_id, ul.value_text AS user_login,
           d.device_type AS equipment_type,
           inv.value_text AS equipment_no, e.relation, e.comment,
           e.valid_from, e.valid_to, e.created_by
    FROM user_equipment_data e
    LEFT JOIN users_data u
           ON u.user_id = e.user_id AND u.valid_to IS NULL
    LEFT JOIN attr_login ul ON ul.id = u.login_attr_id
    LEFT JOIN devices_data d
           ON d.device_id = e.device_id AND d.valid_to IS NULL
    LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id;

CREATE VIEW equipment_kit AS
    SELECT k.row_id, k.device_id, k.part_id,
           d.device_type, inv.value_text AS device_no,
           p.device_type AS part_type, pinv.value_text AS part_no,
           k.comment, k.valid_from, k.valid_to, k.created_by
    FROM equipment_kit_data k
    LEFT JOIN devices_data d
           ON d.device_id = k.device_id AND d.valid_to IS NULL
    LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id
    LEFT JOIN devices_data p
           ON p.device_id = k.part_id AND p.valid_to IS NULL
    LEFT JOIN attr_inv_no pinv ON pinv.id = p.inventory_no_attr_id;

CREATE VIEW service_jobs AS
    SELECT j.job_id, j.device_id, d.device_type,
           inv.value_text AS device_no, j.job_date, j.kind,
           j.description, j.cost, j.performed_by, j.performed_by_employee,
           j.cartridge_model, j.created_at, j.created_by
    FROM service_jobs_data j
    LEFT JOIN devices_data d
           ON d.device_id = j.device_id AND d.valid_to IS NULL
    LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id;

CREATE VIEW v_printer_cartridges AS
    SELECT pc.link_id, pc.device_id, inv.value_text AS equipment_no,
           pc.cartridge_id, c.model AS cartridge_model,
           pc.created_at, pc.created_by
    FROM printer_cartridges pc
    LEFT JOIN devices_data d
           ON d.device_id = pc.device_id AND d.valid_to IS NULL
    LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id
    LEFT JOIN cartridges c ON c.cartridge_id = pc.cartridge_id
         AND c.deleted = 0;

CREATE VIEW inventory_checks AS
    SELECT c.check_id, c.session_id, c.device_id,
           d.device_type AS equipment_type, inv.value_text AS equipment_no,
           wc.value_text AS workplace_code, c.workplace_id, c.result,
           c.checked_at, c.checked_by, c.comment
    FROM inventory_checks_data c
    LEFT JOIN devices_data d
           ON d.device_id = c.device_id AND d.valid_to IS NULL
    LEFT JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id
    LEFT JOIN workplaces_data w
           ON w.workplace_id = c.workplace_id AND w.valid_to IS NULL
    LEFT JOIN attr_workplace_code wc ON wc.id = w.code_attr_id;

CREATE VIEW v_workplaces_current AS
    SELECT * FROM workplaces WHERE valid_to IS NULL;

CREATE VIEW v_users_current AS
    SELECT * FROM users WHERE valid_to IS NULL;

CREATE VIEW v_computers_current AS
    SELECT * FROM computers WHERE valid_to IS NULL;

CREATE VIEW v_laptops_current AS
    SELECT * FROM laptops WHERE valid_to IS NULL;

CREATE VIEW v_printers_current AS
    SELECT * FROM printers WHERE valid_to IS NULL;

CREATE VIEW v_monitors_current AS
    SELECT * FROM monitors WHERE valid_to IS NULL;

CREATE VIEW v_phones_current AS
    SELECT * FROM phones WHERE valid_to IS NULL;

CREATE VIEW v_workplace_devices AS
    SELECT e.row_id, e.workplace_code, e.equipment_type, e.equipment_no,
           e.comment, e.valid_from, w.location, w.user_login
    FROM workplace_equipment e
    LEFT JOIN workplaces w ON w.code = e.workplace_code AND w.valid_to IS NULL
    WHERE e.valid_to IS NULL;

CREATE VIEW v_user_equipment_active AS
    SELECT ue.row_id, ue.user_login, ue.equipment_type, ue.equipment_no,
           ue.relation, ue.comment, ue.valid_from, u.fio, u.department
    FROM user_equipment ue
    LEFT JOIN users u ON u.login = ue.user_login AND u.valid_to IS NULL
    WHERE ue.valid_to IS NULL;

CREATE VIEW v_workplaces_history AS
    SELECT code, location, user_login, status, valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM workplaces ORDER BY code, valid_from DESC;

CREATE VIEW v_users_history AS
    SELECT login, fio, position, department, phone, email, status,
           valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM users ORDER BY login, valid_from DESC;

CREATE VIEW v_computers_history AS
    SELECT inventory_no, model, cpu, ram_gb, disk_gb, os, ip, serial_no, status,
           valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM computers ORDER BY inventory_no, valid_from DESC;

CREATE VIEW v_laptops_history AS
    SELECT inventory_no, name, model, cpu, ram_gb, disk_gb, os, ip, serial_no,
           status, valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM laptops ORDER BY inventory_no, valid_from DESC;

CREATE VIEW v_printers_history AS
    SELECT inventory_no, model, ip, cartridge_model, status, valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM printers ORDER BY inventory_no, valid_from DESC;

CREATE VIEW v_monitors_history AS
    SELECT inventory_no, model, diagonal, serial_no, status, valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM monitors ORDER BY inventory_no, valid_from DESC;

CREATE VIEW v_phones_history AS
    SELECT inventory_no, model, phone_number, imei, status, valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM phones ORDER BY inventory_no, valid_from DESC;

CREATE VIEW v_workplace_equipment_history AS
    SELECT workplace_code, equipment_type, equipment_no, comment,
           valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM workplace_equipment ORDER BY workplace_code, equipment_type, valid_from DESC;

CREATE VIEW v_user_equipment_history AS
    SELECT user_login, equipment_type, equipment_no, relation, comment,
           valid_from, valid_to,
           CASE WHEN valid_to IS NULL THEN 'актуально' ELSE 'архив' END AS state
    FROM user_equipment ORDER BY user_login, equipment_type, valid_from DESC;

CREATE VIEW ci_relationships AS
    SELECT r.row_id, r.relation_id, r.parent_device_id, r.child_device_id,
           r.relation_type_id, t.code AS relation_code,
           t.name AS relation_name, t.reverse_name AS reverse_name,
           p.inventory_no AS parent_inventory_no, p.name AS parent_name,
           p.device_type AS parent_device_type,
           c.inventory_no AS child_inventory_no, c.name AS child_name,
           c.device_type AS child_device_type,
           r.comment, r.created_by, r.valid_from, r.valid_to
    FROM ci_relationships_data r
    JOIN ci_relation_types t ON t.relation_type_id = r.relation_type_id
    LEFT JOIN devices p ON p.device_id = r.parent_device_id
         AND p.valid_to IS NULL
    LEFT JOIN devices c ON c.device_id = r.child_device_id
         AND c.valid_to IS NULL;

CREATE VIEW tickets AS
    SELECT t.row_id, t.ticket_id, t.ticket_number, t.ticket_type, t.title,
           t.description, t.status, t.priority, t.requester_user_id,
           ru.login AS requester_login, ru.fio AS requester_fio,
           t.assignment_group_id, g.code AS assignment_group_code,
           g.name AS assignment_group_name,
           t.cartridge_id,
           t.assignee_app_user_id, au.login AS assignee_login,
           t.parent_ticket_id, pt.ticket_number AS parent_ticket_number,
           t.sla_due_at, t.sla_paused_at, t.resolution_summary,
           t.change_risk, t.rollback_plan, t.created_by,
           t.valid_from, t.valid_to
    FROM tickets_data t
    LEFT JOIN users ru ON ru.user_id = t.requester_user_id
         AND ru.valid_to IS NULL
    LEFT JOIN assignment_groups g ON g.group_id = t.assignment_group_id
    LEFT JOIN app_users au ON au.id = t.assignee_app_user_id
    LEFT JOIN tickets_data pt ON pt.ticket_id = t.parent_ticket_id
         AND pt.valid_to IS NULL;

CREATE VIEW ticket_devices AS
    SELECT td.row_id, td.ticket_id, t.ticket_number, td.device_id,
           d.device_type, d.inventory_no, d.name,
           td.valid_from, td.valid_to
    FROM ticket_devices_data td
    LEFT JOIN tickets_data t ON t.ticket_id = td.ticket_id
         AND t.valid_to IS NULL
    LEFT JOIN devices d ON d.device_id = td.device_id AND d.valid_to IS NULL;
