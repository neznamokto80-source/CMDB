"""
Конфигурация приложения: config.json рядом с исполняемым файлом.

Особенности работы с сетью:
  * относительные пути считаются от каталога EXE;
  * если каталог EXE доступен только для чтения (EXE на сетевом диске),
    config.json и логи переносятся в локальный профиль пользователя;
  * путь к БД может быть UNC-путём (\\\\server\\share\\cmdb.db), тогда
    включается сетевой режим SQLite: журнал DELETE вместо WAL, больший
    таймаут блокировок и повторы при «database is locked».

Запись конфига атомарная (временный файл + os.replace): при одновременной
работе нескольких пользователей файл не остаётся «полузаписанным».
"""
from __future__ import annotations

import copy
import getpass
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from utils.paths import app_dir, is_writable, user_data_dir

CONFIG_NAME = "config.json"

DEFAULTS: dict = {
    "database": {
        # Движок БД: sqlite (файл), postgresql, mssql или oracle.
        "engine": "sqlite",
        "path": "data/cmdb.db",
        # Параметры подключения к внешней СУБД (engine != sqlite).
        "host": "localhost",
        "port": 0,                 # 0 — порт по умолчанию для движка
        "name": "cmdb",           # имя базы (PostgreSQL, MSSQL) или служба (Oracle)
        "user": "",
        # Пароль в config.json не хранится: только ссылка на хранилище.
        # Пример: env:CMDB_DB_PASSWORD, dpapi:..., file:...
        "password_ref": "",
        "driver": "",             # ODBC-драйвер для MSSQL; пусто — подобрать
        "dsn": "",                # готовая строка подключения (перекрывает поля)
        "sslmode": "",            # PostgreSQL: disable, require, verify-full…
        "options": "",            # дополнительные параметры строки подключения
        # Автоопределение сети по UNC-пути; true/false — принудительно.
        "network_mode": "auto",
        "timeout": 10.0,
        "busy_timeout_ms": 0,          # 0 = взять по режиму (см. ниже)
        "journal_mode": "auto",        # auto | WAL | DELETE
        "retries": 3,
        # Сеть: запись через замок «одна запись за раз». Включается по режиму,
        # а не по вкусу: на локальном файле замок только мешает.
        "serialize_writes": None,
        "backup_on_start": True,
        "backup_keep": 7,
        "backup_dir": "data/backup",
    },
    "logging": {
        "dir": "logs",
        "level": "INFO",
        "max_bytes": 2097152,
        "backup_count": 5,
    },
    "ui": {
        "theme": "Тёмная",
        "table_limit": 500,
        "show_welcome": True,
    },
    # Веб-версия: ключ подписи сеанса, сроки и TLS.
    # secret — свой ключ не короче 16 символов; пустой или "change-me-please"
    # значит отказ запуска. Программа создаёт ключ сама при первом запуске
    # сервера. public_url — адрес для QR-кодов на наклейках: пусто — писать
    # только номер, пример: https://cmdb.local:8000
    "web": {
        "host": "127.0.0.1",
        "port": 8000,
        "public_url": "",
        "secret": "",
        "idle_minutes": 20,
        "admin_idle_minutes": 15,
        "session_hours": 8,
        "secure_cookie": True,
        "https_only": True,
        "ssl_certfile": "",
        "ssl_keyfile": "",
        "trusted_proxies": [],
        "health_token": "",
        "backup_daily": True,
        "password_iterations": 600000,
    },
    "export": {
        "dir": "exports",
        "csv_delimiter": ";",
        "csv_encoding": "utf-8-sig",
        "excel_enabled": True,
    },
    "validation": {
        "lenient_codes": False,
    },
    # Префикс номера новой записи: подставляется в форму, номер вводит
    # пользователь. Ключи — имена сущностей.
    "numbering": {
        "workplaces": "РМ-",
        "users": "user-",
        "computers": "PC-",
        "laptops": "LT-",
        "printers": "PRN-",
        "monitors": "MON-",
        "phones": "PH-",
    },
    "user": {
        "current_user": "",
    },
    # Безопасность: квота вложений, копии, выгрузка журнала, права папок.
    "security": {
        "attachments_quota_mb": 2048,
        "backup_keep_daily": 30,
        "backup_keep_update": 5,
        "backup_encrypt": True,
        "backup_encryption": "aes",
        "backup_key_file": "",
        "audit_export_hours": 24,
        "require_readonly_app_dir": False,
    },
    # Роль задаёт, какие кнопки доступны: admin — всё, editor — записи,
    # viewer — только чтение и печатные документы.
    "access": {
        "role": "admin",
    },
    # Сохранённые условия фильтра: раздел → [{name, values}].
    "saved_filters": {},
    # Сопоставление колонок файла с полями: подпись заголовков → поле.
    "import_mapping": {},
}

# Таймауты блокировок SQLite по режиму работы.
LOCAL_BUSY_TIMEOUT_MS = 10_000
NETWORK_BUSY_TIMEOUT_MS = 30_000


def _merge(defaults: dict, loaded: dict) -> dict:
    """Рекурсивно добавляет в loaded недостающие ключи из defaults."""
    result = copy.deepcopy(defaults)
    for key, value in (loaded or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def default_user() -> str:
    """Пользователь по умолчанию: логин ОС."""
    try:
        return getpass.getuser()
    except Exception:  # pragma: no cover
        return "unknown"


def _as_bool(value, default: bool = False) -> bool:
    """Гибкий разбор флага из JSON (bool, "true"/"1"/"да")."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "да", "on")


@dataclass
class AppConfig:
    """Разобранный конфиг с готовыми путями и режимами."""

    path: Path
    data: dict = field(default_factory=dict)
    local_dir: Path | None = None

    # --- доступ к секциям ---
    def section(self, name: str) -> dict:
        return self.data.get(name, {}) or {}

    def value(self, section: str, key: str, default=None):
        return self.section(section).get(key, default)

    # --- движок и подключение ---
    @property
    def db_engine(self) -> str:
        """Движок БД: sqlite, postgresql, mssql или oracle."""
        from db.dialect import normalize_engine

        return normalize_engine(self.value("database", "engine", "sqlite"))

    @property
    def db_is_external(self) -> bool:
        """True для внешней СУБД (PostgreSQL, MSSQL, Oracle)."""
        return self.db_engine != "sqlite"

    @property
    def db_settings(self) -> dict:
        """Параметры подключения к внешней СУБД."""
        section = self.section("database")
        try:
            port = int(section.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        from utils import secrets_store

        password = secrets_store.resolve_password(section)
        return {
            "host": str(section.get("host") or "localhost").strip(),
            "port": port,
            "name": str(section.get("name") or "cmdb").strip(),
            "user": str(section.get("user") or "").strip(),
            "password": password,
            "driver": str(section.get("driver") or "").strip(),
            "dsn": str(section.get("dsn") or "").strip(),
            "sslmode": str(section.get("sslmode") or "").strip(),
            "options": str(section.get("options") or "").strip(),
        }

    @property
    def db_target(self) -> str:
        """Короткое описание базы для интерфейса и журнала."""
        if not self.db_is_external:
            return str(self.db_path)
        from db.dialect import get_dialect

        title = get_dialect(self.db_engine).title
        settings = self.db_settings
        if settings.get("dsn"):
            return f"{title}: DSN"
        return f"{title}: {settings['host']}/{settings['name']}"

    # --- расположение файлов ---
    @property
    def db_path(self) -> Path:
        raw = Path(str(self.value("database", "path", "data/cmdb.db")))
        return raw if raw.is_absolute() else app_dir() / raw

    @property
    def log_dir(self) -> Path:
        raw = Path(str(self.value("logging", "dir", "logs")))
        base = raw if raw.is_absolute() else app_dir() / raw
        return base if is_writable(base) else (self.local_dir or user_data_dir()) / "logs"

    @property
    def backup_dir(self) -> Path:
        """Каталог резервных копий."""
        raw = Path(str(self.value("database", "backup_dir", "data/backup")))
        return raw if raw.is_absolute() else app_dir() / raw

    @property
    def export_dir(self) -> Path:
        raw = Path(str(self.value("export", "dir", "exports")))
        base = raw if raw.is_absolute() else app_dir() / raw
        return base if is_writable(base) else (self.local_dir or user_data_dir()) / "exports"

    # --- сетевой режим ---
    @property
    def db_is_network(self) -> bool:
        """Лежит ли БД на сетевом ресурсе."""
        if self.db_is_external:
            return False
        mode = self.value("database", "network_mode", "auto")
        if isinstance(mode, bool):
            return mode
        text = str(mode).strip().lower()
        if text in ("true", "1", "yes", "да"):
            return True
        if text in ("false", "0", "no", "нет"):
            return False
        raw = str(self.value("database", "path", "")).replace("/", "\\")
        return raw.startswith("\\\\")

    @property
    def journal_mode(self) -> str:
        """Режим журнала SQLite: WAL для локального файла, DELETE для сети."""
        value = str(self.value("database", "journal_mode", "auto") or "auto").upper()
        if value in ("WAL", "DELETE", "TRUNCATE", "PERSIST", "MEMORY"):
            return value
        return "DELETE" if self.db_is_network else "WAL"

    @property
    def busy_timeout_ms(self) -> int:
        """Сколько ждать освобождения блокировки."""
        try:
            value = int(self.value("database", "busy_timeout_ms", 0) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
        return NETWORK_BUSY_TIMEOUT_MS if self.db_is_network else LOCAL_BUSY_TIMEOUT_MS

    @property
    def retries(self) -> int:
        """Сколько раз повторять операцию при «database is locked»."""
        try:
            return max(1, int(self.value("database", "retries", 3)))
        except (TypeError, ValueError):
            return 3

    @property
    def timeout(self) -> float:
        try:
            return float(self.value("database", "timeout", 10.0))
        except (TypeError, ValueError):
            return 10.0

    # --- прочие параметры ---
    @property
    def current_user(self) -> str:
        user = str(self.value("user", "current_user", "") or "").strip()
        return user or default_user()

    @property
    def role(self) -> str:
        """Роль пользователя: admin, editor или viewer."""
        from utils.access import normalize_role

        return normalize_role(str(self.value("access", "role", "admin") or "admin"))

    @property
    def serialize_writes(self) -> bool:
        """Писать в сетевую БД по очереди, через замок."""
        raw = self.value("database", "serialize_writes", None)
        if raw is None:
            return self.db_is_network
        return _as_bool(raw, self.db_is_network)

    @property
    def theme(self) -> str:
        return str(self.value("ui", "theme", "Тёмная"))

    @property
    def table_limit(self) -> int:
        try:
            return max(50, int(self.value("ui", "table_limit", 500)))
        except (TypeError, ValueError):
            return 500

    @property
    def lenient_codes(self) -> bool:
        return _as_bool(self.value("validation", "lenient_codes", False))

    @property
    def csv_delimiter(self) -> str:
        return str(self.value("export", "csv_delimiter", ";") or ";")

    @property
    def csv_encoding(self) -> str:
        return str(self.value("export", "csv_encoding", "utf-8-sig") or "utf-8-sig")

    @property
    def backup_on_start(self) -> bool:
        return _as_bool(self.value("database", "backup_on_start", True), True)

    @property
    def backup_keep(self) -> int:
        try:
            return max(1, int(self.value("database", "backup_keep", 7)))
        except (TypeError, ValueError):
            return 7

    # --- изменение ---
    def set(self, section: str, key: str, value) -> None:
        self.data.setdefault(section, {})[key] = value

    def save(self) -> None:
        save_config(self)


def config_path() -> Path:
    """Путь к config.json: каталог EXE, а если он только для чтения — профиль."""
    preferred = app_dir() / CONFIG_NAME
    if is_writable(app_dir()):
        return preferred
    target = user_data_dir() / CONFIG_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def load_config(path: Path | None = None) -> AppConfig:
    """Читает config.json (создаёт при отсутствии) и дополняет умолчаниями."""
    target = Path(path) if path is not None else config_path()
    loaded: dict = {}
    if target.exists():
        try:
            content = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(content, dict):
                raise ValueError("корень config.json должен быть объектом")
            loaded = content
        except (OSError, ValueError):
            loaded = {}
    cfg = AppConfig(
        path=target,
        data=_merge(DEFAULTS, loaded),
        local_dir=user_data_dir(),
    )
    if not target.exists():
        save_config(cfg)
    return cfg


def save_config(cfg: AppConfig) -> None:
    """Атомарно записывает конфиг (временный файл + os.replace)."""
    target = Path(cfg.path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg.data, ensure_ascii=False, indent=2) + "\n"
    handle = None
    temp_name = ""
    try:
        fd, temp_name = tempfile.mkstemp(
            prefix=".config_", suffix=".tmp", dir=str(target.parent)
        )
        handle = os.fdopen(fd, "w", encoding="utf-8")
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        handle = None
        os.replace(temp_name, target)
    except OSError as exc:
        if handle is not None:
            handle.close()
        if temp_name:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
        raise OSError(f"Не удалось сохранить {target}: {exc}") from exc
