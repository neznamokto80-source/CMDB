"""Общие фикстуры тестов: временная БД, сервисы, QApplication."""
from __future__ import annotations

import functools
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

# Ключ подписи сеанса для тестов: без ключа веб-служба не запускается.
os.environ.setdefault("CMDB_WEB_SECRET", secrets.token_urlsafe(32))
# Начальный пароль администратора для тестов: генерируется при каждом запуске.
os.environ.setdefault("CMDB_ADMIN_PASSWORD", "Adm-" + secrets.token_urlsafe(18))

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


@pytest.fixture(autouse=True)
def _reset_portal_enabled():
    """Глобальная настройка портала по умолчанию включена для тестов."""
    try:
        from utils.config import load_config

        cfg = load_config()
        cfg.set("portal", "enabled", True)
        cfg.save()
    except Exception:  # noqa: BLE001
        pass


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


@functools.lru_cache(maxsize=1)
def _qt_can_start() -> bool:
    """Можно ли создать QApplication в этой среде (с таймаутом)."""
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from PyQt5.QtWidgets import QApplication; QApplication([])",
            ],
            timeout=8,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return result.returncode == 0


@pytest.fixture(scope="session")
def qapp():
    """Единственный QApplication на всю сессию тестов.

    Без графического сеанса QApplication может зависнуть. Проверяем запуск
    в отдельном процессе с таймаутом и пропускаем Qt-тесты, если он не удался.
    """
    from PyQt5.QtWidgets import QApplication

    if QApplication.instance() is None and not _qt_can_start():
        pytest.skip("Qt недоступен: нет графического сеанса (QApplication не стартует)")

    application = QApplication.instance() or QApplication([])
    from ui.design.dialogs import install_dialog_filter

    install_dialog_filter(application)
    yield application
