"""
Создание тестовой базы данных с автогенерируемыми данными.

Запуск:
    python tools/make_test_db.py
    python tools/make_test_db.py --count 200 --path data/cmdb_test.db

Тестовая БД во внешней СУБД (PostgreSQL, MSSQL, Oracle):
    python tools/make_test_db.py --engine postgresql --host 127.0.0.1 \\
        --port 5432 --name cmdb_test --user postgres --password secret
    python tools/make_test_db.py --engine mssql --host 127.0.0.1 --name cmdb_test
    python tools/make_test_db.py --engine oracle --host 127.0.0.1 --name ORCL \\
        --user system --password secret

Внимание: во внешней базе все таблицы и представления выбранной базы
удаляются и заменяются тестовыми данными. Указывайте отдельную тестовую БД.

Ту же операцию для SQLite можно выполнить из приложения:
«Файл → Сменить базу данных… → Пересоздать тестовую БД».
Для внешней СУБД — кнопка «Создать тестовую БД на сервере».
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.connection import Database  # noqa: E402
from db.dialect import ENGINES, normalize_engine  # noqa: E402
from utils.testdb import (  # noqa: E402
    create_external_test_database,
    create_test_database,
    default_test_db_path,
)


def make_test_db(path: Path = None, count: int = 40) -> dict[str, int]:
    """Пересоздаёт тестовую БД SQLite и печатает счётчики."""
    target = Path(path) if path else default_test_db_path()
    created = create_test_database(target, count)

    database = Database(target)
    try:
        stats = database.stats()
    finally:
        database.close()

    print(f"Тестовая БД: {target}")
    print(f"Создано: {created}")
    print(
        "Актуально: "
        f"пользователей {stats['users']}, рабочих мест {stats['workplaces']}, "
        f"ПК {stats['computers']}, ноутбуков {stats['laptops']}, "
        f"принтеров {stats['printers']}, мониторов {stats['monitors']}, "
        f"телефонов {stats['phones']}, размещений {stats['placement']}, "
        f"выдач {stats['assignment']}, записей журнала {stats['audit']}, "
        f"программ {created.get('software', 0)}, "
        f"лицензий {created.get('licenses', 0)}, "
        f"привязок лицензий {created.get('license_devices', 0)}"
    )
    print("Программы и лицензии: тестовые, ключи вымышленные, для активации не годятся.")
    return created


def make_external_test_db(engine: str, settings: dict, count: int = 40) -> dict[str, int]:
    """Пересоздаёт тестовую БД во внешней СУБД и печатает счётчики."""
    name = normalize_engine(engine)
    created = create_external_test_database(name, settings, count)
    target = settings.get("dsn") or (
        f"{settings.get('host') or 'localhost'}:"
        f"{settings.get('port') or ''}/{settings.get('name') or 'cmdb'}"
    )
    print(f"Тестовая БД {name}: {target}")
    print(f"Создано: {created}")
    print(
        f"Программ {created.get('software', 0)}, "
        f"лицензий {created.get('licenses', 0)}, "
        f"привязок лицензий {created.get('license_devices', 0)}."
    )
    print("Программы и лицензии: тестовые, ключи вымышленные, для активации не годятся.")
    return created


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Тестовая БД CMDB")
    parser.add_argument(
        "--engine", choices=ENGINES, default="sqlite",
        help="тип СУБД: sqlite, postgresql, mssql или oracle",
    )
    parser.add_argument(
        "--path", default=str(default_test_db_path()),
        help="куда записать файл БД SQLite",
    )
    parser.add_argument(
        "--count", type=int, default=40,
        help="число рабочих мест (по умолчанию 40)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="сервер СУБД")
    parser.add_argument("--port", type=int, default=0, help="порт СУБД")
    parser.add_argument("--name", default="cmdb_test", help="имя базы или служба Oracle")
    parser.add_argument("--user", default="", help="пользователь СУБД")
    parser.add_argument("--password", default="", help="пароль СУБД")
    parser.add_argument("--driver", default="", help="драйвер ODBC для MSSQL")
    parser.add_argument("--dsn", default="", help="готовая строка DSN")
    parser.add_argument(
        "--sql-auth", action="store_true",
        help="MSSQL: вход по логину и паролю вместо входа Windows",
    )
    args = parser.parse_args(argv)
    engine = normalize_engine(args.engine)
    if engine == "sqlite":
        make_test_db(Path(args.path), args.count)
        print(f"Открыть: python main.py --db {args.path}")
        return 0

    settings = {
        "host": args.host,
        "port": args.port,
        "name": args.name,
        "user": args.user,
        "password": args.password,
        "driver": args.driver,
        "dsn": args.dsn,
        "windows_auth": False if args.sql_auth else engine == "mssql",
    }
    normalized = normalize_engine(engine)
    if not settings["port"]:
        settings["port"] = {
            "postgresql": 5432, "mssql": 1433, "oracle": 1521,
        }.get(normalized, 0)
    try:
        make_external_test_db(engine, settings, args.count)
    except Exception as exc:  # noqa: BLE001 - показываем причину без трассы
        print(f"Не удалось создать тестовую БД {engine}: {exc}", file=sys.stderr)
        return 1
    print(
        "Дальше: укажите эти сервер, базу и пользователя в окне "
        "«Файл → Сменить базу данных…»."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
