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

from utils.paths import data_dir, is_writable, user_data_dir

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
        # MSSQL: вход от пользователя Windows (Trusted_Connection=yes).
        "windows_auth": True,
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
        # Настройка столбцов таблиц: вкладка → {order, hidden}.
        "columns": {},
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
    # Портал заявителя: включён по умолчанию. Можно отключить флагом
    # portal.enabled в config.json или переменной CMDB_PORTAL_ENABLED=0.
    "portal": {
        "enabled": True,
        "db": None,
        "host": "127.0.0.1",
        "port": 8000,
        "session_minutes": 480,
        "ticket_types": ["interaction", "incident", "change"],
        "attachments_dir": "data/attachments",
        "ticket_prefix": "HD-",
        "ticket_counter": 1,
    },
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
    load_error: str = ""

    # --- доступ к секциям ---
    def section(self, name: str) -> dict:
        value = self.data.get(name, {})
        return value if isinstance(value, dict) else {}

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
            "windows_auth": bool(section.get("windows_auth", True)),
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
        return raw if raw.is_absolute() else data_dir() / raw

    @property
    def itsm_db_path(self) -> Path:
        """Файл базы портала ITSM (itsm.db), рядом с cmdb.db."""
        import os
        override = str(os.environ.get("CMDB_ITSM_DB") or "").strip()
        if override:
            return Path(override)
        raw = self.value("portal", "db", None)
        if raw:
            path = Path(str(raw))
            return path if path.is_absolute() else data_dir() / path
        base = self.db_path.parent
        return base / "itsm.db"

    @property
    def log_dir(self) -> Path:
        raw = Path(str(self.value("logging", "dir", "logs")))
        base = raw if raw.is_absolute() else data_dir() / raw
        return base if is_writable(base) else (self.local_dir or user_data_dir()) / "logs"

    @property
    def backup_dir(self) -> Path:
        """Каталог резервных копий."""
        raw = Path(str(self.value("database", "backup_dir", "data/backup")))
        return raw if raw.is_absolute() else data_dir() / raw

    @property
    def export_dir(self) -> Path:
        raw = Path(str(self.value("export", "dir", "exports")))
        base = raw if raw.is_absolute() else data_dir() / raw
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
    """Путь к config.json: всегда профиль пользователя."""
    target = user_data_dir() / CONFIG_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


class ConfigError(ValueError):
    """Ошибка в config.json с понятным текстом для пользователя."""


def _type_name(value) -> str:
    if isinstance(value, bool):
        return "да/нет"
    if isinstance(value, int):
        return "целое число"
    if isinstance(value, float):
        return "число"
    if isinstance(value, str):
        return "строка"
    if isinstance(value, list):
        return "список"
    if isinstance(value, dict):
        return "объект"
    return "пустое значение" if value is None else type(value).__name__


def validate_config(config) -> list[str]:
    """Проверяет типы и диапазоны config.json. Возвращает список ошибок.

    Проверяются только присутствующие поля, поэтому функцию можно звать
    для неполного конфига в тестах. Текст ошибок — по-русски, с именем поля.
    """
    problems: list[str] = []
    if isinstance(config, AppConfig):
        data = config.data if isinstance(config.data, dict) else {}
        load_error = str(getattr(config, "load_error", "") or "")
    elif isinstance(config, dict):
        data = config
        load_error = ""
    else:
        return ["config.json: нужен объект настроек."]
    if load_error:
        problems.append("config.json: " + load_error)
    if not isinstance(data, dict):
        return problems + ["config.json: корень файла должен быть объектом { }."]

    def say(section: str, key: str, label: str, rule: str) -> None:
        problems.append(
            f"«{section}.{key}» ({label}): {rule}."
        )

    def section(name: str) -> dict | None:
        if name not in data:
            return {}
        value = data[name]
        if not isinstance(value, dict):
            problems.append(
                f"Раздел «{name}»: нужен объект {{ }}, а указано — {_type_name(value)}."
            )
            return None
        return value

    def check_str(sec: str, s: dict, key: str, label: str,
                  required: bool = False) -> None:
        if key not in s:
            return
        value = s[key]
        if not isinstance(value, str):
            say(sec, key, label, f"нужна строка, а указано — {_type_name(value)}")
        elif required and not value.strip():
            say(sec, key, label, "значение не должно быть пустым")

    def check_bool(sec: str, s: dict, key: str, label: str) -> None:
        if key in s and not isinstance(s[key], bool):
            say(sec, key, label,
                f"нужно значение да/нет (true/false), а указано — {_type_name(s[key])}")

    def check_int(sec: str, s: dict, key: str, label: str,
                  low: int, high: int) -> None:
        if key not in s or s[key] is None:
            return
        value = s[key]
        if isinstance(value, bool) or not isinstance(value, int):
            say(sec, key, label,
                f"нужно целое число от {low} до {high}, а указано — {_type_name(value)}")
        elif not low <= value <= high:
            say(sec, key, label, f"число {value} вне диапазона от {low} до {high}")

    def check_num(sec: str, s: dict, key: str, label: str,
                  low: float, high: float) -> None:
        if key not in s or s[key] is None:
            return
        value = s[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            say(sec, key, label,
                f"нужно число от {low} до {high}, а указано — {_type_name(value)}")
        elif not low <= float(value) <= high:
            say(sec, key, label, f"число {value} вне диапазона от {low} до {high}")

    def check_choice(sec: str, s: dict, key: str, label: str,
                     allowed: tuple[str, ...]) -> None:
        if key not in s:
            return
        value = s[key]
        if not isinstance(value, str):
            say(sec, key, label,
                f"нужна строка, а указано — {_type_name(value)}")
        elif value not in allowed:
            say(sec, key, label,
                "допустимо: " + ", ".join(allowed))

    sec = section("database")
    if sec is not None:
        check_str("database", sec, "engine", "тип базы")
        if isinstance(sec.get("engine"), str):
            try:
                from db.dialect import normalize_engine
                normalize_engine(sec["engine"])
            except ValueError:
                say("database", "engine", "тип базы",
                    "допустимо: sqlite, postgresql, mssql, oracle")
        check_str("database", sec, "path", "путь к файлу базы", required=True)
        check_str("database", sec, "host", "сервер")
        check_str("database", sec, "name", "имя базы")
        check_str("database", sec, "user", "пользователь")
        check_str("database", sec, "password", "пароль")
        check_str("database", sec, "driver", "драйвер ODBC")
        check_str("database", sec, "dsn", "строка подключения DSN")
        check_str("database", sec, "sslmode", "режим SSL")
        check_str("database", sec, "options", "параметры подключения")
        check_int("database", sec, "port", "порт", 0, 65535)
        check_num("database", sec, "timeout", "таймаут", 0.1, 300)
        check_int("database", sec, "busy_timeout_ms", "ожидание блокировки", 0, 600000)
        check_int("database", sec, "retries", "число повторов", 0, 50)
        check_int("database", sec, "backup_keep", "сколько копий хранить", 1, 1000)
        check_str("database", sec, "backup_dir", "каталог копий", required=True)
        check_choice("database", sec, "journal_mode", "режим журнала",
                     ("auto", "WAL", "DELETE"))
        check_bool("database", sec, "backup_on_start", "копия при запуске")
        check_bool("database", sec, "windows_auth", "вход Windows для MSSQL")
        if "serialize_writes" in sec:
            value = sec["serialize_writes"]
            if value is not None and not isinstance(value, bool):
                say("database", "serialize_writes", "запись по очереди",
                    "нужно true, false или пусто")
        if "network_mode" in sec:
            value = sec["network_mode"]
            if value not in ("auto", True, False):
                say("database", "network_mode", "сетевой режим",
                    "допустимо: auto, true или false")

    sec = section("logging")
    if sec is not None:
        check_str("logging", sec, "dir", "каталог журналов", required=True)
        check_choice("logging", sec, "level", "уровень журнала",
                     ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"))
        check_int("logging", sec, "max_bytes", "размер файла журнала",
                  1024, 1_000_000_000)
        check_int("logging", sec, "backup_count", "число старых журналов", 1, 100)

    sec = section("ui")
    if sec is not None:
        check_str("ui", sec, "theme", "тема")
        check_int("ui", sec, "table_limit", "лимит строк", 50, 100000)
        check_bool("ui", sec, "show_welcome", "приветствие")

    sec = section("web")
    if sec is not None:
        check_str("web", sec, "public_url", "адрес для QR")
        check_str("web", sec, "secret", "ключ подписи сеанса")
        if isinstance(sec.get("secret"), str) and sec["secret"].strip():
            secret = sec["secret"].strip()
            if len(secret) < 16 or secret == "change-me-please":
                say("web", "secret", "ключ подписи сеанса",
                    "нужен свой ключ не короче 16 символов, примеры запрещены")
        check_int("web", sec, "idle_minutes", "время без действий", 1, 1440)
        check_int("web", sec, "admin_idle_minutes", "время без действий администратора",
                  1, 1440)
        check_int("web", sec, "session_hours", "срок сеанса", 1, 720)
        check_int("web", sec, "password_iterations", "повторов хеша пароля",
                  10000, 10_000_000)
        check_bool("web", sec, "secure_cookie", "защищённая cookie")
        check_bool("web", sec, "https_only", "только HTTPS")
        check_bool("web", sec, "backup_daily", "ежедневная копия")
        check_str("web", sec, "ssl_certfile", "файл сертификата")
        check_str("web", sec, "ssl_keyfile", "файл ключа")
        check_str("web", sec, "health_token", "ключ проверки здоровья")
        if "trusted_proxies" in sec:
            value = sec["trusted_proxies"]
            if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
                say("web", "trusted_proxies", "доверенные прокси",
                    "нужен список строк, например [\"127.0.0.1\"]")

    sec = section("export")
    if sec is not None:
        check_str("export", sec, "dir", "каталог выгрузок", required=True)
        check_str("export", sec, "csv_delimiter", "разделитель CSV", required=True)
        if isinstance(sec.get("csv_delimiter"), str) and len(sec["csv_delimiter"]) != 1:
            say("export", "csv_delimiter", "разделитель CSV",
                "нужен один символ, например ; или ,")
        check_str("export", sec, "csv_encoding", "кодировка CSV", required=True)
        check_bool("export", sec, "excel_enabled", "экспорт Excel")

    sec = section("security")
    if sec is not None:
        check_int("security", sec, "attachments_quota_mb", "квота вложений", 0, 10_000_000)
        check_int("security", sec, "backup_keep_daily", "хранить ежедневных копий",
                  1, 1000)
        check_int("security", sec, "backup_keep_update", "хранить копий обновления",
                  1, 1000)
        check_bool("security", sec, "backup_encrypt", "шифровать копии")
        check_choice("security", sec, "backup_encryption", "шифрование копий",
                     ("aes", "none"))
        check_str("security", sec, "backup_key_file", "файл ключа копий")
        check_int("security", sec, "audit_export_hours", "выгрузка журнала", 1, 8760)
        check_bool("security", sec, "require_readonly_app_dir",
                   "только каталог для чтения")

    sec = section("validation")
    if sec is not None:
        check_bool("validation", sec, "lenient_codes", "мягкая проверка кодов")

    sec = section("portal")
    if sec is not None:
        check_bool("portal", sec, "enabled", "портал включён")
        if "db" in sec and sec["db"] is not None:
            check_str("portal", sec, "db", "файл базы ITSM")
        check_str("portal", sec, "host", "адрес веб-сервера")
        check_int("portal", sec, "port", "порт веб-сервера", 0, 65535)
        check_int("portal", sec, "session_minutes", "срок сессии, минут",
                  1, 10080)
        if "ticket_types" in sec:
            value = sec["ticket_types"]
            if not isinstance(value, list) or any(
                not isinstance(x, str) for x in value
            ):
                say("portal", "ticket_types", "типы заявок",
                    "нужен список строк: interaction, incident, change")
            else:
                bad = [x for x in value if x not in ("interaction", "incident", "change")]
                if bad:
                    say("portal", "ticket_types", "типы заявок",
                        "допустимо: interaction, incident, change")
        check_str("portal", sec, "attachments_dir", "папка вложений")
        check_str("portal", sec, "ticket_prefix", "префикс номера")
        check_int("portal", sec, "ticket_counter", "счётчик заявок",
                  0, 10_000_000)

    sec = section("access")
    if sec is not None:
        check_choice("access", sec, "role", "роль", ("admin", "editor", "viewer"))

    for name in ("numbering", "saved_filters", "import_mapping"):
        sec = section(name)
        if sec is None:
            continue
        if name == "numbering":
            for key, value in sec.items():
                if not isinstance(value, str):
                    say("numbering", key, "префикс номера",
                        f"нужна строка, а указано — {_type_name(value)}")
    return problems


def ensure_valid_config(config) -> None:
    """Поднимает ConfigError, если config.json содержит ошибки."""
    problems = validate_config(config)
    if problems:
        raise ConfigError(
            "config.json содержит ошибки. Исправьте файл и запустите снова:\n- "
            + "\n- ".join(problems)
        )


def load_config(path: Path | None = None) -> AppConfig:
    """Читает config.json (создаёт при отсутствии) и дополняет умолчаниями."""
    target = Path(path) if path is not None else config_path()
    loaded: dict = {}
    load_error = ""
    if target.exists():
        try:
            content = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(content, dict):
                raise ValueError("корень config.json должен быть объектом { }")
            loaded = content
        except OSError as exc:
            load_error = f"не удалось прочитать файл: {exc}"
            loaded = {}
        except ValueError as exc:
            load_error = f"файл не является правильным JSON: {exc}"
            loaded = {}
    cfg = AppConfig(
        path=target,
        data=_merge(DEFAULTS, loaded),
        local_dir=user_data_dir(),
        load_error=load_error,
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
