"""
Демонстрационные данные.

Набор согласован: у каждого ПК есть рабочее место, часть техники выдана
пользователям, у нескольких принтеров есть история перемещения. Данные
пишутся в нормализованные таблицы: текст реквизита сохраняется как номер
значения в attr-таблице, связи — как номера записей.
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

#: Числовые реквизиты: остаются колонками, а не строками справочника.
NUMERIC_FIELDS = ("ram_gb", "disk_gb", "diagonal", "page_count")
#: Дата и текст — тоже колонки таблицы записи.
PLAIN_FIELDS = (
    "manufacture_date", "inventory_date", "decommissioned_on", "warranty_until",
)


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
        "valid_from": moment,
        "valid_to": None,
        "created_by": user,
    }
    _insert(conn, "workplaces_data", row)


def _insert_device(conn, device_id: int, kind: str, number: str, values: dict,
                   status: str, moment: str, user: str) -> None:
    """Техника: один вид устройства в общей таблице."""
    mapping = FIELD_ATTRS.get(kind, {})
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
        if field in NUMERIC_FIELDS or field in PLAIN_FIELDS:
            row[field] = value
        elif field in mapping:
            row[f"{field}_attr_id"] = _value(conn, mapping[field], value, kind,
                                            moment, user)
    _insert(conn, "devices_data", row)


def _add_status_history(conn, view: str, base: str, key_column: str, key: str,
                        new_status: str, moment: str, past: str,
                        user: str) -> int:
    """Создаёт историческую версию: статус изменился с прежнего на новый.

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
    conn.execute(
        f"UPDATE {base} SET valid_from = ?, valid_to = ? WHERE row_id = ?",
        (past, moment, int(row[0])),
    )
    data["valid_from"] = moment
    data["valid_to"] = None
    data["status"] = new_status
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
        user_ids: dict[str, int] = {}
        for index in range(1, user_count + 1):
            login = f"user{index:03d}"
            fio = _fio(rng)
            phone = f"+7 (900) {index:03d}-{index % 100:02d}-00"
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
                    "status": rng.choice(USER_STATUSES),
                },
                past,
                user,
            )
            logins.append(login)
            user_ids[login] = index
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
                    "location": rng.choice(LOCATIONS),
                    "user_login": logins[(index - 1) % len(logins)],
                    "status": rng.choice(WORKPLACE_STATUSES),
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
        next_device = 1

        computers: list[str] = []
        for index in range(1, count + 1):
            number = f"INV-PC-{index:04d}"
            _insert_device(
                conn, next_device, "pc", number,
                {
                    "name": f"ПК {rng.choice(SURNAMES)}",
                    "model": rng.choice(PC_MODELS),
                    "cpu": rng.choice(CPU_MODELS),
                    "ram_gb": rng.choice((8, 16, 32)),
                    "disk_gb": rng.choice((256, 512, 1024)),
                    "os": rng.choice(OS_LIST),
                    "ip": f"192.168.{index // 250 + 1}.{index % 250 + 10}",
                    "serial_no": f"SN-PC{index:08d}",
                },
                rng.choice(STATUSES), past, user,
            )
            device_ids[("pc", number)] = next_device
            next_device += 1
            computers.append(number)
            created["computers"] += 1
            _audit(conn, "computers", number, "CREATE", past, user)

        laptop_count = max(2, count // 4)
        laptops: list[str] = []
        for index in range(1, laptop_count + 1):
            number = f"INV-LT-{index:04d}"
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
                },
                rng.choice(STATUSES), past, user,
            )
            device_ids[("laptop", number)] = next_device
            next_device += 1
            laptops.append(number)
            created["laptops"] += 1
            _audit(conn, "laptops", number, "CREATE", past, user)

        printer_count = max(2, count // 3)
        printers: list[str] = []
        for index in range(1, printer_count + 1):
            number = f"INV-PR-{index:04d}"
            _insert_device(
                conn, next_device, "printer", number,
                {
                    "model": rng.choice(PRINTER_MODELS),
                    "ip": f"192.168.30.{index % 250 + 10}",
                    "cartridge_model": rng.choice(CARTRIDGES),
                },
                "active", past, user,
            )
            device_ids[("printer", number)] = next_device
            next_device += 1
            printers.append(number)
            created["printers"] += 1
            _audit(conn, "printers", number, "CREATE", past, user)

        monitor_count = count + max(1, count // 5)
        monitors: list[str] = []
        for index in range(1, monitor_count + 1):
            number = f"INV-MN-{index:04d}"
            _insert_device(
                conn, next_device, "monitor", number,
                {
                    "model": rng.choice(MONITOR_MODELS),
                    "diagonal": rng.choice(DIAGONALS),
                    "serial_no": f"SN{index:08d}",
                },
                rng.choice(STATUSES), past, user,
            )
            device_ids[("monitor", number)] = next_device
            next_device += 1
            monitors.append(number)
            created["monitors"] += 1
            _audit(conn, "monitors", number, "CREATE", past, user)

        phone_count = max(2, count // 2)
        phones: list[str] = []
        for index in range(1, phone_count + 1):
            number = f"INV-PH-{index:04d}"
            _insert_device(
                conn, next_device, "phone", number,
                {
                    "model": rng.choice(PHONE_MODELS),
                    "phone_number": f"+7 (495) {100 + index % 800:03d}-{index % 100:02d}-00",
                    "imei": f"{350000000000000 + index:015d}",
                },
                rng.choice(STATUSES), past, user,
            )
            device_ids[("phone", number)] = next_device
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
            if index % 2 == 0:
                placements.append((workplaces[(index * 5) % count], "laptop", number))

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

        # --- история: смена статуса и перемещение техники -------------
        for index, code in enumerate(workplaces):
            if index % 10 == 0:
                created["history"] += _add_status_history(
                    conn, "workplaces", "workplaces_data", "code", code,
                    "active", moment, past, user,
                )
        for index, number in enumerate(computers):
            if index % 7 == 0:
                created["history"] += _add_status_history(
                    conn, "devices", "devices_data", "inventory_no", number,
                    "active", moment, past, user,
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
