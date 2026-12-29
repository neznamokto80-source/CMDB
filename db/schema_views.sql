-- Представления CMDB. Создаются после миграций: они ссылаются
-- на колонки, которые появляются в новых версиях схемы.
--
-- Физические таблицы хранят номера значений справочников (attr.id), номера
-- записей (device_id, user_id, workplace_id) и числа. Представления собирают
-- из них привычные текстовые колонки: формы, отчёты и поиск читают текст.

DROP VIEW IF EXISTS computers;
DROP VIEW IF EXISTS laptops;
DROP VIEW IF EXISTS printers;
DROP VIEW IF EXISTS monitors;
DROP VIEW IF EXISTS phones;
DROP VIEW IF EXISTS devices;
DROP VIEW IF EXISTS workplaces;
DROP VIEW IF EXISTS users;
DROP VIEW IF EXISTS workplace_equipment;
DROP VIEW IF EXISTS user_equipment;
DROP VIEW IF EXISTS equipment_kit;
DROP VIEW IF EXISTS service_jobs;
DROP VIEW IF EXISTS inventory_checks;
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
DROP VIEW IF EXISTS ci_relationships;
DROP VIEW IF EXISTS tickets;
DROP VIEW IF EXISTS ticket_devices;

-- --- Основные сущности ----------------------------------------------------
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

-- Вид техники — только чтение. Физически всё лежит в таблице devices_data.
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

-- --- Связи ----------------------------------------------------------------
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

-- --- Текущие версии -------------------------------------------------------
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

-- --- Граф связей между КЕ ------------------------------------------------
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

-- --- Заявки и изменения ---------------------------------------------------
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
