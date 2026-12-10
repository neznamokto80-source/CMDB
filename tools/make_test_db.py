"""
Создание тестовой базы данных с автогенерируемыми данными.

Запуск:
    python tools/make_test_db.py
    python tools/make_test_db.py --count 200 --path data/cmdb_test.db

Ту же операцию можно выполнить из приложения:
«Файл → Сменить базу данных… → Пересоздать тестовую БД».
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.connection import Database  # noqa: E402
from utils.testdb import create_test_database, default_test_db_path  # noqa: E402


def make_test_db(path: Path = None, count: int = 40) -> dict[str, int]:
    """Пересоздаёт тестовую БД и печатает счётчики."""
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
        f"выдач {stats['assignment']}, записей журнала {stats['audit']}"
    )
    return created


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Тестовая БД CMDB")
    parser.add_argument(
        "--path", default=str(default_test_db_path()), help="куда записать файл БД"
    )
    parser.add_argument(
        "--count", type=int, default=40, help="число рабочих мест (по умолчанию 40)"
    )
    args = parser.parse_args(argv)

    make_test_db(Path(args.path), args.count)
    print(f"Открыть: python main.py --db {args.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
