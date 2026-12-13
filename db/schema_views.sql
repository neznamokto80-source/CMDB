-- Представления CMDB. Создаются после миграций: они ссылаются
-- на колонки, которые появляются в новых версиях схемы.

-- Представления пересоздаются при каждом старте: так их определения
-- обновляются без отдельной миграции (представления дешёвые).
DROP VIEW IF EXISTS computers;
DROP VIEW IF EXISTS laptops;
DROP VIEW IF EXISTS printers;
DROP VIEW IF EXISTS monitors;
DROP VIEW IF EXISTS phones;
DROP VIEW IF EXISTS v_workplaces_current;
DROP VIEW IF EXISTS v_users_current;
DROP VIEW IF EXISTS v_computers_current;
DROP VIEW IF EXISTS v_laptops_current;
DROP VIEW IF EXISTS v_printers_current;
DROP VIEW IF EXISTS v_monitors_current;
DROP VIEW IF EXISTS v_phones_current;
DROP VIEW IF EXISTS v_workplace_full;
DROP VIEW IF EXISTS v_workplace_devices;
DROP VIEW IF EXISTS v_user_equipment_active;
DROP VIEW IF EXISTS v_workplaces_history;
DROP VIEW IF EXISTS v_users_history;
DROP VIEW IF EXISTS v_computers_history;
DROP VIEW IF EXISTS v_laptops_history;
DROP VIEW IF EXISTS v_printers_history;
DROP VIEW IF EXISTS v_monitors_history;
DROP VIEW IF EXISTS v_phones_history;
DROP VIEW IF EXISTS v_workplace_equipment_history;
DROP VIEW IF EXISTS v_user_equipment_history;

CREATE VIEW v_workplaces_current AS
    SELECT * FROM workplaces WHERE valid_to IS NULL;
CREATE VIEW v_users_current AS
    SELECT * FROM users WHERE valid_to IS NULL;
-- Вид техники — только чтение. Физически всё лежит в таблице devices;
-- эти представления дают привычную выборку по одному виду устройства.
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

-- Все активные размещения техники с реквизитами РМ.
CREATE VIEW v_workplace_devices AS
    SELECT e.row_id, e.workplace_code, e.equipment_type, e.equipment_no,
           e.comment, e.valid_from, w.location, w.user_login
    FROM workplace_equipment e
    LEFT JOIN workplaces w ON w.code = e.workplace_code AND w.valid_to IS NULL
    WHERE e.valid_to IS NULL;

-- Активная выдача техники пользователям.
CREATE VIEW v_user_equipment_active AS
    SELECT ue.row_id, ue.user_login, ue.equipment_type, ue.equipment_no,
           ue.relation, ue.comment, ue.valid_from, u.fio, u.department
    FROM user_equipment ue
    LEFT JOIN users u ON u.login = ue.user_login AND u.valid_to IS NULL
    WHERE ue.valid_to IS NULL;

-- История: все версии с признаком «актуально/архив».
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
