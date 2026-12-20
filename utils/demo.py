"""
Демонстрационные данные.

Набор согласован и заполнен максимально полно: у каждой записи заполнены все
реквизиты, у каждой записи есть история версий, у каждой единицы техники —
записи журнала обслуживания (включая замену картриджа у принтеров).
Расположение техники совпадает с расположением её рабочего места.
Данные пишутся в нормализованные таблицы: текст реквизита сохраняется как
номер значения в attr-таблице, связи — как номера записей.
"""
from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta

from db.attrs import FIELD_ATTRS, resolve_value
from db.connection import Database
from db.keys import device_id as key_device_id
from db.keys import user_id as key_user_id
from db.keys import workplace_id as key_workplace_id
from utils.timeutil import now_utc, parse_iso, to_utc_iso

logger = logging.getLogger(__name__)

LOCATIONS = (
    "Корпус А, эт. 1, каб. 101",
    "Корпус А, эт. 2, каб. 214",
    "Корпус Б, эт. 3, каб. 305",
    "Корпус Б, эт. 4, каб. 412",
    "Корпус В, эт. 1, каб. 108",
    "Корпус В, эт. 2, каб. 203",
)
SURNAMES = (
    "Иванов", "Петров", "Сидоров", "Кузнецов", "Смирнов", "Попов",
    "Васильев", "Соколов", "Морозов", "Новиков", "Фёдоров", "Волков",
)
NAMES = ("Алексей", "Дмитрий", "Сергей", "Андрей", "Ирина", "Ольга", "Мария", "Анна")
PATRONYMICS = ("Александрович", "Дмитриевич", "Сергеевич", "Ивановна", "Петровна")
POSITIONS = (
    "Инженер", "Ведущий инженер", "Системный администратор", "Бухгалтер",
    "Экономист", "Начальник отдела", "Специалист", "Менеджер",
)
DEPARTMENTS = (
    "Управление", "Отдел ИТ", "Группа сопровождения",
    "Группа разработки", "Бухгалтерия",
)
COMMENTS = (
    "Плановое обновление", "Проверено при инвентаризации",
    "Замечаний нет", "Требует наблюдения", "В работе",
)
PC_MODELS = (
    "Dell OptiPlex 7010", "HP ProDesk 400 G7", "Lenovo ThinkCentre M70q",
    "Acer Veriton X2660G",
)
LAPTOP_MODELS = (
    "Lenovo ThinkPad T14", "HP ProBook 450 G9", "Dell Latitude 5430",
    "ASUS ExpertBook B1",
)
CPU_MODELS = ("Intel Core i5-12400", "Intel Core i3-10100", "AMD Ryzen 5 5600G")
OS_LIST = ("Windows 10 Pro", "Windows 11 Pro", "Astra Linux 1.7")
PRINTER_MODELS = (
    "HP LaserJet Pro M404dn", "Kyocera ECOSYS P2040dn", "Canon i-SENSYS LBP223dw",
)
CARTRIDGE_LINKS = (
    ("CF259A", "HP LaserJet Pro M404dn"),
    ("CF259X", "HP LaserJet Pro M404dn"),
    ("TK-1170", "Kyocera ECOSYS P2040dn"),
    ("TK-1175", "Kyocera ECOSYS P2040dn"),
    ("Cartridge 057", "Canon i-SENSYS LBP223dw"),
)
CARTRIDGES = tuple(model for model, _printer in CARTRIDGE_LINKS)
MONITOR_MODELS = ("Dell P2419H", "AOC 24B2XH", "Samsung S24R350", "LG 24MK430H")
DIAGONALS = (21.5, 23.8, 24.0, 27.0)
PHONE_MODELS = ("Yealink T31P", "Cisco 7821", "Avaya 1608-I", "Panasonic KX-TS880")
STORAGE_PLACES = ("Склад, шкаф 1, полка 2", "Склад, шкаф 3, полка 1", "Шкаф ИТ, полка 2")
STATUSES = ("active", "active", "active", "repair", "storage")
USER_STATUSES = ("active", "active", "active", "works", "fired")
WORKPLACE_STATUSES = ("active",)
JOB_KINDS = ("repair", "maintenance", "consumables", "diagnostics", "other")

#: Числовые реквизиты: остаются колонками, а не строками справочника.
NUMERIC_FIELDS = ("ram_gb", "disk_gb", "diagonal", "page_count")
#: Дата и текст — тоже колонки таблицы записи.
PLAIN_FIELDS = (
    "manufacture_date", "inventory_date", "decommissioned_on", "warranty_until",
)


def _fio(rng: random.Random) -> str:
    """Случайное ФИО в формате «Фамилия Имя Отчество»."""
    return f"{rng.choice(SURNAMES)} {rng.choice(NAMES)} {rng.choice(PATRONYMICS)}"


def _location(index: int) -> str:
    """Расположение рабочего места по его номеру (с нуля)."""
    return LOCATIONS[index % len(LOCATIONS)]


def _audit(conn, table_name: str, key: str, action: str, moment: str,
           user: str) -> None:
    """Запись журнала действий."""
    conn.execute(
        "INSERT INTO audit_log(table_name, business_key, action, changed_at,"
        " changed_by, details) VALUES (?,?,?,?,?,NULL)",
        (table_name, key, action, moment, user),
    )


def _value(conn, code: str, text, kind: str, moment: str, user: str) -> int | None:
    """Номер значения в attr-таблице (пустой текст → NULL)."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return None
    return resolve_value(conn, code, cleaned, kind, user, moment)


def _insert(conn, table: str, values: dict) -> int:
    """Вставка строки по словарю «колонка → значение»."""
    names = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    cursor = conn.execute(
        f"INSERT INTO {table}({names}) VALUES ({marks})", tuple(values.values())
    )
    return int(cursor.lastrowid)


def _insert_user(conn, user_id: int, values: dict, moment: str, user: str) -> None:
    """Пользователь: логин, ФИО и прочие реквизиты — номера значений."""
    mapping = FIELD_ATTRS["users"]
    row = {
        "user_id": user_id,
        "status": values.get("status", "active"),
        "valid_from": moment,
        "valid_to": None,
        "created_by": user,
    }
    for field, value in values.items():
        if field == "status":
            continue
        if field == "comment":
            row["comment"] = value
            continue
        if field not in mapping:
            continue
        row[f"{field}_attr_id"] = _value(
            conn, mapping[field], value, "user", moment, user
        )
    _insert(conn, "users_data", row)


def _insert_workplace(conn, workplace_id: int, values: dict, moment: str,
                      user: str) -> None:
    """Рабочее место: код и место — значения справочника, ответственный — номер."""
    mapping = FIELD_ATTRS["workplaces"]
    row = {
        "workplace_id": workplace_id,
        "code_attr_id": _value(conn, mapping["code"], values.get("code"), "workplace",
                               moment, user),
        "location_attr_id": _value(conn, mapping["location"],
                                   values.get("location"), "workplace", moment, user),
        "user_id": key_user_id(conn, values.get("user_login", ""), required=False),
        "status": values.get("status", "active"),
        "comment": values.get("comment"),
        "valid_from": moment,
        "valid_to": None,
        "created_by": user,
    }
    _insert(conn, "workplaces_data", row)


ENTITY_BY_KIND = {
    "pc": "computers",
    "laptop": "laptops",
    "printer": "printers",
    "monitor": "monitors",
    "phone": "phones",
}


def _cartridge_id(conn, model: str, moment: str, user: str) -> int | None:
    """Номер модели картриджа; при отсутствии — новая строка cartridges."""
    text = str(model or "").strip()[:100]
    if not text:
        return None
    row = conn.execute(
        "SELECT cartridge_id FROM cartridges"
        " WHERE model = ? AND deleted = 0 ORDER BY cartridge_id LIMIT 1",
        (text,),
    ).fetchone()
    if row is not None:
        return int(row[0])
    cursor = conn.execute(
        "INSERT INTO cartridges(model, printer_model, comment, created_at,"
        " created_by, deleted) VALUES (?, '', 'Демо-данные', ?, ?, 0)",
        (text, moment, user),
    )
    return int(cursor.lastrowid)


def _insert_device(conn, device_id: int, kind: str, number: str, values: dict,
                   status: str, moment: str, user: str) -> None:
    """Техника: один вид устройства в общей таблице."""
    mapping = FIELD_ATTRS.get(ENTITY_BY_KIND.get(kind, kind), {})
    row = {
        "device_id": device_id,
        "device_type": kind,
        "inventory_no_attr_id": _value(conn, "inv_no", number, kind, moment, user),
        "status": status,
        "valid_from": moment,
        "valid_to": None,
        "created_by": user,
    }
    for field, value in values.items():
        if field in ("status", "inventory_no"):
            continue
        if field == "comment":
            row["comment"] = value
        elif field in NUMERIC_FIELDS or field in PLAIN_FIELDS:
            row[field] = value
        elif field == "reserved_for":
            row["reserved_for_id"] = key_user_id(
                conn, str(value or ""), required=False
            )
        elif kind == "printer" and field == "cartridge_model":
            row["cartridge_id"] = _cartridge_id(
                conn, str(value or ""), moment, user
            )
        elif field in mapping:
            row[f"{field}_attr_id"] = _value(conn, mapping[field], value, kind,
                                            moment, user)
    _insert(conn, "devices_data", row)


def _add_status_history(conn, view: str, base: str, key_column: str, key: str,
                        moment: str, past: str, user: str,
                        old_status: str = "", old_comment: str = "") -> int:
    """Создаёт историческую версию записи с прежним статусом.

    Первая версия получает valid_from = past и valid_to = moment, вторая —
    valid_from = moment. Интервалы стыкуются без пересечений.
    """
    row = conn.execute(
        f"SELECT row_id FROM {view} WHERE {key_column} = ? AND valid_to IS NULL",
        (key,),
    ).fetchone()
    if row is None:
        return 0
    current = conn.execute(
        f"SELECT * FROM {base} WHERE row_id = ?", (int(row[0]),)
    ).fetchone()
    data = {name: current[name] for name in current.keys() if name != "row_id"}
    status = data["status"]
    if not old_status:
        if base == "users_data":
            old_status = "active" if status != "active" else "works"
        elif base == "devices_data":
            old_status = "active" if status != "active" else "repair"
        else:
            old_status = "active"
    conn.execute(
        f"UPDATE {base} SET valid_from = ?, valid_to = ?, status = ?,"
        " comment = ? WHERE row_id = ?",
        (past, moment, old_status, old_comment or data.get("comment"), int(row[0])),
    )
    data["valid_from"] = moment
    data["valid_to"] = None
    data["status"] = status
    _insert(conn, base, data)
    _audit(conn, view, key, "UPDATE", moment, user)
    return 1


def _add_moved_printer(conn, workplace_a: str, workplace_b: str, printer_no: str,
                       moment: str, past: str, user: str) -> int:
    """История перемещения принтера с РМ B на РМ A."""
    device = key_device_id(conn, "printer", printer_no)
    old_workplace = key_workplace_id(conn, workplace_b)
    _insert(
        conn,
        "workplace_equipment_data",
        {
            "workplace_id": old_workplace,
            "device_id": device,
            "valid_from": past,
            "valid_to": moment,
            "comment": "Прежнее размещение",
            "created_by": user,
        },
    )
    conn.execute(
        "UPDATE workplace_equipment_data SET comment = ?"
        " WHERE device_id = ? AND valid_to IS NULL",
        ("Перемещён на новое РМ", device),
    )
    _audit(conn, "workplace_equipment", f"{workplace_a}/printer", "MOVE", moment, user)
    return 1


def seed_demo(
    database: Database, user: str = "demo", count: int = 500
) -> dict[str, int]:
    """Создаёт согласованный демонстрационный набор данных.

    count — число рабочих мест (остальные сущности рассчитываются от него).
    """
    rng = random.Random(42)  # фиксированный seed: данные воспроизводимы
    moment = now_utc()
    past = to_utc_iso(parse_iso(moment) - timedelta(days=120))
    past_date = past[:10]
    moment_date = moment[:10]
    count = max(1, int(count))

    created = {
        "users": 0, "workplaces": 0, "computers": 0, "laptops": 0,
        "printers": 0, "monitors": 0, "phones": 0,
        "links": 0, "assignments": 0, "history": 0,
        "maintenance": 0, "cartridge_models": 0,
    }

    with database.transaction() as conn:
        existing = conn.execute(
            "SELECT COUNT(*) FROM workplaces WHERE valid_to IS NULL"
        ).fetchone()[0]
        if existing:
            logger.info("Демо-данные не созданы: в БД уже %s РМ", existing)
            return created

        # --- справочник картриджей (новая таблица) ---------------------
        for model, printer_model in CARTRIDGE_LINKS:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO cartridges(model, printer_model, comment,"
                " created_at, created_by) VALUES (?,?,?,?,?)",
                (model, printer_model, "Демо-данные", past, user),
            )
            created["cartridge_models"] += int(cursor.rowcount or 0)

        # --- подразделения (дерево минимум на 3 уровня) ---------------
        def _dep_id() -> int:
            return int(conn.execute(
                "SELECT COALESCE(MAX(department_id), 0) + 1 FROM departments"
            ).fetchone()[0])

        management_id = _dep_id()
        conn.execute(
            "INSERT INTO departments(department_id, parent_id, code, name, deleted)"
            " VALUES (?,?,?,?,0)",
            (management_id, None, "MGMT", "Управление"),
        )
        it_id = _dep_id()
        conn.execute(
            "INSERT INTO departments(department_id, parent_id, code, name, deleted)"
            " VALUES (?,?,?,?,0)",
            (it_id, management_id, "IT", "Отдел ИТ"),
        )
        support_id = _dep_id()
        conn.execute(
            "INSERT INTO departments(department_id, parent_id, code, name, deleted)"
            " VALUES (?,?,?,?,0)",
            (support_id, it_id, "IT-SUP", "Группа сопровождения"),
        )
        dev_id = _dep_id()
        conn.execute(
            "INSERT INTO departments(department_id, parent_id, code, name, deleted)"
            " VALUES (?,?,?,?,0)",
            (dev_id, it_id, "IT-DEV", "Группа разработки"),
        )
        accounting_id = _dep_id()
        conn.execute(
            "INSERT INTO departments(department_id, parent_id, code, name, deleted)"
            " VALUES (?,?,?,?,0)",
            (accounting_id, None, "ACC", "Бухгалтерия"),
        )

        # --- пользователи ---------------------------------------------
        user_count = min(60, max(6, count // 2 + 2))
        logins: list[str] = []
        user_ids: dict[str, int] = {}
        user_fios: dict[str, str] = {}
        user_statuses: dict[str, str] = {}
        for index in range(1, user_count + 1):
            login = f"user{index:03d}"
            fio = _fio(rng)
            phone = f"+7 (900) {index:03d}-{index % 100:02d}-00"
            status = rng.choice(USER_STATUSES)
            _insert_user(
                conn,
                index,
                {
                    "login": login,
                    "fio": fio,
                    "position": rng.choice(POSITIONS),
                    "department": rng.choice(DEPARTMENTS),
                    "phone": phone,
                    "email": f"{login}@example.ru",
                    "cabinet": _location(index - 1),
                    "ke": f"KE-{1000 + index}",
                    "profile_url": f"https://portal.example.ru/users/{login}",
                    "status": status,
                    "comment": rng.choice(COMMENTS),
                },
                past,
                user,
            )
            logins.append(login)
            user_ids[login] = index
            user_fios[login] = fio
            user_statuses[login] = status
            created["users"] += 1
            _audit(conn, "users", login, "CREATE", past, user)

        # --- рабочие места --------------------------------------------
        workplaces: list[str] = []
        workplace_ids: dict[str, int] = {}
        for index in range(1, count + 1):
            code = f"РМ-{index:04d}"
            _insert_workplace(
                conn,
                index,
                {
                    "code": code,
                    "location": _location(index - 1),
                    "user_login": logins[(index - 1) % len(logins)],
                    "status": rng.choice(WORKPLACE_STATUSES),
                    "comment": rng.choice(COMMENTS),
                },
                past,
                user,
            )
            workplaces.append(code)
            workplace_ids[code] = index
            created["workplaces"] += 1
            _audit(conn, "workplaces", code, "CREATE", past, user)

        # --- техника --------------------------------------------------
        device_ids: dict[tuple[str, str], int] = {}
        device_statuses: dict[tuple[str, str], str] = {}
        next_device = 1

        def reserve(login: str, index: int) -> str:
            """Кому зарезервировано устройство (в тестовых данных — заполнено)."""
            return login

        computers: list[str] = []
        for index in range(1, count + 1):
            number = f"INV-PC-{index:04d}"
            login = logins[(index - 1) % len(logins)]
            status = rng.choice(STATUSES)
            _insert_device(
                conn, next_device, "pc", number,
                {
                    "name": f"ПК-{index:04d} {rng.choice(SURNAMES)}",
                    "model": rng.choice(PC_MODELS),
                    "cpu": rng.choice(CPU_MODELS),
                    "ram_gb": rng.choice((8, 16, 32)),
                    "disk_gb": rng.choice((256, 512, 1024)),
                    "os": rng.choice(OS_LIST),
                    "ip": f"192.168.{index // 250 + 1}.{index % 250 + 10}",
                    "serial_no": f"SN-PC{index:08d}",
                    "owner": user_fios[login],
                    "cabinet": _location(index - 1),
                    "profile_url": f"https://portal.example.ru/pc/{number}",
                    "manufacture_date": f"{2019 + index % 5}-0{1 + index % 9}-10",
                    "inventory_date": past_date,
                    "ke": f"KE-{2000 + index}",
                    "decommissioned_on": moment_date if status == "written_off" else "Нет",
                    "warranty_until": f"{2027 + index % 3}-12-31",
                    "storage_place": rng.choice(STORAGE_PLACES),
                    "reserved_for": reserve(login, index),
                    "status": status,
                    "comment": rng.choice(COMMENTS),
                },
                status, past, user,
            )
            device_ids[("pc", number)] = next_device
            device_statuses[("pc", number)] = status
            next_device += 1
            computers.append(number)
            created["computers"] += 1
            _audit(conn, "computers", number, "CREATE", past, user)

        laptop_count = max(2, count // 4)
        laptops: list[str] = []
        for index in range(1, laptop_count + 1):
            number = f"INV-LT-{index:04d}"
            wp = (index - 1) * 5 % count
            login = logins[wp % len(logins)]
            status = rng.choice(STATUSES)
            _insert_device(
                conn, next_device, "laptop", number,
                {
                    "name": f"NB {rng.choice(SURNAMES)}",
                    "model": rng.choice(LAPTOP_MODELS),
                    "cpu": rng.choice(CPU_MODELS),
                    "ram_gb": rng.choice((8, 16, 32)),
                    "disk_gb": rng.choice((256, 512, 1024)),
                    "os": rng.choice(OS_LIST),
                    "ip": f"192.168.20.{index % 250 + 10}",
                    "serial_no": f"LT{index:08d}",
                    "owner": user_fios[login],
                    "cabinet": _location(wp),
                    "profile_url": f"https://portal.example.ru/laptop/{number}",
                    "manufacture_date": f"{2020 + index % 4}-0{1 + index % 9}-15",
                    "inventory_date": past_date,
                    "ke": f"KE-{3000 + index}",
                    "decommissioned_on": moment_date if status == "written_off" else "Нет",
                    "warranty_until": f"{2027 + index % 2}-06-30",
                    "storage_place": rng.choice(STORAGE_PLACES),
                    "reserved_for": reserve(login, index),
                    "status": status,
                    "comment": rng.choice(COMMENTS),
                },
                status, past, user,
            )
            device_ids[("laptop", number)] = next_device
            device_statuses[("laptop", number)] = status
            next_device += 1
            laptops.append(number)
            created["laptops"] += 1
            _audit(conn, "laptops", number, "CREATE", past, user)

        printer_count = max(2, count // 3)
        printers: list[str] = []
        for index in range(1, printer_count + 1):
            number = f"INV-PR-{index:04d}"
            wp = (index - 1) * 3 % count
            login = logins[wp % len(logins)]
            status = rng.choice(("active", "active", "repair"))
            printer_model = rng.choice(PRINTER_MODELS)
            cartridge = next(
                (model for model, model_printer in CARTRIDGE_LINKS
                 if model_printer == printer_model),
                rng.choice(CARTRIDGES),
            )
            ip = f"192.168.30.{index % 250 + 10}"
            _insert_device(
                conn, next_device, "printer", number,
                {
                    "name": f"Принтер {rng.choice(SURNAMES)}",
                    "model": printer_model,
                    "host_name": f"print-{index:03d}",
                    "manufacture_date": f"{2019 + index % 4}-0{1 + index % 9}-05",
                    "location": _location(wp),
                    "cabinet": _location(wp),
                    "ip": ip,
                    "web_url": f"http://{ip}/",
                    "serial_no": f"SN-PR{index:08d}",
                    "page_count": rng.choice((1200, 5400, 12800, 30000)),
                    "inventory_date": past_date,
                    "cartridge_model": cartridge,
                    "decommissioned_on": moment_date if status == "written_off" else "Нет",
                    "warranty_until": f"{2027 + index % 2}-09-30",
                    "storage_place": rng.choice(STORAGE_PLACES),
                    "reserved_for": reserve(login, index),
                    "status": status,
                    "comment": rng.choice(COMMENTS),
                },
                status, past, user,
            )
            conn.execute(
                "INSERT OR IGNORE INTO printer_cartridges(device_id,"
                " cartridge_id, created_at, created_by)"
                " SELECT ?, cartridge_id, ?, ? FROM cartridges"
                " WHERE printer_model = ? OR model = ?",
                (next_device, past, user, printer_model, cartridge),
            )
            device_ids[("printer", number)] = next_device
            device_statuses[("printer", number)] = status
            next_device += 1
            printers.append(number)
            created["printers"] += 1
            _audit(conn, "printers", number, "CREATE", past, user)

        monitor_count = count + max(1, count // 5)
        monitors: list[str] = []
        for index in range(1, monitor_count + 1):
            number = f"INV-MN-{index:04d}"
            wp = (index - 1) % count
            login = logins[wp % len(logins)]
            status = rng.choice(STATUSES)
            _insert_device(
                conn, next_device, "monitor", number,
                {
                    "name": f"Монитор {index:04d}",
                    "model": rng.choice(MONITOR_MODELS),
                    "diagonal": rng.choice(DIAGONALS),
                    "serial_no": f"SN-MN{index:08d}",
                    "owner": user_fios[login],
                    "cabinet": _location(wp),
                    "manufacture_date": f"{2020 + index % 4}-01-01",
                    "ke": f"KE-{4000 + index}",
                    "decommissioned_on": moment_date if status == "written_off" else "Нет",
                    "warranty_until": f"{2027 + index % 3}-03-31",
                    "storage_place": rng.choice(STORAGE_PLACES),
                    "reserved_for": reserve(login, index),
                    "status": status,
                    "comment": rng.choice(COMMENTS),
                },
                status, past, user,
            )
            device_ids[("monitor", number)] = next_device
            device_statuses[("monitor", number)] = status
            next_device += 1
            monitors.append(number)
            created["monitors"] += 1
            _audit(conn, "monitors", number, "CREATE", past, user)

        phone_count = max(2, count // 2)
        phones: list[str] = []
        for index in range(1, phone_count + 1):
            number = f"INV-PH-{index:04d}"
            wp = (index - 1) % count
            login = logins[wp % len(logins)]
            status = rng.choice(STATUSES)
            _insert_device(
                conn, next_device, "phone", number,
                {
                    "model": rng.choice(PHONE_MODELS),
                    "phone_number": f"+7 (495) {100 + index % 800:03d}-{index % 100:02d}-00",
                    "imei": f"{350000000000000 + index:015d}",
                    "serial_no": f"SN-PH{index:08d}",
                    "cabinet": _location(wp),
                    "decommissioned_on": moment_date if status == "written_off" else "Нет",
                    "warranty_until": f"{2027 + index % 2}-12-31",
                    "storage_place": rng.choice(STORAGE_PLACES),
                    "reserved_for": reserve(login, index),
                    "status": status,
                    "comment": rng.choice(COMMENTS),
                },
                status, past, user,
            )
            device_ids[("phone", number)] = next_device
            device_statuses[("phone", number)] = status
            next_device += 1
            phones.append(number)
            created["phones"] += 1
            _audit(conn, "phones", number, "CREATE", past, user)

        # --- размещение на РМ -----------------------------------------
        placements: list[tuple[str, str, str]] = []
        for index, code in enumerate(workplaces):
            placements.append((code, "pc", computers[index]))
        for index, number in enumerate(monitors):
            placements.append((workplaces[index % count], "monitor", number))
        for index, number in enumerate(printers):
            placements.append((workplaces[(index * 3) % count], "printer", number))
        for index, number in enumerate(laptops):
            placements.append((workplaces[(index * 5) % count], "laptop", number))
        for index, number in enumerate(phones):
            placements.append((workplaces[index % count], "phone", number))

        for code, equipment_type, number in placements:
            _insert(
                conn,
                "workplace_equipment_data",
                {
                    "workplace_id": workplace_ids[code],
                    "device_id": device_ids[(equipment_type, number)],
                    "valid_from": past,
                    "valid_to": None,
                    "comment": "Демо-данные",
                    "created_by": user,
                },
            )
            created["links"] += 1
            _audit(conn, "workplace_equipment", f"{code}/{equipment_type}",
                   "ATTACH", past, user)

        # --- выдача техники пользователям -----------------------------
        assignments: list[tuple[str, str, str, str]] = []
        for index, number in enumerate(computers):
            assignments.append((logins[index % len(logins)], "pc", number, "owner"))
        for index, number in enumerate(laptops):
            assignments.append(
                (logins[(index + 3) % len(logins)], "laptop", number, "owner")
            )
        for index, number in enumerate(phones):
            assignments.append(
                (logins[(index + 1) % len(logins)], "phone", number, "owner")
            )
        for index, number in enumerate(monitors):
            assignments.append(
                (logins[index % len(logins)], "monitor", number, "owner")
            )
        # Сетевые принтеры: несколько пользователей на одно устройство.
        for index, number in enumerate(printers):
            if index < 2:
                for shift in range(4):
                    assignments.append((
                        logins[(index + shift * 5) % len(logins)],
                        "printer", number, "shared",
                    ))
            else:
                workplace = workplaces[(index * 3) % count]
                responsible = logins[(int(workplace.split("-")[1]) - 1) % len(logins)]
                assignments.append((responsible, "printer", number, "responsible"))

        for login, equipment_type, number, relation in assignments:
            _insert(
                conn,
                "user_equipment_data",
                {
                    "user_id": user_ids[login],
                    "device_id": device_ids[(equipment_type, number)],
                    "relation": relation,
                    "valid_from": past,
                    "valid_to": None,
                    "comment": "Демо-данные",
                    "created_by": user,
                },
            )
            created["assignments"] += 1
            _audit(conn, "user_equipment", f"{login}/{equipment_type}/{number}",
                   "ATTACH", past, user)

        # --- журнал обслуживания: у каждой единицы техники -----------
        job_index = 0
        for (equipment_type, number), device in device_ids.items():
            job_index += 1
            kinds = list(JOB_KINDS)
            if equipment_type == "printer":
                kinds.append("cartridge")
            chosen = rng.sample(kinds, k=2 if len(kinds) >= 2 else 1)
            if equipment_type == "printer" and "cartridge" not in chosen:
                chosen[-1] = "cartridge"
            for offset, kind in enumerate(chosen):
                employee = (job_index + offset) % 2 == 0
                performer = (
                    logins[(job_index + offset) % len(logins)]
                    if employee
                    else f"Сервисный инженер {rng.choice(SURNAMES)}"
                )
                cartridge = ""
                if kind == "cartridge":
                    cartridge = next(
                        (
                            str(row[0])
                            for row in conn.execute(
                                "SELECT c.model FROM devices_data d"
                                " JOIN cartridges c"
                                "   ON c.cartridge_id = d.cartridge_id"
                                " WHERE d.device_id = ? AND d.valid_to IS NULL",
                                (device,),
                            ).fetchall()
                        ),
                        rng.choice(CARTRIDGES),
                    )
                day = parse_iso(past) + timedelta(days=10 + (job_index % 60) + offset * 15)
                _insert(
                    conn,
                    "service_jobs_data",
                    {
                        "device_id": device,
                        "job_date": day.date().isoformat(),
                        "kind": kind,
                        "description": (
                            f"Заменён картридж {cartridge}" if kind == "cartridge"
                            else rng.choice((
                                "Плановое обслуживание",
                                "Чистка и проверка",
                                "Замена расходных материалов",
                                "Диагностика неисправности",
                            ))
                        ),
                        "cost": round(rng.uniform(0, 4500), 2),
                        "performed_by": performer,
                        "performed_by_employee": 1 if employee else 0,
                        "cartridge_model": cartridge or None,
                        "created_at": to_utc_iso(day),
                        "created_by": user,
                    },
                )
                created["maintenance"] += 1
            _audit(conn, "service_jobs", f"{equipment_type}/{number}",
                   "CREATE", past, user)

        # --- история: версии всех записей и перемещения техники -------
        for login in logins:
            created["history"] += _add_status_history(
                conn, "users", "users_data", "login", login,
                moment, past, user, old_comment="Прежняя версия",
            )
        for code in workplaces:
            created["history"] += _add_status_history(
                conn, "workplaces", "workplaces_data", "code", code,
                moment, past, user, old_status="active",
                old_comment="Прежняя версия",
            )
        for index, (equipment_type, number) in enumerate(device_ids):
            # Даты смены статуса распределяем по прошлым дням, чтобы
            # показатели «за 7 дней» в обзоре были правдоподобными.
            if index % 23 == 0:
                days_ago = 2 + (index % 5)
            else:
                days_ago = 15 + (index % 100)
            history_moment = to_utc_iso(
                parse_iso(moment) - timedelta(days=days_ago)
            )
            created["history"] += _add_status_history(
                conn, "devices", "devices_data", "inventory_no", number,
                history_moment, past, user, old_comment="Прежняя версия",
            )
        for index, number in enumerate(printers[:3]):
            if count > 2:
                current_workplace = workplaces[(index * 3) % count]
                old_workplace = workplaces[(index * 3 + 1) % count]
                if old_workplace != current_workplace:
                    created["history"] += _add_moved_printer(
                        conn, current_workplace, old_workplace, number,
                        moment, past, user,
                    )

    logger.info("Созданы демо-данные: %s", created)
    return created


__all__ = ["seed_demo"]
