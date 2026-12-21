"""
Консольный инструмент CMDB (entry point для сборки --cli).

Команды:
    init-db           создать БД и схему, если файла нет
    demo N            наполнить демо-данными (N рабочих мест)
    stats             показать счётчики актуальных записей
    check             проверить согласованность данных
    export ТАБЛИЦА    выгрузить текущие записи в CSV
    backup            создать копию базы и вложений (для планировщика)
    unlock ЛОГИН      снять блокировку учётной записи
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from db.connection import Database, ensure_database
from services import AppServices
from services.auth_service import AuthService
from services.backup_service import BackupService
from services.consistency_service import ConsistencyService
from utils import secrets_store
from utils.config import ConfigError, ensure_valid_config, load_config
from utils.demo import seed_demo
from utils.export import default_name, export_csv
from utils.fields import FIELDS
from utils.logging import setup_logging

logger = logging.getLogger(__name__)

EXPORT_ENTITIES = ("workplaces", "computers", "printers", "monitors", "links")


def _export_columns(entity: str) -> list[tuple[str, str]]:
    """Колонки CSV для сущности."""
    if entity == "links":
        return [
            ("workplace_code", "Код РМ"),
            ("equipment_type", "Тип"),
            ("equipment_no", "Инвентарный №"),
            ("comment", "Комментарий"),
            ("valid_from", "Действует с"),
        ]
    return [(field.name, field.label) for field in FIELDS[entity]]


def _ensure(database: Database) -> None:
    """Создаёт схему в том движке, с которым открыта база."""
    ensure_database(
        database.path,
        timeout=database.timeout,
        engine=database.engine,
        settings=database.settings,
    )


def cmd_init_db(database: Database, _args) -> int:
    """Создаёт БД и схему."""
    _ensure(database)
    stats = database.stats()
    print(f"БД готова: {database.target}")
    print(
        "Записей: РМ {workplaces}, ПК {computers}, принтеры {printers}, "
        "мониторы {monitors}".format(**stats)
    )
    return 0


def cmd_demo(database: Database, args) -> int:
    """Наполняет БД демонстрационными данными."""
    _ensure(database)
    config = load_config()
    created = seed_demo(database, config.current_user, args.count)
    print("Создано:", ", ".join(f"{key} {value}" for key, value in created.items()))
    return 0


def cmd_stats(database: Database, _args) -> int:
    """Печатает счётчики."""
    stats = database.stats()
    print(f"База данных: {database.target}")
    print(f"Версия схемы: {database.schema_version()}")
    for key, value in stats.items():
        print(f"  {key:12s} {value}")
    return 0


def cmd_check(database: Database, _args) -> int:
    """Проверяет согласованность данных."""
    report = ConsistencyService(database).check()
    if not report:
        print("Нарушений не найдено.")
        return 0
    for item in report:
        print(f"{item['problem']}: {len(item['items'])}")
        for value in item["items"][:20]:
            print(f"    {value}")
    return 1


def cmd_export(database: Database, args) -> int:
    """Выгружает текущие записи в CSV."""
    config = load_config()
    services = AppServices(database, config.current_user)
    if args.entity == "links":
        rows = services.links.list_active()
    else:
        rows = services.entity_service(args.entity).list_current()
    if not rows:
        print("Нет данных для выгрузки.")
        return 1
    path = Path(args.out) if args.out else config.export_dir / default_name(
        args.entity, "csv"
    )
    count = export_csv(
        path, _export_columns(args.entity), rows, config.csv_delimiter, config.csv_encoding
    )
    print(f"Выгружено строк: {count} → {path}")
    return 0


def _flag(value, default: bool = True) -> bool:
    """Флаг из config.json: bool или строка."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "да", "on")


def _backup_service(config, database: Database) -> BackupService:
    """Копии с настройками из config.json."""
    key_setting = str(config.value("security", "backup_key_file", "") or "")
    return BackupService(
        database,
        folder=config.backup_dir / "archives",
        keep_daily=int(config.value("security", "backup_keep_daily", 30) or 30),
        keep_update=int(config.value("security", "backup_keep_update", 5) or 5),
        encrypt=_flag(config.value("security", "backup_encrypt", True)),
        encryption=str(config.value(
            "security", "backup_encryption", "aes"
        ) or "aes"),
        key_file=Path(key_setting) if key_setting else None,
    )


def cmd_backup(database: Database, args) -> int:
    """Создаёт копию базы и вложений: для внешнего планировщика."""
    config = load_config()
    service = _backup_service(config, database)
    kind = str(getattr(args, "kind", "daily") or "daily")
    result = service.create(kind)
    print(f"Копия создана: {result['path']} "
          f"(шифрование: {result.get('encryption', 'none')})")
    return 0


def cmd_unlock(database: Database, args) -> int:
    """Снимает блокировку учётной записи из командной строки."""
    auth = AuthService(database)
    result = auth.unlock_login(str(args.login), actor="cli")
    print(f"Блокировка снята: {result['login']} ({result['role']})")
    if result["only_admin"]:
        print(
            "Внимание: это единственный администратор. "
            "Проверьте, кто пытался войти, и смените пароль."
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Парсер команд консольного режима."""
    parser = argparse.ArgumentParser(prog="cmdb-cli", description="CMDB: консольные операции")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init-db", help="создать БД и схему")

    demo = subparsers.add_parser("demo", help="наполнить демо-данными")
    demo.add_argument("--count", type=int, default=500, help="число рабочих мест")

    subparsers.add_parser("stats", help="счётчики актуальных записей")
    subparsers.add_parser("check", help="проверка согласованности")

    export = subparsers.add_parser("export", help="выгрузить текущие записи в CSV")
    export.add_argument("entity", choices=EXPORT_ENTITIES)
    export.add_argument("--out", help="путь к файлу CSV")

    backup = subparsers.add_parser(
        "backup", help="создать копию базы и вложений"
    )
    backup.add_argument("--kind", choices=("daily", "update"), default="daily")

    unlock = subparsers.add_parser(
        "unlock", help="снять блокировку учётной записи"
    )
    unlock.add_argument("login", help="логин учётной записи")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Запуск консольного режима."""
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    config = load_config()
    try:
        ensure_valid_config(config)
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    setup_logging(
        config.log_dir,
        str(config.value("logging", "level", "INFO")),
        int(config.value("logging", "max_bytes", 2 * 1024 * 1024)),
        int(config.value("logging", "backup_count", 5)),
    )
    secrets_store.log_plaintext_warning(config, logger)

    database = Database(
        config.db_path,
        float(config.value("database", "timeout", 10.0)),
        engine=config.db_engine,
        settings=config.db_settings,
    )
    handlers = {
        "init-db": cmd_init_db,
        "demo": cmd_demo,
        "stats": cmd_stats,
        "check": cmd_check,
        "export": cmd_export,
        "backup": cmd_backup,
        "unlock": cmd_unlock,
    }
    handler = handlers[args.command]
    try:
        return handler(database, args)
    except Exception as exc:  # noqa: BLE001 - консоль: показать текст и код 1
        logger.exception("Ошибка команды %s", args.command)
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    finally:
        database.close()


if __name__ == "__main__":
    raise SystemExit(main())
