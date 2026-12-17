"""
Тестовая база данных: создание и путь по умолчанию.

Используется из GUI (меню «Файл → Сменить базу данных») и из скрипта
tools/make_test_db.py, чтобы поведение было одинаковым.
"""
from __future__ import annotations

import logging
from pathlib import Path

from db.attrs import ensure_attribute_layer
from db.connection import Database, ensure_database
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
        created["drafts"] = _seed_drafts(database)
        # В тестовой базе одна учётная запись — администратор admin.
        # Пароль пустой: при первом входе приложение потребует его задать.
        AuthService(database).ensure_bootstrap()
        logger.info("Тестовая БД создана: %s, записей %s", target, created)
        return created
    finally:
        database.close()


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
