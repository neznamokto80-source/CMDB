"""
Логирование с ротацией в каталог logs/.

Файл называется cmdb_YYYYMMDD.log: дата видна сразу, а рост ограничен
размером max_bytes и числом резервных копий backup_count.
"""
from __future__ import annotations

import faulthandler
import logging
import platform
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from utils.paths import data_dir, is_frozen

# Формат строки журнала: время, уровень, модуль, сообщение.
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)-28s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_log_file: Path | None = None
_crash_handle = None


def log_file_path() -> Path | None:
    """Путь к текущему файлу журнала (None, если логирование не настроено)."""
    return _log_file


def setup_logging(
    log_dir: Path,
    level: str = "INFO",
    max_bytes: int = 2 * 1024 * 1024,
    backup_count: int = 5,
) -> Path:
    """Настраивает корневой логгер и возвращает путь к файлу журнала."""
    global _log_file
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    path = log_dir / f"cmdb_{datetime.now():%Y%m%d}.log"
    _log_file = path

    root = logging.getLogger()
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))

    # Повторная инициализация (например, в тестах) не должна дублировать handlers.
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    file_handler = RotatingFileHandler(
        path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # В собранном EXE консоли нет — выводим только в файл.
    if not is_frozen():
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(formatter)
        root.addHandler(console)

    logging.getLogger(__name__).info("Логирование настроено: %s", path)
    return path


def enable_crash_log(log_dir: Path) -> Path | None:
    """Пишет отчёт о падении интерпретатора в отдельный файл.

    Без этого жёсткое падение (access violation в Qt или в DLL) не оставляет
    в журнале ни одной строки. faulthandler печатает стек Python в момент
    аварии.
    """
    global _crash_handle
    try:
        path = Path(log_dir) / f"cmdb_crash_{datetime.now():%Y%m%d}.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        _crash_handle = path.open("a", encoding="utf-8")
        faulthandler.enable(file=_crash_handle, all_threads=True)
        logging.getLogger(__name__).info("Перехват падений включён: %s", path)
        return path
    except Exception as exc:  # noqa: BLE001 - диагностика не должна мешать запуску
        logging.getLogger(__name__).warning("Не удалось включить перехват падений: %s", exc)
        return None


def log_environment() -> None:
    """Пишет в журнал окружение: ОС, Python, PyQt, каталог приложения."""
    logger = logging.getLogger(__name__)
    logger.info(
        "Окружение: ОС %s %s; Python %s; собранный EXE: %s; каталог: %s",
        platform.system(),
        platform.release(),
        platform.python_version(),
        is_frozen(),
        data_dir(),
    )
    try:
        from PyQt5.QtCore import QT_VERSION_STR, PYQT_VERSION_STR

        logger.info("Qt %s, PyQt %s", QT_VERSION_STR, PYQT_VERSION_STR)
    except Exception as exc:  # noqa: BLE001
        logger.warning("PyQt5 недоступен: %s", exc)
