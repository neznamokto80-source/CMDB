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
import stat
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


def _open_to_others(path: Path) -> bool:
    """Могут ли посторонние читать или менять файл (только POSIX)."""
    if os.name == "nt":
        return False
    try:
        mode = stat.S_IMODE(Path(path).stat().st_mode)
    except OSError:
        return False
    return bool(mode & 0o077)


def check_folders(app_dir: Path, db_path: Path,
                  require_readonly_app: bool = False,
                  config_path: Path | None = None,
                  key_path: Path | None = None) -> dict:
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
    # Папка конфига: файл настроек должен читаться и сохраняться.
    if config_path is not None:
        config_folder = Path(config_path).parent
        if not os.access(config_folder, os.R_OK):
            problems.append(
                f"Нет доступа к папке конфига: {config_folder}. "
                "Проверьте права на config.json."
            )
        elif _open_to_others(Path(config_path)):
            warnings.append(
                f"Файл конфига доступен посторонним: {config_path}. "
                "Оставьте чтение только владельцу."
            )
    # Папка ключа копий: ключ должен читаться только владельцем.
    if key_path is not None:
        key_folder = Path(key_path).parent
        if not os.access(key_folder, os.R_OK):
            problems.append(
                f"Нет доступа к папке ключа копий: {key_folder}. "
                "Проверьте права на файл ключа."
            )
        elif Path(key_path).exists() and not os.access(key_path, os.R_OK):
            problems.append(
                f"Нет доступа к ключу копий: {key_path}. "
                "Копии нельзя будет расшифровать."
            )
        elif Path(key_path).exists() and _open_to_others(Path(key_path)):
            warnings.append(
                f"Ключ копий доступен посторонним: {key_path}. "
                "Оставьте права 600."
            )
    for text in warnings:
        logger.warning("Права папок: %s", text)
    return {"ok": not problems, "problems": problems, "warnings": warnings}


__all__ = ["check_folders", "is_writable"]
