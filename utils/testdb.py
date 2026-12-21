"""
Тестовая база данных: создание и путь по умолчанию.

Используется из GUI (меню «Файл → Сменить базу данных») и из скрипта
tools/make_test_db.py, чтобы поведение было одинаковым.
"""
from __future__ import annotations

import logging
from pathlib import Path

from db.attrs import ensure_attribute_layer
from db.connection import Database, ensure_database, ensure_external_database
from db.dialect import normalize_engine
from db.external import connect_external
from db.introspect import list_tables, list_views
from services.auth_service import AuthService
from utils.demo import seed_demo
from utils.paths import app_dir

logger = logging.getLogger(__name__)

#: Черновики в тестовой базе: вид техники, сколько и какие поля заполнены.
DRAFT_DEVICES = (
    ("computers", 5, {"model": "Dell OptiPlex 7010", "status": "active"}),
    ("laptops", 3, {"model": "Lenovo ThinkPad T14", "status": "active"}),
    ("monitors", 2, {"model": "Dell P2419H", "status": "storage"}),
    ("printers", 1, {"model": "HP LaserJet Pro M404dn", "status": "repair"}),
    ("phones", 1, {"model": "Yealink T31P", "status": "storage"}),
)

#: Программы и лицензии для тестовой базы. Данные вымышленные: ключи
#: показывают формат, их нельзя использовать для настоящей активации.
DEMO_SOFTWARE = (
    {
        "name": "Windows 11 Pro", "vendor": "Microsoft", "kind": "os",
        "notes": "Тестовая лицензия. Ключ вымышленный.",
        "license_key": "TEST-WIN11-0000-0000-0000", "seats": 20,
        "valid_until": "31/12/2027", "purchase_date": "15/01/2026",
        "license_notes": "Корпоративная лицензия на тестовые ПК.",
        "assign": ("pc", 10),
    },
    {
        "name": "Microsoft 365 Business", "vendor": "Microsoft",
        "kind": "office", "notes": "Тестовый пакет офисных программ.",
        "license_key": "TEST-M365-0000-0000-0000", "seats": 15,
        "valid_until": "30/06/2027", "purchase_date": "01/02/2026",
        "license_notes": "Подписка на 15 мест.",
        "assign": ("pc", 5),
    },
    {
        "name": "Kaspersky Endpoint Security", "vendor": "Лаборатория Касперского",
        "kind": "antivirus", "notes": "Защита рабочих станций.",
        "license_key": "TEST-KES-0000-0000-0000", "seats": 15,
        "valid_until": "31/12/2025", "purchase_date": "01/12/2024",
        "license_notes": "Срок истёк: пример напоминания о продлении.",
        "assign": ("laptop", 3),
    },
    {
        "name": "7-Zip", "vendor": "Igor Pavlov", "kind": "utility",
        "notes": "Свободная программа, лицензия не требуется.",
        "license_key": "", "seats": 0, "valid_until": "",
        "purchase_date": "", "license_notes": "",
        "assign": None,
    },
    {
        "name": "LibreOffice", "vendor": "The Document Foundation",
        "kind": "office", "notes": "Свободный офисный пакет.",
        "license_key": "", "seats": 0, "valid_until": "",
        "purchase_date": "", "license_notes": "",
        "assign": None,
    },
)


def default_test_db_path() -> Path:
    """Путь тестовой БД: data/cmdb_test.db рядом с приложением."""
    return app_dir() / "data" / "cmdb_test.db"


def create_test_database(path: Path | str, count: int = 40) -> dict[str, int]:
    """Пересоздаёт файл тестовой БД и наполняет его демо-данными."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
        logger.info("Старая тестовая БД удалена: %s", target)
    ensure_database(target)

    database = Database(target)
    try:
        created = seed_demo(database, "demo", count)
        # Демо-данные пишутся напрямую в таблицы, поэтому слой атрибутов
        # наполняется отдельно: иначе справочники остались бы пустыми.
        ensure_attribute_layer(database.connection())
        created.update(_seed_software(database))
        created["admin_devices"] = _seed_admin_equipment(database)
        created["drafts"] = _seed_drafts(database)
        # В тестовой базе одна учётная запись — администратор admin.
        # Пароль пустой: при первом входе приложение потребует его задать.
        AuthService(database).ensure_bootstrap()
        _link_admin_account(database)
        logger.info("Тестовая БД создана: %s, записей %s", target, created)
        return created
    finally:
        database.close()


def create_external_test_database(
    engine: str,
    settings: dict,
    count: int = 40,
    drop_existing: bool = True,
) -> dict[str, int]:
    """Пересоздаёт тестовую базу во внешней СУБД (PostgreSQL, MSSQL, Oracle).

    Внимание: при drop_existing=True все таблицы и представления выбранной
    базы удаляются. Используйте только отдельную тестовую базу.
    """
    name = normalize_engine(engine)
    if name == "sqlite":
        return create_test_database(default_test_db_path(), count)
    settings = dict(settings or {})
    if not settings.get("host") and not settings.get("dsn"):
        raise ValueError("Укажите сервер (host) или DSN для внешней СУБД.")
    _ensure_external_database_exists(name, settings)
    if drop_existing:
        _drop_external_objects(name, settings)
    ensure_external_database(name, settings)
    database = Database(
        app_dir() / "data", engine=name, settings=settings
    )
    try:
        created = seed_demo(database, "demo", count)
        ensure_attribute_layer(database.connection())
        created.update(_seed_software(database))
        created["admin_devices"] = _seed_admin_equipment(database)
        created["drafts"] = _seed_drafts(database)
        AuthService(database).ensure_bootstrap()
        _link_admin_account(database)
        logger.info("Тестовая БД %s создана: записей %s", name, created)
        return created
    finally:
        database.close()


def _ensure_external_database_exists(engine: str, settings: dict) -> None:
    """Создаёт отдельную базу в PostgreSQL или MSSQL, если её ещё нет.

    Рабочие базы не удаляются и не изменяются: только создаётся новая,
    если базы с указанным именем нет.
    """
    if engine not in ("postgresql", "mssql") or settings.get("dsn"):
        return
    target = str(settings.get("name") or "cmdb")
    admin = dict(settings)
    admin["name"] = "postgres" if engine == "postgresql" else "master"
    conn = connect_external(engine, admin, timeout=15.0)
    try:
        if engine == "postgresql":
            exists = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = ?", (target,)
            ).fetchone()
        else:
            exists = conn.execute(
                "SELECT 1 FROM sys.databases WHERE name = ?", (target,)
            ).fetchone()
        if exists is not None:
            return
        quoted = '"' + target.replace('"', '""') + '"'
        conn.execute(f"CREATE DATABASE {quoted}")
        logger.info("Создана база %s: %s", engine, target)
    finally:
        conn.close()


def _drop_external_objects(engine: str, settings: dict) -> None:
    """Удаляет таблицы и представления во внешней базе перед пересозданием."""
    conn = connect_external(engine, settings, timeout=15.0)
    try:
        if engine == "mssql":
            # SQL Server не удаляет таблицу, на которую ссылается FOREIGN KEY.
            try:
                keys = conn.execute(
                    "SELECT OBJECT_NAME(parent_object_id), name"
                    " FROM sys.foreign_keys"
                ).fetchall()
                for parent, name in keys:
                    conn.execute(
                        f'ALTER TABLE "{parent}" DROP CONSTRAINT "{name}"'
                    )
            except Exception as exc:  # noqa: BLE001 - удаление всё равно попробуем
                logger.warning("Не удалось удалить внешние ключи: %s", exc)
        views = list(list_views(conn))
        tables = list(list_tables(conn))
        for view in views:
            quoted = '"' + str(view).replace('"', '""') + '"'
            try:
                conn.execute(f"DROP VIEW {quoted}")
            except Exception:  # noqa: BLE001 - представление могло зависеть от таблицы
                pass
        for table in tables:
            quoted = '"' + str(table).replace('"', '""') + '"'
            try:
                if engine == "postgresql":
                    conn.execute(f"DROP TABLE IF EXISTS {quoted} CASCADE")
                elif engine == "oracle":
                    conn.execute(f"DROP TABLE {quoted} CASCADE CONSTRAINTS")
                else:
                    conn.execute(f"DROP TABLE IF EXISTS {quoted}")
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось удалить таблицу %s: %s", table, exc)
    finally:
        conn.close()


def _seed_software(database: Database) -> dict[str, int]:
    """Добавляет в тестовую базу программы, лицензии и привязку к технике."""
    from services.license_service import LicenseService

    service = LicenseService(database, user="demo")
    created = {"software": 0, "licenses": 0, "license_devices": 0}
    for item in DEMO_SOFTWARE:
        try:
            software_id = service.add_software(
                item["name"], item.get("vendor", ""), item.get("kind", "other"),
                item.get("notes", ""), user="demo",
            )
        except Exception as exc:  # noqa: BLE001 - повторный запуск на той же базе
            logger.info("Программа %s не добавлена: %s", item["name"], exc)
            continue
        created["software"] += 1
        if not item.get("license_key") and not item.get("seats"):
            continue
        license_id = service.add_license(
            software_id,
            license_key=item.get("license_key", ""),
            seats=int(item.get("seats") or 0),
            valid_until=item.get("valid_until", ""),
            purchase_date=item.get("purchase_date", ""),
            notes=item.get("license_notes", ""),
            user="demo",
        )
        created["licenses"] += 1
        target = item.get("assign")
        if not target:
            continue
        device_type, amount = target
        numbers = service.device_numbers(device_type)
        for number in numbers[:int(amount)]:
            try:
                service.assign(license_id, device_type, number, user="demo")
                created["license_devices"] += 1
            except Exception as exc:  # noqa: BLE001
                logger.info("Лицензия не назначена на %s: %s", number, exc)
    return created


def _seed_admin_equipment(database: Database) -> int:
    """Техника для admin: пользователь в справочнике и выданные ему ПК.

    Логин учётной записи admin при создании тикета находит эту запись,
    поэтому его техника в списке инвентарных номеров отмечена заранее.
    """
    from services.assignment_service import AssignmentService
    from services.license_service import LicenseService
    from services.user_service import UserService

    users = UserService(database, user="demo")
    if users.get_current("admin") is None:
        try:
            users.create({
                "login": "admin",
                "fio": "Администратор Системы",
                "position": "Системный администратор",
                "department": "Отдел ИТ",
                "status": "active",
            }, user="demo")
        except Exception as exc:  # noqa: BLE001 - запись могла уже быть
            logger.info("Пользователь admin не добавлен: %s", exc)
    numbers = LicenseService(database, user="demo").device_numbers("pc")[:2]
    assignments = AssignmentService(database, user="demo")
    attached = 0
    for number in numbers:
        if assignments.repo.get_active("admin", "pc", number) is not None:
            continue
        try:
            assignments.attach(
                "admin", "pc", number, "owner",
                "Тестовая техника администратора", "demo",
            )
            attached += 1
        except Exception as exc:  # noqa: BLE001 - тестовая БД не должна падать
            logger.info("Техника %s не выдана admin: %s", number, exc)
    return attached


def _link_admin_account(database: Database) -> None:
    """Привязывает учётную запись admin к пользователю справочника admin."""
    row = database.query_one(
        "SELECT user_id FROM users WHERE login = 'admin' AND valid_to IS NULL"
    )
    if row is None:
        return
    database.execute(
        "UPDATE app_users SET user_id = ? WHERE login = 'admin'"
        " AND (user_id IS NULL OR user_id = 0)",
        (int(row["user_id"]),),
    )


def _seed_drafts(database: Database) -> int:
    """Добавляет в тестовую базу несколько черновиков техники."""
    from services import AppServices

    services = AppServices(database, user="demo")
    created = 0
    for entity, amount, fields in DRAFT_DEVICES:
        service = services.entity_service(entity)
        for _ in range(amount):
            service.create(dict(fields), "demo", draft=True)
            created += 1
    return created


def ensure_test_database(path: Path | str | None = None, count: int = 40) -> Path:
    """Возвращает тестовую БД; если файла нет — создаёт его."""
    target = Path(path) if path else default_test_db_path()
    if not target.exists():
        create_test_database(target, count)
    return target
