"""
Генератор демонстрационных данных.

Создаёт согласованный набор: справочник пользователей, рабочие места,
ПК, ноутбуки, принтеры, мониторы, телефоны, размещение техники на РМ,
выдачу техники пользователям, несколько исторических версий и записей
журнала. Используется для тестовой БД и флага --seed-demo.

Запуск: python tools/make_test_db.py  или  python main.py --seed-demo 500.
Все строки пишутся в одной транзакции — либо весь набор, либо ничего.
"""
from __future__ import annotations

import logging
import random
from datetime import timedelta

from db.connection import Database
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
    "Отдел ИТ", "Бухгалтерия", "Отдел кадров", "Производственный отдел",
    "Отдел продаж", "Администрация",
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
CARTRIDGES = ("CF259A", "TK-1170", "Cartridge 057")
MONITOR_MODELS = ("Dell P2419H", "AOC 24B2XH", "Samsung S24R350", "LG 24MK430H")
DIAGONALS = (21.5, 23.8, 24.0, 27.0)
PHONE_MODELS = ("Yealink T31P", "Cisco 7821", "Avaya 1608-I", "Panasonic KX-TS880")
# Статусы демо-данных по областям применения справочника: техника,
# пользователи и рабочие места (для РМ — только статусы «любого объекта»).
STATUSES = ("active", "active", "active", "repair", "storage")
USER_STATUSES = ("active", "active", "active", "works", "fired")
WORKPLACE_STATUSES = ("active",)


def _fio(rng: random.Random) -> str:
    """Случайное ФИО в формате «Фамилия Имя Отчество»."""
    return f"{rng.choice(SURNAMES)} {rng.choice(NAMES)} {rng.choice(PATRONYMICS)}"


def _audit(conn, table_name: str, key: str, action: str, moment: str,
           user: str) -> None:
    """Запись журнала действий."""
    conn.execute(
        "INSERT INTO audit_log(table_name, business_key, action, changed_at,"
        " changed_by, details) VALUES (?,?,?,?,?,NULL)",
        (table_name, key, action, moment, user),
    )


def _add_status_history(conn, table: str, key_column: str, key: str,
                        new_status: str, moment: str, past: str,
                        user: str) -> int:
    """Создаёт историческую версию: статус изменился с прежнего на новый.

    Первая версия получает valid_from = past и valid_to = moment, вторая —
    valid_from = moment. Интервалы стыкуются без пересечений.
    """
    row = conn.execute(
        f"SELECT * FROM {table} WHERE {key_column} = ? AND valid_to IS NULL", (key,)
    ).fetchone()
    if row is None:
        return 0
    columns = [item[0] for item in conn.execute(f"SELECT * FROM {table} LIMIT 0").description]
    data = dict(row)
    conn.execute(
        f"UPDATE {table} SET valid_from = ?, valid_to = ? WHERE row_id = ?",
        (past, moment, int(row["row_id"])),
    )
    data["valid_from"] = moment
    data["valid_to"] = None
    data["status"] = new_status
    target = [name for name in columns if name != "row_id"]
    conn.execute(
        f"INSERT INTO {table}({', '.join(target)})"
        f" VALUES ({', '.join('?' for _ in target)})",
        [data[name] for name in target],
    )
    _audit(conn, table, key, "UPDATE", moment, user)
    return 1


def _add_moved_printer(conn, workplace_a: str, workplace_b: str, printer_no: str,
                       moment: str, past: str, user: str) -> int:
    """История перемещения принтера с РМ B на РМ A."""
    conn.execute(
        "INSERT INTO workplace_equipment(workplace_code, equipment_type, equipment_no,"
        " valid_from, valid_to, comment, created_by)"
        " VALUES (?,?,?,?,?,?,?)",
        (workplace_b, "printer", printer_no, past, moment,
         "Прежнее размещение", user),
    )
    conn.execute(
        "UPDATE workplace_equipment SET comment = ?"
        " WHERE equipment_type = 'printer' AND equipment_no = ? AND valid_to IS NULL",
        ("Перемещён на новое РМ", printer_no),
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
    count = max(1, int(count))

    created = {
        "users": 0, "workplaces": 0, "computers": 0, "laptops": 0,
        "printers": 0, "monitors": 0, "phones": 0,
        "links": 0, "assignments": 0, "history": 0,
    }

    with database.transaction() as conn:
        existing = conn.execute(
            "SELECT COUNT(*) FROM workplaces WHERE valid_to IS NULL"
        ).fetchone()[0]
        if existing:
            logger.info("Демо-данные не созданы: в БД уже %s РМ", existing)
            return created

        # --- пользователи ---------------------------------------------
        user_count = min(60, max(6, count // 2 + 2))
        logins: list[str] = []
        for index in range(1, user_count + 1):
            login = f"user{index:03d}"
            fio = _fio(rng)
            conn.execute(
                "INSERT INTO users(login, fio, position, department, phone, email,"
                " status, valid_from, valid_to, created_by)"
                " VALUES (?,?,?,?,?,?,?,?,NULL,?)",
                (
                    login,
                    fio,
                    rng.choice(POSITIONS),
                    rng.choice(DEPARTMENTS),
                    f"+7 (900) {index:03d}-{index % 100:02d}-00",
                    f"{login}@example.ru",
                    rng.choice(USER_STATUSES),
                    past,
                    user,
                ),
            )
            logins.append(login)
            created["users"] += 1
            _audit(conn, "users", login, "CREATE", past, user)

        # --- рабочие места --------------------------------------------
        workplaces: list[str] = []
        for index in range(1, count + 1):
            code = f"РМ-{index:04d}"
            conn.execute(
                "INSERT INTO workplaces(code, location, user_login, status,"
                " valid_from, valid_to, created_by) VALUES (?,?,?,?,?,NULL,?)",
                (
                    code,
                    rng.choice(LOCATIONS),
                    logins[(index - 1) % len(logins)],
                    rng.choice(WORKPLACE_STATUSES),
                    past,
                    user,
                ),
            )
            workplaces.append(code)
            created["workplaces"] += 1
            _audit(conn, "workplaces", code, "CREATE", past, user)

        # --- компьютеры -----------------------------------------------
        computers: list[str] = []
        for index in range(1, count + 1):
            number = f"INV-PC-{index:04d}"
            ip = f"192.168.{index // 250 + 1}.{index % 250 + 10}"
            conn.execute(
                "INSERT INTO devices(device_type, inventory_no, name, model, cpu, ram_gb, disk_gb,"
                " os, ip, serial_no, status, valid_from, valid_to, created_by)"
                " VALUES ('pc',?,?,?,?,?,?,?,?,?,?,?,NULL,?)",
                (
                    number,
                    f"ПК {rng.choice(SURNAMES)}",
                    rng.choice(PC_MODELS),
                    rng.choice(CPU_MODELS),
                    rng.choice((8, 16, 32)),
                    rng.choice((256, 512, 1024)),
                    rng.choice(OS_LIST),
                    ip,
                    f"SN-PC{index:08d}",
                    rng.choice(STATUSES),
                    past,
                    user,
                ),
            )
            computers.append(number)
            created["computers"] += 1
            _audit(conn, "computers", number, "CREATE", past, user)

        # --- ноутбуки -------------------------------------------------
        laptop_count = max(2, count // 4)
        laptops: list[str] = []
        for index in range(1, laptop_count + 1):
            number = f"INV-LT-{index:04d}"
            conn.execute(
                "INSERT INTO devices(device_type, inventory_no, name, model, cpu, ram_gb, disk_gb, os,"
                " ip, serial_no, status, valid_from, valid_to, created_by)"
                " VALUES ('laptop',?,?,?,?,?,?,?,?,?,?,?,NULL,?)",
                (
                    number,
                    f"NB {rng.choice(SURNAMES)}",
                    rng.choice(LAPTOP_MODELS),
                    rng.choice(CPU_MODELS),
                    rng.choice((8, 16, 32)),
                    rng.choice((256, 512, 1024)),
                    rng.choice(OS_LIST),
                    f"192.168.20.{index % 250 + 10}",
                    f"LT{index:08d}",
                    rng.choice(STATUSES),
                    past,
                    user,
                ),
            )
            laptops.append(number)
            created["laptops"] += 1
            _audit(conn, "laptops", number, "CREATE", past, user)

        # --- принтеры -------------------------------------------------
        printer_count = max(2, count // 3)
        printers: list[str] = []
        for index in range(1, printer_count + 1):
            number = f"INV-PR-{index:04d}"
            conn.execute(
                "INSERT INTO devices(device_type, inventory_no, model, ip, cartridge_model,"
                " status, valid_from, valid_to, created_by)"
                " VALUES ('printer',?,?,?,?,?,?,NULL,?)",
                (
                    number,
                    rng.choice(PRINTER_MODELS),
                    f"192.168.30.{index % 250 + 10}",
                    rng.choice(CARTRIDGES),
                    "active",
                    past,
                    user,
                ),
            )
            printers.append(number)
            created["printers"] += 1
            _audit(conn, "printers", number, "CREATE", past, user)

        # --- мониторы -------------------------------------------------
        monitor_count = count + max(1, count // 5)
        monitors: list[str] = []
        for index in range(1, monitor_count + 1):
            number = f"INV-MN-{index:04d}"
            conn.execute(
                "INSERT INTO devices(device_type, inventory_no, model, diagonal, serial_no,"
                " status, valid_from, valid_to, created_by)"
                " VALUES ('monitor',?,?,?,?,?,?,NULL,?)",
                (
                    number,
                    rng.choice(MONITOR_MODELS),
                    rng.choice(DIAGONALS),
                    f"SN{index:08d}",
                    rng.choice(STATUSES),
                    past,
                    user,
                ),
            )
            monitors.append(number)
            created["monitors"] += 1
            _audit(conn, "monitors", number, "CREATE", past, user)

        # --- телефоны -------------------------------------------------
        phone_count = max(2, count // 2)
        phones: list[str] = []
        for index in range(1, phone_count + 1):
            number = f"INV-PH-{index:04d}"
            conn.execute(
                "INSERT INTO devices(device_type, inventory_no, model, phone_number, imei, status,"
                " valid_from, valid_to, created_by)"
                " VALUES ('phone',?,?,?,?,?,?,NULL,?)",
                (
                    number,
                    rng.choice(PHONE_MODELS),
                    f"+7 (495) {100 + index % 800:03d}-{index % 100:02d}-00",
                    f"{350000000000000 + index:015d}",
                    rng.choice(STATUSES),
                    past,
                    user,
                ),
            )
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
            if index % 2 == 0:
                placements.append((workplaces[(index * 5) % count], "laptop", number))

        for code, equipment_type, number in placements:
            conn.execute(
                "INSERT INTO workplace_equipment(workplace_code, equipment_type,"
                " equipment_no, valid_from, valid_to, comment, created_by)"
                " VALUES (?,?,?,?,NULL,?,?)",
                (code, equipment_type, number, past, "Демо-данные", user),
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
            conn.execute(
                "INSERT INTO user_equipment(user_login, equipment_type, equipment_no,"
                " relation, valid_from, valid_to, comment, created_by)"
                " VALUES (?,?,?,?,?,NULL,?,?)",
                (login, equipment_type, number, relation, past, "Демо-данные", user),
            )
            created["assignments"] += 1
            _audit(conn, "user_equipment", f"{login}/{equipment_type}/{number}",
                   "ATTACH", past, user)

        # --- история: смена статуса и перемещение техники -------------
        for index, code in enumerate(workplaces):
            if index % 10 == 0:
                created["history"] += _add_status_history(
                    conn, "workplaces", "code", code, "active", moment, past, user
                )
        for index, number in enumerate(computers):
            if index % 7 == 0:
                created["history"] += _add_status_history(
                    conn, "devices", "inventory_no", number, "active", moment, past, user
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
