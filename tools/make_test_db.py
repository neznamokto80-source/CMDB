"""
Создание тестовой базы данных с автогенерируемыми данными.

Запуск:
    python tools/make_test_db.py
    python tools/make_test_db.py --count 200 --path data/cmdb_test.db

Скрипт пересоздаёт файл: удаляет старый, применяет схему и наполняет её
демонстрационными данными (пользователи, рабочие места, вся техника,
связи, история, журнал). Результат — готовый файл data/cmdb_test.db,
который входит в поставку проекта.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.connection import Database, ensure_database  # noqa: E402
from utils.demo import seed_demo  # noqa: E402

DEFAULT_PATH = ROOT / "data" / "cmdb_test.db"


def make_test_db(path: Path = DEFAULT_PATH, count: int = 40) -> dict[str, int]:
    """Пересоздаёт тестовую БД и возвращает счётчики созданных записей."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    ensure_database(path)

    database = Database(path)
    try:
        created = seed_demo(database, "demo", count)
        stats = database.stats()
        print(f"Тестовая БД: {path}")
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
    finally:
        database.close()


def main(argv: list[str] | None = None) -> int:
    """Разбор аргументов и создание файла."""
    parser = argparse.ArgumentParser(description="Тестовая БД CMDB")
    parser.add_argument(
        "--path", default=str(DEFAULT_PATH), help="куда записать файл БД"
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
