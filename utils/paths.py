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

#: Имя профиля и переменная данных. Продукт на этом ядре (например, ITSM)
#: может задать свои значения через configure(); для CMDB всё по-прежнему.
_PROFILE_NAME = "CMDB"
_DATA_ENV = "CMDB_DATA_DIR"


def configure(profile: str = "CMDB", data_env: str = "CMDB_DATA_DIR") -> None:
    """Задаёт имя профиля и переменную окружения для каталога данных."""
    global _PROFILE_NAME, _DATA_ENV
    _PROFILE_NAME = str(profile or "CMDB")
    _DATA_ENV = str(data_env or "CMDB_DATA_DIR")


def profile_name() -> str:
    """Текущее имя профиля (CMDB или другой продукт на ядре)."""
    return _PROFILE_NAME


def data_env_name() -> str:
    """Имя переменной, перекрывающей каталог профиля."""
    return _DATA_ENV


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


def user_data_dir(profile: str | None = None,
                  env_var: str | None = None) -> Path:
    """Локальный каталог приложения в профиле пользователя.

    Переменная CMDB_DATA_DIR перекрывает профиль: служба Windows работает
    под LocalSystem и получает профиль пользователя, установившего службу.
    Параметры profile и env_var позволяют продукту на ядре задать своё имя
    профиля и свою переменную.
    """
    name = str(profile or _PROFILE_NAME)
    env_name = str(env_var or _DATA_ENV)
    override = str(os.environ.get(env_name) or "").strip()
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / name
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / name
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / name


def data_dir(profile: str | None = None,
             env_var: str | None = None) -> Path:
    """Каталог данных пользователя: всегда профиль, рядом с EXE ничего не ищем."""
    return user_data_dir(profile=profile, env_var=env_var)


def legacy_app_dir() -> Path:
    """Старый каталог данных рядом с EXE (для однократного переноса)."""
    return app_dir()


def has_profile_data(root: Path | None = None) -> bool:
    """Есть ли в каталоге конфиг или база данных."""
    base = Path(root) if root is not None else user_data_dir()
    if (base / "config.json").exists():
        return True
    data = base / "data"
    if data.is_dir() and any(data.glob("*.db")):
        return True
    return False


def has_legacy_data(root: Path | None = None) -> bool:
    """Есть ли старые данные рядом с EXE."""
    base = Path(root) if root is not None else app_dir()
    if base == user_data_dir():
        return False
    if (base / "config.json").exists():
        return True
    data = base / "data"
    if data.is_dir():
        if any(data.glob("*.db")):
            return True
        if (data / "cmdb.db").exists():
            return True
    return False


def migrate_legacy_data(old_root: Path, new_root: Path) -> Path:
    """Переносит config, базу и каталоги из старой папки в профиль.

    Старые файлы не удаляет. Перед переносом делает страховочную копию БД.
    Возвращает каталог backup, куда положена копия.
    """
    old_root = Path(old_root)
    new_root = Path(new_root)
    new_root.mkdir(parents=True, exist_ok=True)
    (new_root / "data").mkdir(parents=True, exist_ok=True)
    (new_root / "data" / "backup").mkdir(parents=True, exist_ok=True)
    backup_dir = new_root / "data" / "backup"
    # страховочная копия старой базы
    old_db = old_root / "data" / "cmdb.db"
    if old_db.exists():
        import datetime
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            import shutil
            shutil.copy2(old_db, backup_dir / f"cmdb.pre-migration-{stamp}.db")
        except OSError:
            pass
    import shutil
    # config
    old_config = old_root / "config.json"
    new_config = new_root / "config.json"
    if old_config.exists() and not new_config.exists():
        try:
            shutil.copy2(old_config, new_config)
        except OSError:
            pass
    # data dir
    old_data = old_root / "data"
    new_data = new_root / "data"
    if old_data.is_dir():
        for item in old_data.iterdir():
            target = new_data / item.name
            if item.is_dir():
                try:
                    shutil.copytree(item, target, dirs_exist_ok=True)
                except OSError:
                    pass
            elif not target.exists():
                try:
                    shutil.copy2(item, target)
                except OSError:
                    pass
    # logs and exports
    for name in ("logs", "exports"):
        old_dir = old_root / name
        new_dir = new_root / name
        if old_dir.is_dir():
            try:
                shutil.copytree(old_dir, new_dir, dirs_exist_ok=True)
            except OSError:
                pass
    return backup_dir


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
