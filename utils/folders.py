"""
Проверка прав папок при старте.

Требование ИБ: папка приложения — только чтение, папка базы — чтение и
запись. Если в папку базы писать нельзя, работа невозможна: приложение
останавливается с понятным сообщением.

Папка приложения на практике бывает записываемой: рядом лежит `config.json`,
логи и сборка EXE. Поэтому по умолчанию это предупреждение в журнале, а
жёсткий отказ включает настройка `security.require_readonly_app_dir`.
"""
from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)


def is_writable(folder: Path) -> bool:
    """Можно ли создать файл в папке."""
    folder = Path(folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix=".cmdb_check_", dir=str(folder))
        os.close(handle)
        os.unlink(name)
        return True
    except OSError:
        return False


def check_folders(app_dir: Path, db_path: Path,
                  require_readonly_app: bool = False) -> dict:
    """Проверяет папки. Возвращает проблемы и предупреждения."""
    problems: list[str] = []
    warnings: list[str] = []
    db_folder = Path(db_path).parent
    if not is_writable(db_folder):
        problems.append(
            f"Нет права записи в папку базы: {db_folder}. "
            "Дайте права «Изменение» или укажите другую папку."
        )
    if is_writable(Path(app_dir)):
        message = (
            f"Папка приложения доступна для записи: {app_dir}. "
            "Для защиты от подмены файлов оставьте только чтение."
        )
        if require_readonly_app:
            problems.append(message)
        else:
            warnings.append(message)
    for text in warnings:
        logger.warning("Права папок: %s", text)
    return {"ok": not problems, "problems": problems, "warnings": warnings}


__all__ = ["check_folders", "is_writable"]
