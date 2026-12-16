"""Установка библиотек веб-версии при первом запуске.

Если uvicorn или FastAPI не установлены, запуск сам ставит их из
web/requirements.txt и повторяет проверку. Ручной шаг pip install не нужен.
"""
from __future__ import annotations

import importlib
import importlib.util
import subprocess
import sys
from pathlib import Path

#: Модули, без которых веб-версия не запустится.
REQUIRED_MODULES = ("fastapi", "uvicorn")


def missing_web_modules() -> list[str]:
    """Какие библиотеки веб-версии не установлены."""
    missing: list[str] = []
    for name in REQUIRED_MODULES:
        if importlib.util.find_spec(name) is None:
            missing.append(name)
    if (importlib.util.find_spec("multipart") is None
            and importlib.util.find_spec("python_multipart") is None):
        missing.append("python-multipart")
    return missing


def requirements_path() -> Path:
    """Путь к файлу зависимостей веб-версии."""
    return Path(__file__).resolve().with_name("requirements.txt")


def ensure_web_dependencies() -> tuple[bool, str]:
    """Ставит недостающие библиотеки веб-версии.

    Возвращает (успех, текст для пользователя). Повторный вызов безопасен:
    если всё установлено, pip не запускается.
    """
    missing = missing_web_modules()
    if not missing:
        return True, ""
    path = requirements_path()
    if not path.exists():
        return False, f"Не найден файл зависимостей: {path}"
    print(
        "Устанавливаю библиотеки веб-версии: " + ", ".join(missing),
        flush=True,
    )
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(path)],
            capture_output=True, text=True, timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"pip не запущен: {exc}"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return (
            False,
            "Не удалось установить библиотеки веб-версии "
            f"(python -m pip install -r {path}):\n{detail[-2000:]}",
        )
    importlib.invalidate_caches()
    still = missing_web_modules()
    if still:
        return False, "После установки не найдены: " + ", ".join(still)
    return True, "Библиотеки веб-версии установлены."


__all__ = [
    "REQUIRED_MODULES",
    "ensure_web_dependencies",
    "missing_web_modules",
    "requirements_path",
]
