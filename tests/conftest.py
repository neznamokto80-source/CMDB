"""Общие фикстуры тестов: временная БД, сервисы, QApplication."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Ключ подписи сеанса для тестов: без ключа веб-служба не запускается.
os.environ.setdefault("CMDB_WEB_SECRET", "test-secret-key-0123456789abcdef")

# Корень проекта в sys.path: тесты запускаются и из каталога tests/.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.connection import Database, ensure_database  # noqa: E402
from services import AppServices  # noqa: E402


@pytest.fixture(autouse=True)
def _no_real_antivirus(monkeypatch):
    """Тесты не запускают настоящий антивирус: долго и зависит от машины."""
    from services import antivirus

    # Антивируса нет: проверка сразу даёт статус «не проверен».
    monkeypatch.setattr(antivirus, "find_scanner", lambda: None)


@pytest.fixture()
def database(tmp_path):
    """Новая БД в временном каталоге со полной схемой."""
    path = tmp_path / "cmdb.db"
    ensure_database(path)
    db = Database(path)
    yield db
    db.close()


@pytest.fixture()
def services(database):
    """Сервисы, привязанные к временной БД."""
    return AppServices(database, user="tester", lenient_codes=False, table_limit=500)


@pytest.fixture(scope="session")
def qapp():
    """Единственный QApplication на всю сессию тестов."""
    from PyQt5.QtWidgets import QApplication

    application = QApplication.instance() or QApplication([])
    yield application
