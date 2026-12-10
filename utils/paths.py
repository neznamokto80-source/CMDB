"""
Пути приложения.

Три разных каталога:
  * project_root() — код и ресурсы (в EXE — распакованный _MEIPASS);
  * app_dir() — каталог EXE/скрипта, где лежат config.json и БД по умолчанию;
  * user_data_dir() — локальный профиль пользователя. Нужен, когда EXE
    лежит на сетевом диске только для чтения: писать config.json и логи
    туда нельзя, поэтому они уходят в профиль.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def is_frozen() -> bool:
    """True, если программа запущена из собранного PyInstaller EXE."""
    return bool(getattr(sys, "frozen", False))


def project_root() -> Path:
    """Каталог с кодом и ресурсами (в EXE — распакованный _MEIPASS)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """Каталог, где лежат config.json, logs/, data/ (рядом с EXE)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Локальный каталог приложения в профиле пользователя."""
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "CMDB"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CMDB"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "CMDB"


def resource_path(*parts: str) -> Path:
    """Путь к файлу ресурса внутри пакета (schema.sql, иконки, docs)."""
    return project_root().joinpath(*parts)


def ensure_dir(path: Path) -> Path:
    """Создаёт каталог (включая родителей), если его нет."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def is_writable(target: Path) -> bool:
    """Можно ли писать в каталог (проверка реальной записью пробного файла).

    Простой os.access на сетевых дисках Windows врёт, поэтому пробуем
    создать и удалить временный файл.
    """
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    probe = None
    try:
        handle, name = tempfile.mkstemp(prefix=".cmdb_probe_", dir=str(target))
        probe = Path(name)
        os.close(handle)
        return True
    except OSError:
        return False
    finally:
        if probe is not None:
            try:
                probe.unlink()
            except OSError:
                pass


def writable_dir(preferred: Path, fallback: Path | None = None) -> Path:
    """Возвращает preferred, если он доступен для записи, иначе fallback."""
    if is_writable(preferred):
        return preferred
    target = fallback or (user_data_dir() / preferred.name)
    target.mkdir(parents=True, exist_ok=True)
    return target
