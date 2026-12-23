"""
Подключение к SQLite, создание и проверка схемы.

Режимы работы:
  * локальный файл — журнал WAL (быстрый, поддерживает параллельное чтение);
  * сетевой ресурс (UNC-путь или явный флаг) — журнал DELETE: WAL требует
    общей памяти и на SMB-шарах работает ненадёжно, а DELETE и больший
    busy_timeout дают стабильную работу нескольких пользователей.

Транзакции начинаются с BEGIN IMMEDIATE: блокировка записи берётся сразу,
и при занятости операция повторяется с паузой (database is locked).
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator, Sequence

from db.attrs import ensure_attribute_layer
from db.dialect import get_dialect, normalize_engine
from db.external import connect_external
from db.introspect import (
    list_tables as _list_tables,
    list_views as _list_views,
    schema_objects as _schema_objects,
)
from db.migrations import (
    SCHEMA_VERSION,
    apply_migrations,
    current_version,
    ensure_version_record,
    repair_partial_migration,
)
from db.schema_docs import ensure_schema_docs
from utils.errors import DatabaseError
from utils.paths import resource_path
from utils.secrets_store import sanitize

logger = logging.getLogger(__name__)

SQLITE_HEADER = b"SQLite format 3\x00"

REQUIRED_TABLES = (
    "workplaces_data",
    "users_data",
    "devices_data",
    "workplace_equipment_data",
    "user_equipment_data",
    "audit_log",
    "statuses",
    "entity_types",
    "attr_model",
    "attr_serial",
    "attr_inv_no",
    "attr_barcode",
    "attr_applies",
    "status_applies",
    "attr_registry",
    "schema_docs",
    "schema_version",
    "app_users",
    "attachments",
    "software",
    "licenses",
    "license_devices",
    "cartridges",
    "printer_cartridges",
    "device_models",
    "device_model_cartridges",
    "saved_filters",
    "ci_relation_types",
    "ci_relationships_data",
    "departments",
    "locations",
    "assignment_groups",
    "assignment_group_members",
    "sla_rules",
    "ticket_counters",
    "tickets_data",
    "ticket_devices_data",
    "ticket_activities",
    "service_catalog_items",
)
REQUIRED_VIEWS = (
    "computers",
    "laptops",
    "printers",
    "monitors",
    "phones",
    "devices",
    "workplaces",
    "users",
    "workplace_equipment",
    "user_equipment",
    "v_workplaces_current",
    "v_users_current",
    "v_computers_current",
    "v_laptops_current",
    "v_printers_current",
    "v_monitors_current",
    "v_phones_current",
    "v_workplace_devices",
    "v_user_equipment_active",
    "v_workplaces_history",
    "v_users_history",
    "v_computers_history",
    "v_laptops_history",
    "v_printers_history",
    "v_monitors_history",
    "v_phones_history",
    "v_workplace_equipment_history",
    "v_user_equipment_history",
    "v_printer_cartridges",
    "ci_relationships",
    "tickets",
    "ticket_devices",
)
REQUIRED_INDEXES = (
    "ux_workplaces_code_current",
    "ix_workplaces_history",
    "ux_users_login_current",
    "ix_users_history",
    "ux_devices_inv_current",
    "ix_devices_type",
    "ux_wp_equipment_pair",
    "ux_equipment_active_owner",
    "ux_user_equipment_pair",
    "ux_ci_rel_active",
    "ux_ci_rel_pair_active",
    "ux_tickets_number_active",
    "ux_ticket_devices_active",
    "ux_device_models_active",
)
REQUIRED_OBJECTS = REQUIRED_TABLES + REQUIRED_VIEWS + REQUIRED_INDEXES

_schema_cache: str | None = None
_views_cache: str | None = None
_full_schema_cache: str | None = None


def schema_sql() -> str:
    """Текст DDL таблиц из db/schema.sql (читается один раз)."""
    global _schema_cache
    if _schema_cache is None:
        path = resource_path("db", "schema.sql")
        try:
            _schema_cache = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise DatabaseError(f"Не найден файл схемы {path}: {exc}") from exc
    return _schema_cache


def schema_views_sql() -> str:
    """DDL представлений: выполняется после миграций.

    Представления ссылаются на колонки, которые появляются в новых версиях
    схемы. Поэтому их нельзя создавать до миграции старой БД.
    """
    global _views_cache
    if _views_cache is None:
        path = resource_path("db", "schema_views.sql")
        try:
            _views_cache = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise DatabaseError(f"Не найден файл представлений {path}: {exc}") from exc
    return _views_cache


def schema_full_sql() -> str:
    """Полная схема для внешних СУБД (таблицы, индексы, представления)."""
    global _full_schema_cache
    if _full_schema_cache is None:
        path = resource_path("db", "schema_full.sql")
        try:
            _full_schema_cache = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise DatabaseError(
                f"Не найден файл полной схемы {path}: {exc}"
            ) from exc
    return _full_schema_cache


def file_state(path: Path) -> str:
    """Состояние файла БД: missing | empty | ok | corrupt | unreadable."""
    path = Path(path)
    if not path.exists():
        return "missing"
    try:
        if path.stat().st_size == 0:
            return "empty"
        with path.open("rb") as fh:
            header = fh.read(len(SQLITE_HEADER))
    except OSError:
        return "unreadable"
    return "ok" if header == SQLITE_HEADER else "corrupt"


def connect(
    path: Path,
    timeout: float = 10.0,
    journal_mode: str = "WAL",
    busy_timeout_ms: int = 10_000,
) -> sqlite3.Connection:
    """Открывает соединение с настройками под локальный или сетевой режим."""
    conn = sqlite3.connect(
        str(path),
        timeout=float(timeout),
        isolation_level=None,  # транзакциями управляем сами
        check_same_thread=True,
    )
    conn.row_factory = sqlite3.Row
    # Регистр без учёта языка: LIKE в SQLite не знает кириллицу.
    conn.create_function(
        "cf", 1, lambda value: "" if value is None else str(value).casefold()
    )
    # На сетевой шаре WAL не используется: журнал в файле, а не в памяти.
    conn.execute(f"PRAGMA journal_mode={journal_mode}")
    conn.execute("PRAGMA synchronous=NORMAL" if journal_mode == "WAL" else "PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
    return conn


def is_locked_error(exc: BaseException) -> bool:
    """Похожа ли ошибка на занятую блокировку БД."""
    text = str(exc).lower()
    return any(
        marker in text
        for marker in (
            "locked", "busy", "deadlock", "could not serialize",
            "lock timeout", "lock wait",
        )
    )


def drop_all_views(conn) -> list[str]:
    """Удаляет все представления перед миграцией.

    Старые представления ссылаются на таблицы, которые миграция пересобирает.
    SQLite не даёт менять такую таблицу, пока зависимое представление
    существует. Представления создаются заново после миграций.
    """
    names = _list_views(conn)
    external = bool(getattr(conn, "is_external", False))
    for name in names:
        if external:
            conn.execute(f"DROP VIEW {name}")
        else:
            conn.execute(f'DROP VIEW IF EXISTS "{name}"')
    return names


def schema_objects(conn) -> set[str]:
    """Имена всех таблиц, индексов, представлений и триггеров."""
    return _schema_objects(conn)


def verify_schema(conn: sqlite3.Connection) -> list[str]:
    """Возвращает список отсутствующих обязательных объектов схемы."""
    existing = schema_objects(conn)
    return [name for name in REQUIRED_OBJECTS if name not in existing]


def backup_before_migration(
    conn: sqlite3.Connection,
    path: Path,
    from_version: int,
    to_version: int = 0,
    keep: int = 5,
) -> Path | None:
    """Копия файла БД перед обновлением схемы.

    Миграция пересобирает таблицы. Ошибка или отключение питания в этот
    момент теряет данные, поэтому копия обязательна. Копия пишется рядом
    с БД в подкаталог backup/ и получает имя с версией схемы.

    Если копию сделать не удалось, поднимается DatabaseError: продолжать
    миграцию без копии нельзя.
    """
    path = Path(path)
    from_version = int(from_version or 0)
    to_version = int(to_version or SCHEMA_VERSION)
    if from_version <= 0 or from_version >= to_version:
        return None
    try:
        if not path.exists() or path.stat().st_size == 0:
            return None
    except OSError as exc:
        raise DatabaseError(f"Не удалось прочитать файл БД {path}: {exc}") from exc

    dest_dir = path.parent / "backup"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = dest_dir / f"{path.stem}_before_v{to_version}_{stamp}.db"
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        suffix = 1
        while dest.exists():
            dest = dest_dir / (
                f"{path.stem}_before_v{to_version}_{stamp}_{suffix}.db"
            )
            suffix += 1
        target = sqlite3.connect(str(dest))
        try:
            conn.backup(target)
        finally:
            target.close()
    except (OSError, sqlite3.Error) as exc:
        raise DatabaseError(
            "Не удалось сделать копию БД перед обновлением схемы "
            f"({path}): {exc}. Обновление не начато."
        ) from exc

    logger.info(
        "Копия перед миграцией v%s→v%s: %s", from_version, to_version, dest
    )
    copies = sorted(
        dest_dir.glob(f"{path.stem}_before_v*.db"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for old in copies[max(1, int(keep)):]:
        try:
            old.unlink()
        except OSError:  # pragma: no cover - занятый файл
            logger.warning("Не удалось удалить старую копию %s", old)
    return dest


def _ensure_external_identities(conn, engine: str) -> None:
    """Добавляет IDENTITY целочисленным первичным ключам старых баз."""
    if engine != "postgresql":
        return
    try:
        rows = conn.execute(
            "SELECT kcu.table_name, kcu.column_name"
            " FROM information_schema.table_constraints tc"
            " JOIN information_schema.key_column_usage kcu"
            "   ON tc.constraint_name = kcu.constraint_name"
            "  AND tc.table_schema = kcu.table_schema"
            " JOIN information_schema.columns c"
            "   ON c.table_schema = kcu.table_schema"
            "  AND c.table_name = kcu.table_name"
            "  AND c.column_name = kcu.column_name"
            " WHERE tc.constraint_type = 'PRIMARY KEY'"
            "   AND tc.table_schema = current_schema()"
            "   AND c.is_identity = 'NO'"
            "   AND c.column_default IS NULL"
            "   AND c.data_type IN ('integer', 'bigint', 'smallint')"
            "   AND (SELECT COUNT(*) FROM information_schema.key_column_usage k2"
            "        JOIN information_schema.table_constraints t2"
            "          ON t2.constraint_name = k2.constraint_name"
            "         AND t2.table_schema = k2.table_schema"
            "        WHERE t2.constraint_type = 'PRIMARY KEY'"
            "          AND t2.table_schema = tc.table_schema"
            "          AND t2.table_name = tc.table_name) = 1",
        ).fetchall()
    except sqlite3.Error:
        return
    for table, column in rows:
        table = str(table)
        column = str(column)
        try:
            conn.execute(
                f'ALTER TABLE "{table}" ALTER COLUMN "{column}"'
                " ADD GENERATED BY DEFAULT AS IDENTITY"
            )
            conn.execute(
                "SELECT setval(pg_get_serial_sequence(?, ?),"
                f' COALESCE((SELECT MAX("{column}") FROM "{table}"), 0)'
                " + 1, false)",
                (table, column),
            ).fetchone()
        except sqlite3.Error as exc:
            logger.warning(
                "Не удалось включить IDENTITY для %s.%s: %s",
                table, column, exc,
            )


def ensure_external_database(
    engine: str,
    settings: dict | None = None,
    timeout: float = 10.0,
) -> bool:
    """Готовит схему во внешней СУБД (PostgreSQL, MSSQL, Oracle).

    Свежая база получает полную схему из db/schema_full.sql в диалекте
    выбранной СУБД. Для уже существующей базы недостающие объекты
    создаются, описание схемы и слой атрибутов обновляются. Старые версии
    схемы внешней СУБД автоматически не мигрируются: нужна схема v25.
    """
    name = normalize_engine(engine)
    conn = connect_external(name, settings, timeout)
    try:
        tables = set(_list_tables(conn))
        created = not ({"workplaces_data", "schema_version"} & tables)
        version = current_version(conn)
        if not created and 0 < version < SCHEMA_VERSION:
            logger.warning(
                "Внешняя БД %s имеет схему v%s, ожидается v%s: "
                "автоматическая миграция внешних СУБД не выполняется",
                name, version, SCHEMA_VERSION,
            )
        logger.info("Проверяю схему внешней БД %s (версия %s)", name, version)
        # v25: колонка device_id в журнале нужна до создания индекса.
        if (conn.table_exists("audit_log")
                and "device_id" not in conn.table_columns("audit_log")):
            conn.execute("ALTER TABLE audit_log ADD COLUMN device_id INTEGER")
        conn.executescript(schema_full_sql())
        _ensure_external_identities(conn, name)
        if current_version(conn) == 0:
            conn.execute(
                "INSERT INTO schema_version(version) VALUES (?)",
                (SCHEMA_VERSION,),
            )
        elif current_version(conn) < SCHEMA_VERSION:
            conn.execute(
                "UPDATE schema_version SET version = ?", (SCHEMA_VERSION,),
            )
        try:
            from gui.version import APP_VERSION
            conn.execute(
                "UPDATE schema_version SET app_version=? "
                "WHERE version=(SELECT MAX(version) FROM schema_version)",
                (APP_VERSION,),
            )
        except Exception:  # noqa: BLE001
            pass
        ensure_schema_docs(conn)
        ensure_attribute_layer(conn)
        missing = verify_schema(conn)
        if missing:
            raise DatabaseError(
                "В схеме внешней БД отсутствуют объекты: " + ", ".join(missing)
            )
        logger.info(
            "%s: %s (схема v%s)",
            "БД создана" if created else "БД открыта",
            name, current_version(conn),
        )
        return created
    except sqlite3.Error as exc:
        text = sanitize(str(exc))
        logger.error("Ошибка схемы внешней БД %s: %s", name, text)
        raise DatabaseError(f"Ошибка при создании схемы: {text}") from None
    finally:
        conn.close()


def stored_app_version(conn) -> str:
    """Версия приложения, записавшая БД (пусто, если неизвестна)."""
    try:
        row = conn.execute(
            "SELECT app_version FROM schema_version "
            "WHERE app_version IS NOT NULL AND app_version <> '' "
            "ORDER BY version DESC LIMIT 1"
        ).fetchone()
        return str(row[0]).strip() if row and row[0] is not None else ""
    except Exception:  # noqa: BLE001
        return ""


def app_version_newer(stored: str, current: str) -> bool:
    """True, если stored новее current (сравнение по числам версии)."""

    def parts(value: str):
        out = []
        for chunk in str(value or "").replace("-", ".").split("."):
            digits = "".join(ch for ch in chunk if ch.isdigit())
            out.append(int(digits) if digits else 0)
        return out

    a = parts(stored)
    b = parts(current)
    n = max(len(a), len(b))
    a += [0] * (n - len(a))
    b += [0] * (n - len(b))
    return a > b


def ensure_database(
    path: Path,
    timeout: float = 10.0,
    journal_mode: str = "WAL",
    busy_timeout_ms: int = 10_000,
    engine: str = "sqlite",
    settings: dict | None = None,
) -> bool:
    """Проверяет БД и при необходимости создаёт её.

    Возвращает True, если файл создан этим вызовом, и False, если БД уже
    существовала (схема всё равно проверяется и дополняется).
    Для внешних СУБД (engine != sqlite) файл не используется: схема
    создаётся в самой СУБД.
    """
    if normalize_engine(engine) != "sqlite":
        return ensure_external_database(engine, settings, timeout)
    path = Path(path)
    state = file_state(path)
    if state == "corrupt":
        raise DatabaseError(
            f"Файл {path} не является базой SQLite. "
            "Укажите другой файл или переименуйте повреждённый."
        )
    if state == "unreadable":
        raise DatabaseError(f"Нет доступа к файлу БД {path}.")

    created = state in ("missing", "empty")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DatabaseError(f"Не удалось создать каталог для БД: {exc}") from exc

    try:
        conn = connect(path, timeout, journal_mode, busy_timeout_ms)
    except sqlite3.Error as exc:
        logger.exception("Не удалось подключиться к БД %s", path)
        raise DatabaseError(f"Не удалось подключиться к {path}: {exc}") from exc

    try:
        logger.info("Проверяю схему БД: %s (версия до обновления: %s)",
                    path, current_version(conn))

        # 0.00. Копия файла БД до пересборки таблиц. Без копии миграция не
        # начинается: ошибка или отключение питания в этот момент теряет
        # данные, а вернуть их будет не из чего.
        before = current_version(conn)
        if not created and 0 < before < SCHEMA_VERSION:
            backup_before_migration(conn, path, before, SCHEMA_VERSION)

        # 0. Старые представления мешают пересборке таблиц — убираем их.
        dropped_views = drop_all_views(conn)
        if dropped_views:
            logger.info("Удалены прежние представления: %s", dropped_views)

        # 0.1. Если прошлая миграция упала, возвращаем данные на место.
        for action in repair_partial_migration(conn):
            logger.warning("Восстановление схемы: %s", action)

        # 1. Таблицы и индексы, которые безопасны для старой схемы.
        conn.executescript(schema_sql())
        try:
            from db.introspect import table_columns
            if "app_version" not in table_columns(conn, "schema_version"):
                conn.execute("ALTER TABLE schema_version ADD COLUMN app_version TEXT")
        except Exception:  # noqa: BLE001
            pass
        ensure_version_record(conn)
        try:
            from gui.version import APP_VERSION
            conn.execute(
                "UPDATE schema_version SET app_version=? "
                "WHERE version=(SELECT MAX(version) FROM schema_version)",
                (APP_VERSION,),
            )
        except Exception:  # noqa: BLE001
            pass
        # 2. Миграции: добавляют колонки и новые таблицы.
        applied = apply_migrations(conn)
        if applied:
            logger.info("Миграции схемы применены: %s", applied)
        # 2.0. Представления — после миграций: дальше их читает слой атрибутов.
        conn.executescript(schema_views_sql())
        # 2.01. Описания таблиц, полей и представлений — в таблицу schema_docs.
        ensure_schema_docs(conn)
        # 2.1. Слой атрибутов: дописываем значения из записей при каждом
        # запуске, чтобы справочники совпадали с базой.
        try:
            counts = ensure_attribute_layer(conn)
            logger.info(
                "Слой атрибутов обновлён: %s",
                {key: value for key, value in counts.items() if value},
            )
        except sqlite3.Error:
            logger.exception("Слой атрибутов не обновлён")
            raise
        missing = verify_schema(conn)
        if missing:
            raise DatabaseError("В схеме отсутствуют объекты: " + ", ".join(missing))
        logger.info(
            "%s: %s (схема v%s, журнал %s)",
            "БД создана" if created else "БД открыта",
            path,
            current_version(conn),
            journal_mode,
        )
    except sqlite3.Error as exc:
        logger.exception("Ошибка схемы БД %s: %s", path, exc)
        raise DatabaseError(f"Ошибка при создании схемы: {exc}") from exc
    except DatabaseError:
        logger.exception("Схема БД %s не прошла проверку", path)
        raise
    finally:
        conn.close()

    return created


from utils.netlock import LOCK_NAME, WriteLock  # noqa: E402 - нужен до класса


class Database:
    """Обёртка над БД: соединение на поток, повторы и транзакции.

    engine: sqlite (по умолчанию), postgresql, mssql или oracle.
    Для внешних СУБД path — локальный каталог данных (вложения, копии),
    а параметры подключения передаются в settings.
    """

    def __init__(
        self,
        path: Path | str,
        timeout: float = 10.0,
        journal_mode: str = "WAL",
        busy_timeout_ms: int = 10_000,
        retries: int = 3,
        serialize_writes: bool = False,
        engine: str = "sqlite",
        settings: dict | None = None,
    ):
        self.engine = normalize_engine(engine)
        self.settings = dict(settings or {})
        self.dialect = get_dialect(self.engine)
        self.path = Path(path)
        self.timeout = float(timeout)
        self.journal_mode = journal_mode
        self.busy_timeout_ms = int(busy_timeout_ms)
        self.retries = max(1, int(retries))
        # Сетевой режим SQLite: запись идёт через замок «одна запись за раз».
        self.serialize_writes = bool(serialize_writes) and self.engine == "sqlite"
        self.lock_path = self.path.with_name(LOCK_NAME)
        self._local = threading.local()

    @property
    def is_external(self) -> bool:
        return self.engine != "sqlite"

    @property
    def target(self) -> str:
        """Описание базы для интерфейса и журнала."""
        if not self.is_external:
            return str(self.path)
        host = self.settings.get("host") or ""
        name = self.settings.get("name") or ""
        if self.settings.get("dsn"):
            return f"{self.dialect.title}: DSN"
        return f"{self.dialect.title}: {host}/{name}".rstrip("/")

    # --- соединение ---------------------------------------------------
    def connection(self):
        """Соединение текущего потока (создаётся при первом обращении)."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            if self.is_external:
                conn = connect_external(
                    self.engine, self.settings, self.timeout
                )
            else:
                conn = connect(
                    self.path, self.timeout, self.journal_mode,
                    self.busy_timeout_ms,
                )
            self._local.conn = conn
        return conn

    def close(self) -> None:
        """Закрывает соединение текущего потока."""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            finally:
                self._local.conn = None

    # --- повторы при блокировке --------------------------------------
    def _retry(self, action, description: str):
        """Выполняет действие, повторяя его при «database is locked»."""
        delay = 0.2
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                return action()
            except sqlite3.OperationalError as exc:
                if not is_locked_error(exc):
                    raise
                last_error = exc
                logger.warning(
                    "%s: БД занята (попытка %s из %s)",
                    description,
                    attempt,
                    self.retries,
                )
                time.sleep(delay)
                delay = min(delay * 2, 2.0)
        raise DatabaseError(
            f"База данных занята другим пользователем. {description}. "
            "Повторите операцию позже."
        ) from last_error

    # --- запросы ------------------------------------------------------
    def query(self, sql: str, params: Sequence | dict = ()) -> list[sqlite3.Row]:
        """SELECT → список строк."""
        return self.connection().execute(sql, params).fetchall()

    def query_one(self, sql: str, params: Sequence | dict = ()) -> sqlite3.Row | None:
        """SELECT → одна строка или None."""
        return self.connection().execute(sql, params).fetchone()

    def scalar(self, sql: str, params: Sequence | dict = (), default=None):
        """SELECT → первое значение первой строки."""
        row = self.query_one(sql, params)
        if row is None or row[0] is None:
            return default
        return row[0]

    def execute(self, sql: str, params: Sequence | dict = ()) -> sqlite3.Cursor:
        """Одиночный INSERT/UPDATE/DELETE (авто-коммит)."""
        return self.connection().execute(sql, params)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Транзакция BEGIN IMMEDIATE с повтором при блокировке."""
        conn = self.connection()

        def begin() -> None:
            conn.execute("BEGIN IMMEDIATE")

        lock = None
        if self.serialize_writes:
            # Сеть: пока один сохраняет, другие ждут. Локальный файл в этом
            # не нуждается — там блокировками занимается самой SQLite.
            lock = WriteLock(self.lock_path, timeout=max(30.0, self.timeout * 3))
            lock.acquire()
        try:
            self._retry(begin, "Начало транзакции")
            try:
                yield conn
                self._retry(lambda: conn.execute("COMMIT"), "Сохранение изменений")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:  # pragma: no cover - соединение уже мертво
                    pass
                raise
        finally:
            if lock is not None:
                lock.release()

    # --- обслуживание -------------------------------------------------
    def backup(self, dest_dir: Path, keep: int = 7, force: bool = False) -> Path | None:
        """Резервная копия БД: не чаще одного раза в день.

        При работе нескольких пользователей ежедневная копия достаточна,
        а копирование на каждый запуск только нагружало бы сеть.
        force=True — копия создаётся сразу (кнопка «Создать копию сейчас»).
        Для внешних СУБД файловая копия не делается: копию снимает сама СУБД.
        """
        if self.is_external:
            logger.info(
                "Резервная копия файла не создаётся для %s: "
                "используйте резервное копирование СУБД", self.dialect.title,
            )
            return None
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        today = datetime.now().strftime("%Y%m%d")
        existing = sorted(dest_dir.glob(f"cmdb_{today}_*.db"))
        if existing and not force:
            return existing[-1]

        stamp = datetime.now().strftime("%H%M%S")
        dest = dest_dir / f"cmdb_{today}_{stamp}.db"
        suffix = 1
        while dest.exists():
            dest = dest_dir / f"cmdb_{today}_{stamp}_{suffix}.db"
            suffix += 1
        target = sqlite3.connect(str(dest))
        try:
            self.connection().backup(target)
        finally:
            target.close()
        logger.info("Резервная копия БД: %s", dest)

        copies = sorted(
            dest_dir.glob("cmdb_*.db"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        for old in copies[max(1, int(keep)):]:
            try:
                old.unlink()
            except OSError:  # pragma: no cover
                logger.warning("Не удалось удалить старую копию %s", old)
        return dest

    def schema_version(self) -> int:
        """Применённая версия схемы."""
        return current_version(self.connection())

    def stats(self) -> dict[str, int]:
        """Число актуальных записей по каждой сущности."""
        tables = (
            ("workplaces", "workplaces", ""),
            ("users", "users", ""),
            ("computers", "devices", "pc"),
            ("laptops", "devices", "laptop"),
            ("printers", "devices", "printer"),
            ("monitors", "devices", "monitor"),
            ("phones", "devices", "phone"),
            ("placement", "workplace_equipment", ""),
            ("assignment", "user_equipment", ""),
        )  # список: имя, источник, вид техники
        result: dict[str, int] = {}
        for name, table, device_type in tables:
            if device_type:
                result[name] = int(
                    self.scalar(
                        f"SELECT COUNT(*) FROM {table}"
                        " WHERE valid_to IS NULL AND device_type = ?",
                        (device_type,),
                        default=0,
                    )
                )
                continue
            result[name] = int(
                self.scalar(
                    f"SELECT COUNT(*) FROM {table} WHERE valid_to IS NULL", default=0
                )
            )
        result["audit"] = int(self.scalar("SELECT COUNT(*) FROM audit_log", default=0))
        return result


def expected_schema_version() -> int:
    """Версия схемы, ожидаемая этой сборкой приложения."""
    return SCHEMA_VERSION
