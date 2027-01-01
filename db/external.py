"""
Подключение к внешним СУБД: PostgreSQL, MSSQL, Oracle.

Драйверы импортируются только для выбранного движка:
  * PostgreSQL — psycopg2 (или psycopg 3);
  * MSSQL — pyodbc + ODBC Driver for SQL Server;
  * Oracle — python-oracledb (тонкий режим, без клиента Oracle).

Обёртка ExternalConnection повторяет то, что код проекта ждёт от
sqlite3.Connection: execute/executemany/executescript, строки с доступом по
номеру и имени (Row), lastrowid, rowcount, транзакции BEGIN/COMMIT/ROLLBACK.
Ошибки драйверов переводятся в sqlite3.IntegrityError/OperationalError,
поэтому существующая обработка ошибок продолжает работать.
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import re
import sqlite3
import threading
from typing import Iterable, Sequence

from db.dialect import Dialect, get_dialect, normalize_engine, split_scripts
from utils.errors import DatabaseError
from utils.secrets_store import (
    apply_password_to_dsn,
    dsn_has_password,
    sanitize,
)

logger = logging.getLogger(__name__)

DRIVER_HINTS = {
    "postgresql": "Установите драйвер: python -m pip install psycopg2-binary "
                  "(или psycopg[binary]) и перезапустите программу.",
    "mssql": "Установите драйвер: python -m pip install pyodbc, затем "
             "установите «ODBC Driver 18 for SQL Server» с сайта Microsoft "
             "и перезапустите программу.",
    "oracle": "Установите драйвер: python -m pip install oracledb "
              "и перезапустите программу.",
}

#: Поддерживаемые драйверы ODBC для SQL Server.
MSSQL_DRIVERS = (
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "ODBC Driver 13 for SQL Server",
    "SQL Server",
)

DRIVER_MODULES = {
    "postgresql": ("psycopg2", "psycopg"),
    "mssql": ("pyodbc",),
    "oracle": ("oracledb",),
}


def driver_available(engine: object) -> bool:
    """Установлен ли драйвер выбранной СУБД (без импорта драйвера)."""
    name = normalize_engine(engine)
    if name == "sqlite":
        return True
    for module in DRIVER_MODULES.get(name, ()):
        try:
            if importlib.util.find_spec(module) is not None:
                return True
        except (ImportError, ValueError):
            continue
    return False


def driver_hint(engine: object) -> str:
    """Понятная подсказка, если драйвер СУБД не установлен."""
    name = normalize_engine(engine)
    if name == "sqlite" or driver_available(name):
        return ""
    return DRIVER_HINTS.get(name, "")


def component_status(engine: object) -> dict:
    """Проверяет драйвер для выбранной СУБД и даёт текст, что установить."""
    name = normalize_engine(engine)
    if name == "sqlite":
        return {"ok": True, "message": "", "hint": ""}
    hint = DRIVER_HINTS.get(name, "")
    if name == "postgresql":
        if (importlib.util.find_spec("psycopg2") is not None
                or importlib.util.find_spec("psycopg") is not None):
            return {"ok": True, "message": "", "hint": ""}
        return {
            "ok": False,
            "message": "Не установлен драйвер PostgreSQL (psycopg2 или psycopg).",
            "hint": hint,
        }
    if name == "mssql":
        if importlib.util.find_spec("pyodbc") is None:
            return {
                "ok": False,
                "message": "Не установлен драйвер MSSQL (pyodbc).",
                "hint": hint,
            }
        try:
            pyodbc = importlib.import_module("pyodbc")
            drivers = list(pyodbc.drivers())
        except Exception as exc:  # noqa: BLE001 - показываем причину
            return {
                "ok": False,
                "message": f"Драйвер pyodbc не работает: {exc}",
                "hint": hint,
            }
        if not any(candidate in drivers for candidate in MSSQL_DRIVERS):
            return {
                "ok": False,
                "message": "Не найден ODBC Driver for SQL Server.",
                "hint": ("Установите «ODBC Driver 18 for SQL Server» с сайта "
                         "Microsoft и перезапустите программу."),
            }
        return {"ok": True, "message": "", "hint": ""}
    if importlib.util.find_spec("oracledb") is None:
        return {
            "ok": False,
            "message": "Не установлен драйвер Oracle (oracledb).",
            "hint": hint,
        }
    return {"ok": True, "message": "", "hint": ""}


class Row:
    """Строка результата: доступ по индексу и по имени (как sqlite3.Row)."""

    __slots__ = ("_columns", "_values", "_index")

    def __init__(self, columns: Sequence[str], values: Sequence):
        self._columns = tuple(str(name) for name in columns)
        self._values = tuple(values)
        self._index = {name.lower(): pos
                       for pos, name in enumerate(self._columns)}

    def keys(self) -> list[str]:
        return list(self._columns)

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        pos = self._index.get(str(key).lower())
        if pos is None:
            raise IndexError(f"Нет колонки {key!r}")
        return self._values[pos]

    def get(self, key, default=None):
        try:
            return self[key]
        except (IndexError, KeyError):
            return default

    def __iter__(self):
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __repr__(self) -> str:
        return f"Row({dict(zip(self._columns, self._values))!r})"


class ExternalCursor:
    """Курсор с результатами в виде Row и lastrowid."""

    def __init__(self, raw=None, columns: Sequence[str] = (),
                 lastrowid=None, rowcount: int = -1):
        self._raw = raw
        self._columns = tuple(columns)
        self.lastrowid = lastrowid
        self.rowcount = rowcount
        self._closed = False

    @property
    def description(self):
        return [(name, None, None, None, None, None, None)
                for name in self._columns]

    def _row(self, values) -> Row:
        return Row(self._columns, values)

    def fetchone(self):
        if self._raw is None:
            return None
        values = self._raw.fetchone()
        return None if values is None else self._row(values)

    def fetchall(self) -> list[Row]:
        if self._raw is None:
            return []
        return [self._row(values) for values in self._raw.fetchall()]

    def fetchmany(self, size: int = 1) -> list[Row]:
        if self._raw is None:
            return []
        return [self._row(values) for values in self._raw.fetchmany(size)]

    def __iter__(self):
        return iter(self.fetchall())

    def close(self) -> None:
        self._closed = True
        if self._raw is not None:
            try:
                self._raw.close()
            except Exception:  # noqa: BLE001 - курсор уже закрыт
                pass


class ExternalConnection:
    """Соединение с внешней СУБД в интерфейсе sqlite3.Connection."""

    is_external = True

    def __init__(self, engine: str, raw, dialect: Dialect):
        self.engine = engine
        self.dialect = dialect
        self._raw = raw
        self._lock = threading.RLock()
        self._in_transaction = False
        self._identity_cache: dict[str, str | None] = {}
        self._closed = False
        self._set_autocommit(True)

    # --- служебное -------------------------------------------------------- #
    def _set_autocommit(self, value: bool) -> None:
        try:
            if self.engine == "postgresql":
                self._raw.autocommit = bool(value)
            elif self.engine == "mssql":
                self._raw.autocommit = bool(value)
            elif self.engine == "oracle":
                self._raw.autocommit = bool(value)
        except Exception:  # noqa: BLE001 - драйвер не даёт менять режим
            logger.debug("Не удалось переключить autocommit", exc_info=True)

    def _translate_error(self, exc: BaseException) -> BaseException:
        if isinstance(exc, sqlite3.Error):
            return exc
        return self.dialect.translate_error(exc)

    def _is_tx_command(self, sql: str) -> str:
        text = sql.strip().rstrip(";").strip().upper()
        if re.fullmatch(r"BEGIN(?:\s+(?:IMMEDIATE|DEFERRED|TRANSACTION))?",
                        text):
            return "BEGIN"
        if text == "COMMIT":
            return "COMMIT"
        if text == "ROLLBACK":
            return "ROLLBACK"
        return ""

    def _begin(self) -> None:
        if not self._in_transaction:
            self._set_autocommit(False)
            self._in_transaction = True

    def _commit(self) -> None:
        if self._in_transaction:
            try:
                self._raw.commit()
            finally:
                self._in_transaction = False
                self._set_autocommit(True)

    def _rollback(self) -> None:
        if self._in_transaction:
            try:
                self._raw.rollback()
            finally:
                self._in_transaction = False
                self._set_autocommit(True)

    # --- DDL / запросы ---------------------------------------------------- #
    def _is_ddl(self, sql: str) -> bool:
        return bool(re.match(
            r"\s*(CREATE|DROP|ALTER)\s+"
            r"(TABLE|UNIQUE\s+INDEX|INDEX|VIEW|TRIGGER|SEQUENCE)\b",
            sql, re.I,
        ))

    def _identity_column(self, table: str) -> str | None:
        """Колонка IDENTITY у таблицы Oracle (для RETURNING)."""
        key = table.strip('"').upper()
        if key in self._identity_cache:
            return self._identity_cache[key]
        column = None
        try:
            raw = self._raw.cursor()
            raw.execute(
                "SELECT column_name FROM user_tab_identity_cols"
                " WHERE table_name = :1", [key],
            )
            row = raw.fetchone()
            raw.close()
            if row is not None:
                column = str(row[0])
        except Exception:  # noqa: BLE001 - нет прав/старая версия Oracle
            column = None
        self._identity_cache[key] = column
        return column

    def _postgres_identity_column(self, table: str) -> str | None:
        """Колонка IDENTITY у таблицы PostgreSQL (для RETURNING)."""
        key = table.strip('"').lower()
        cache_key = "pg:" + key
        if cache_key in self._identity_cache:
            return self._identity_cache[cache_key]
        column = None
        try:
            raw = self._raw.cursor()
            raw.execute(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = current_schema()"
                " AND table_name = %s"
                " AND (is_identity = 'YES'"
                "      OR column_default LIKE 'nextval%%')"
                " ORDER BY ordinal_position LIMIT 1",
                (key,),
            )
            row = raw.fetchone()
            raw.close()
            if row is not None:
                column = str(row[0])
        except Exception:  # noqa: BLE001 - нет прав/старая версия
            column = None
        self._identity_cache[cache_key] = column
        return column

    def _mssql_identity_column(self, table: str) -> str | None:
        """Имя IDENTITY-колонки таблицы MSSQL (или None)."""
        name = table.strip('"').strip("[]")
        key = "ms:" + name.lower()
        if key in self._identity_cache:
            return self._identity_cache[key]
        column = None
        try:
            raw = self._raw.cursor()
            raw.execute(
                "SELECT name FROM sys.identity_columns"
                " WHERE object_id = OBJECT_ID(?)", (name,),
            )
            row = raw.fetchone()
            raw.close()
            if row is not None:
                column = str(row[0]).lower()
        except Exception:  # noqa: BLE001 - нет прав/старая версия
            column = None
        self._identity_cache[key] = column
        return column

    def _last_insert_id(self, sql: str, cursor) -> int | None:
        if not re.match(r"\s*INSERT\b", sql, re.I):
            return None
        try:
            if self.engine == "postgresql":
                raw = self._raw.cursor()
                if not self._in_transaction:
                    raw.execute("SELECT LASTVAL()")
                    row = raw.fetchone()
                    raw.close()
                    return (int(row[0]) if row and row[0] is not None
                            else None)
                # В транзакции LASTVAL() без использованного счётчика
                # прерывает её целиком. Вызов идёт внутри SAVEPOINT:
                # при ошибке откатываемся только к точке сохранения.
                try:
                    raw.execute("SAVEPOINT cmdb_lastval")
                    raw.execute("SELECT LASTVAL()")
                    row = raw.fetchone()
                    raw.execute("RELEASE SAVEPOINT cmdb_lastval")
                    return int(row[0]) if row and row[0] is not None else None
                except Exception:  # noqa: BLE001 - у таблицы нет счётчика
                    try:
                        raw.execute("ROLLBACK TO SAVEPOINT cmdb_lastval")
                    except Exception:  # noqa: BLE001
                        pass
                    return None
                finally:
                    try:
                        raw.close()
                    except Exception:  # noqa: BLE001
                        pass
            if self.engine == "mssql":
                # SCOPE_IDENTITY() в новом курсоре (новой области) даёт NULL:
                # для pyodbc используем @@IDENTITY — он живёт в сеансе.
                raw = self._raw.cursor()
                raw.execute("SELECT CAST(@@IDENTITY AS BIGINT)")
                row = raw.fetchone()
                raw.close()
                return int(row[0]) if row and row[0] is not None else None
        except Exception:  # noqa: BLE001 - у таблицы нет автоинкремента
            return None
        return None

    @staticmethod
    def _is_multi_row_insert(sql: str) -> bool:
        """Многострочный INSERT ... VALUES (...), (...): RETURNING не нужен."""
        match = re.search(r"\bVALUES\b", sql, re.I)
        if not match:
            return False
        tail = sql[match.end():]
        depth = 0
        for pos, ch in enumerate(tail):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    rest = tail[pos + 1:].lstrip()
                    return rest.startswith(",")
        return False

    def execute(self, sql: str, params: Sequence | dict = ()):
        with self._lock:
            command = self._is_tx_command(sql)
            if command == "BEGIN":
                self._begin()
                return ExternalCursor()
            if command == "COMMIT":
                self._commit()
                return ExternalCursor()
            if command == "ROLLBACK":
                self._rollback()
                return ExternalCursor()

            if self._is_ddl(sql):
                statement = self.dialect.translate_ddl(sql)
                if not statement.strip():
                    return ExternalCursor()
                try:
                    raw = self._raw.cursor()
                    raw.execute(statement)
                    raw.close()
                except Exception as exc:  # noqa: BLE001
                    if self.dialect.is_exists_error(exc):
                        logger.debug("DDL уже выполнен: %s",
                                     sanitize(str(exc)))
                        return ExternalCursor()
                    raise self._translate_error(exc) from None
                return ExternalCursor(rowcount=0)

            translation = self.dialect.translate_runtime(sql)
            text = self.dialect.placeholders(translation.sql, params)
            bind = self.dialect.bind_params(params)
            ignore = translation.ignore_duplicate
            raw = None
            try:
                raw = self._raw.cursor()
                out_var = None
                if self.engine == "oracle" and re.match(
                    r"\s*INSERT\b", text, re.I
                ) and not self._is_multi_row_insert(text):
                    match = re.match(
                        r"\s*INSERT\s+INTO\s+(\"?[\w]+\"?)", text, re.I
                    )
                    column = self._identity_column(match.group(1)) if match else None
                    if column:
                        try:
                            oracledb = importlib.import_module("oracledb")
                            out_var = raw.var(oracledb.DB_TYPE_NUMBER)
                            bind = list(bind) + [out_var]
                            text = (
                                text.rstrip().rstrip(";")
                                + f' RETURNING "{column}" INTO :{len(bind)}'
                            )
                        except Exception:  # noqa: BLE001
                            out_var = None
                returning = False
                if self.engine == "postgresql" and re.match(
                    r"\s*INSERT\b", text, re.I
                ) and "RETURNING" not in text.upper():
                    match = re.match(
                        r'\s*INSERT\s+INTO\s+("?[\w]+"?)', text, re.I
                    )
                    column = (
                        self._postgres_identity_column(match.group(1))
                        if match else None
                    )
                    if column:
                        text = (
                            text.rstrip().rstrip(";")
                            + f' RETURNING "{column}"'
                        )
                        returning = True
                if bind:
                    raw.execute(text, bind)
                else:
                    raw.execute(text)
                # Oracle возвращает имена колонок в верхнем регистре;
                # код проекта ждёт имена в нижнем (dict(row)).
                columns = [
                    str(item[0]).lower() for item in (raw.description or [])
                ]
                lastrowid = None
                if returning:
                    try:
                        row = raw.fetchone()
                        lastrowid = (
                            int(row[0]) if row and row[0] is not None else None
                        )
                    except Exception:  # noqa: BLE001
                        lastrowid = None
                if out_var is not None:
                    try:
                        # python-oracledb: getvalue() (раньше get_value())
                        getter = getattr(out_var, "get_value", None)
                        if getter is None:
                            getter = out_var.getvalue
                        value = getter()
                        if isinstance(value, (list, tuple)):
                            value = value[0] if value else None
                        lastrowid = int(value) if value is not None else None
                    except Exception:  # noqa: BLE001
                        lastrowid = None
                if lastrowid is None:
                    lastrowid = self._last_insert_id(text, raw)
                rowcount = raw.rowcount
                return ExternalCursor(raw, columns, lastrowid, rowcount)
            except Exception as exc:  # noqa: BLE001
                if raw is not None:
                    try:
                        raw.close()
                    except Exception:  # noqa: BLE001
                        pass
                if ignore and self.dialect.is_unique_error(exc):
                    logger.debug("Дубликат пропущен: %s", sanitize(str(exc)))
                    return ExternalCursor(rowcount=0)
                raise self._translate_error(exc) from None

    def executemany(self, sql: str, seq: Iterable[Sequence]):
        rows = list(seq)
        if not rows:
            return ExternalCursor(rowcount=0)
        translation = self.dialect.translate_runtime(sql)
        if translation.ignore_duplicate:
            # По одной строке: дубликат не должен отменять остальные.
            result = ExternalCursor(rowcount=0)
            for item in rows:
                result = self.execute(sql, item)
            return result
        with self._lock:
            text = self.dialect.placeholders(translation.sql, rows[0])
            bind_rows = [self.dialect.bind_params(item) for item in rows]
            try:
                raw = self._raw.cursor()
                raw.executemany(text, bind_rows)
                rowcount = raw.rowcount
                raw.close()
                return ExternalCursor(rowcount=rowcount)
            except Exception as exc:  # noqa: BLE001
                raise self._translate_error(exc) from None

    def executescript(self, script: str):
        extra_indexed = self.dialect.script_index_columns(script)
        for statement in split_scripts(script):
            if not statement.strip():
                continue
            if self._is_ddl(statement):
                translated = self.dialect.translate_ddl(
                    statement, extra_indexed
                )
                if not translated.strip():
                    continue
                try:
                    self.execute(translated)
                except sqlite3.Error as exc:
                    if self.dialect.is_exists_error(exc):
                        continue
                    raise
            else:
                if self.engine == "mssql":
                    match = re.match(
                        r'\s*INSERT\s+(?:OR\s+IGNORE\s+)?INTO\s+'
                        r'("?[\w]+"?)\s*\(([^)]*)\)',
                        statement, re.I,
                    )
                    if match:
                        table = match.group(1)
                        columns = {
                            item.strip().strip('"').lower()
                            for item in match.group(2).split(",")
                        }
                        identity = self._mssql_identity_column(table)
                        if identity and identity in columns:
                            self.execute(f"SET IDENTITY_INSERT {table} ON")
                            try:
                                self.execute(statement)
                            finally:
                                self.execute(f"SET IDENTITY_INSERT {table} OFF")
                            continue
                self.execute(statement)
        return ExternalCursor()

    def cursor(self):
        """Курсор для кода, который работает напрямую с соединением."""
        return _CursorProxy(self)

    # --- транзакции / закрытие ------------------------------------------- #
    def commit(self) -> None:
        with self._lock:
            if self._in_transaction:
                self._commit()
            else:
                try:
                    self._raw.commit()
                except Exception:  # noqa: BLE001
                    pass

    def rollback(self) -> None:
        with self._lock:
            if self._in_transaction:
                self._rollback()
            else:
                try:
                    self._raw.rollback()
                except Exception:  # noqa: BLE001
                    pass

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            try:
                if self._in_transaction:
                    self._rollback()
                self._raw.close()
            finally:
                self._closed = True

    # --- осмотр схемы ----------------------------------------------------- #
    def table_columns(self, table: str) -> set[str]:
        name = table.strip('"')
        if self.engine == "postgresql":
            sql = (
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = current_schema() AND table_name = ?"
            )
            params = (name.lower(),)
        elif self.engine == "mssql":
            sql = (
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS"
                " WHERE TABLE_NAME = ? AND TABLE_SCHEMA = SCHEMA_NAME()"
            )
            params = (name,)
        else:
            sql = "SELECT column_name FROM user_tab_columns WHERE table_name = ?"
            params = (name.upper(),)
        try:
            rows = self.execute(sql, params).fetchall()
        except sqlite3.Error:
            return set()
        return {str(row[0]).lower() for row in rows}

    def table_exists(self, table: str) -> bool:
        name = table.strip('"')
        if self.engine == "postgresql":
            sql = (
                "SELECT 1 FROM information_schema.tables"
                " WHERE table_schema = current_schema() AND table_name = ?"
            )
            params = (name.lower(),)
        elif self.engine == "mssql":
            sql = (
                "SELECT 1 FROM INFORMATION_SCHEMA.TABLES"
                " WHERE TABLE_NAME = ? AND TABLE_SCHEMA = SCHEMA_NAME()"
            )
            params = (name,)
        else:
            sql = "SELECT 1 FROM user_tables WHERE table_name = ?"
            params = (name.upper(),)
        try:
            return self.execute(sql, params).fetchone() is not None
        except sqlite3.Error:
            return False

    def view_exists(self, view: str) -> bool:
        name = view.strip('"')
        if self.engine == "postgresql":
            sql = (
                "SELECT 1 FROM information_schema.views"
                " WHERE table_schema = current_schema() AND table_name = ?"
            )
            params = (name.lower(),)
        elif self.engine == "mssql":
            sql = (
                "SELECT 1 FROM INFORMATION_SCHEMA.VIEWS"
                " WHERE TABLE_NAME = ? AND TABLE_SCHEMA = SCHEMA_NAME()"
            )
            params = (name,)
        else:
            sql = "SELECT 1 FROM user_views WHERE view_name = ?"
            params = (name.upper(),)
        try:
            return self.execute(sql, params).fetchone() is not None
        except sqlite3.Error:
            return False

    def list_tables(self) -> list[str]:
        if self.engine == "postgresql":
            sql = (
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = current_schema()"
            )
        elif self.engine == "mssql":
            sql = (
                "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES"
                " WHERE TABLE_SCHEMA = SCHEMA_NAME()"
            )
        else:
            sql = "SELECT table_name FROM user_tables"
        try:
            return [str(row[0]).lower() for row in self.execute(sql).fetchall()]
        except sqlite3.Error:
            return []

    def list_views(self) -> list[str]:
        if self.engine == "postgresql":
            sql = (
                "SELECT table_name FROM information_schema.views"
                " WHERE table_schema = current_schema()"
            )
        elif self.engine == "mssql":
            sql = (
                "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.VIEWS"
                " WHERE TABLE_SCHEMA = SCHEMA_NAME()"
            )
        else:
            sql = "SELECT view_name FROM user_views"
        try:
            return [str(row[0]).lower() for row in self.execute(sql).fetchall()]
        except sqlite3.Error:
            return []

    def schema_objects(self) -> set[str]:
        names = set(self.list_tables()) | set(self.list_views())
        if self.engine == "postgresql":
            sql = (
                "SELECT indexname FROM pg_indexes"
                " WHERE schemaname = current_schema()"
            )
        elif self.engine == "mssql":
            sql = (
                "SELECT name FROM sys.indexes"
                " WHERE object_id IN (SELECT object_id FROM sys.tables)"
            )
        else:
            sql = "SELECT index_name FROM user_indexes"
        try:
            names |= {
                str(row[0]).lower() for row in self.execute(sql).fetchall()
            }
        except sqlite3.Error:
            pass
        return names


class _CursorProxy:
    """Мини-курсор для conn.cursor(): выполняет запросы через обёртку."""

    def __init__(self, connection: ExternalConnection):
        self._connection = connection
        self._result = ExternalCursor()

    def execute(self, sql: str, params=()):
        self._result = self._connection.execute(sql, params)
        return self

    def executemany(self, sql: str, seq):
        self._result = self._connection.executemany(sql, seq)
        return self

    def fetchone(self):
        return self._result.fetchone()

    def fetchall(self):
        return self._result.fetchall()

    @property
    def lastrowid(self):
        return self._result.lastrowid

    @property
    def rowcount(self):
        return self._result.rowcount

    def close(self) -> None:
        self._result.close()


# --------------------------------------------------------------------------- #
#  Подключение драйверов
# --------------------------------------------------------------------------- #
def _connect_postgresql(settings: dict, timeout: float):
    try:
        psycopg2 = importlib.import_module("psycopg2")
    except ImportError:
        try:
            psycopg2 = importlib.import_module("psycopg")
        except ImportError as exc:
            raise DatabaseError(
                "Нет драйвера PostgreSQL. " + DRIVER_HINTS["postgresql"]
            ) from exc
    dsn = str(settings.get("dsn") or "").strip()
    if dsn:
        password = str(settings.get("password") or "")
        if password and not dsn_has_password(dsn, "postgresql"):
            updated = apply_password_to_dsn(dsn, password, "postgresql")
            if updated != dsn:
                return psycopg2.connect(updated,
                                        connect_timeout=int(timeout or 10))
            return psycopg2.connect(dsn, password=password,
                                    connect_timeout=int(timeout or 10))
        return psycopg2.connect(dsn, connect_timeout=int(timeout or 10))
    kwargs = {
        "host": str(settings.get("host") or "localhost"),
        "port": int(settings.get("port") or 5432),
        "dbname": str(settings.get("name") or "cmdb"),
        "user": str(settings.get("user") or ""),
        "password": str(settings.get("password") or ""),
        "connect_timeout": max(1, int(timeout or 10)),
    }
    sslmode = str(settings.get("sslmode") or settings.get("ssl_mode") or "").strip()
    if sslmode:
        kwargs["sslmode"] = sslmode
    return psycopg2.connect(**kwargs)


def _connect_mssql(settings: dict, timeout: float):
    try:
        pyodbc = importlib.import_module("pyodbc")
    except ImportError as exc:
        raise DatabaseError(
            "Нет драйвера MSSQL. " + DRIVER_HINTS["mssql"]
        ) from exc
    dsn = str(settings.get("dsn") or "").strip()
    if dsn:
        password = str(settings.get("password") or "")
        updated = apply_password_to_dsn(dsn, password, "mssql")
        return pyodbc.connect(updated, timeout=max(1, int(timeout or 10)))
    driver = str(settings.get("driver") or "").strip()
    if not driver:
        available = list(pyodbc.drivers())
        for candidate in MSSQL_DRIVERS:
            if candidate in available:
                driver = candidate
                break
        if not driver:
            raise DatabaseError(
                "Не найден ODBC Driver for SQL Server. " + DRIVER_HINTS["mssql"]
            )
    host = str(settings.get("host") or "localhost")
    port = int(settings.get("port") or 0)
    windows_auth = bool(settings.get("windows_auth", True))
    if windows_auth or not settings.get("user"):
        # MSSQL: вход от пользователя компьютера (Windows), без логина и пароля.
        auth = ["Trusted_Connection=yes"]
    else:
        auth = []
        if settings.get("user"):
            auth.append(f"UID={settings.get('user')}")
        if settings.get("password"):
            auth.append(f"PWD={settings.get('password')}")
    base = [
        f"DRIVER={{{driver}}}",
        f"DATABASE={settings.get('name') or 'cmdb'}",
        *auth,
        f"Connection Timeout={max(1, int(timeout or 10))}",
    ]
    extra = str(settings.get("options") or "").strip()
    if extra:
        base.append(extra)
    elif "ODBC Driver 18" in driver:
        # Драйвер 18 по умолчанию требует шифрование; для локальной сети
        # сертификат часто самоподписанный.
        base.append("TrustServerCertificate=yes")
    # Если порт указан, сначала пробуем host,port. Локальный экземпляр
    # может не слушать TCP-порт (только Shared Memory/именованный канал):
    # тогда пробуем host без порта.
    servers = [f"{host},{port}", host] if port else [host]
    last_error: Exception | None = None
    for server in servers:
        parts = [base[0], f"SERVER={server}", *base[1:]]
        try:
            return pyodbc.connect(";".join(parts), autocommit=True)
        except Exception as exc:  # noqa: BLE001 - пробуем следующий вариант
            last_error = exc
            if not port:
                break
            logger.info("MSSQL %s недоступен, пробую без порта: %s",
                        server, exc)
    raise last_error or DatabaseError("Не удалось подключиться к MSSQL")


def _connect_oracle(settings: dict, timeout: float):
    try:
        oracledb = importlib.import_module("oracledb")
    except ImportError as exc:
        raise DatabaseError(
            "Нет драйвера Oracle. " + DRIVER_HINTS["oracle"]
        ) from exc
    dsn = str(settings.get("dsn") or "").strip()
    if not dsn:
        host = str(settings.get("host") or "localhost")
        port = int(settings.get("port") or 1521)
        name = str(settings.get("name") or "ORCL")
        dsn = f"{host}:{port}/{name}"
    password = "" if dsn_has_password(dsn, "oracle") else str(
        settings.get("password") or ""
    )
    kwargs = {
        "user": str(settings.get("user") or ""),
        "password": password,
        "dsn": dsn,
    }
    try:
        return oracledb.connect(**kwargs)
    except TypeError as exc:
        text = sanitize(str(exc), [str(settings.get("password") or "")])
        raise DatabaseError(f"Ошибка драйвера Oracle: {text}") from None


def connect_external(engine: object, settings: dict | None = None,
                     timeout: float = 10.0) -> ExternalConnection:
    """Открывает соединение с внешней СУБД и возвращает обёртку."""
    name = normalize_engine(engine)
    if name == "sqlite":
        raise ValueError("connect_external не используется для SQLite")
    data = dict(settings or {})
    secret = str(data.get("password") or "")
    try:
        if name == "postgresql":
            raw = _connect_postgresql(data, timeout)
        elif name == "mssql":
            raw = _connect_mssql(data, timeout)
        else:
            raw = _connect_oracle(data, timeout)
    except DatabaseError as exc:
        text = sanitize(str(exc), [secret])
        if text == str(exc):
            raise
        raise DatabaseError(text) from None
    except Exception as exc:  # noqa: BLE001 - ошибка драйвера
        text = sanitize(f"Не удалось подключиться к {get_dialect(name).title}: {exc}",
                        [secret])
        raise DatabaseError(text) from None
    return ExternalConnection(name, raw, get_dialect(name))


__all__ = [
    "DRIVER_HINTS",
    "DRIVER_MODULES",
    "ExternalConnection",
    "ExternalCursor",
    "Row",
    "connect_external",
    "driver_available",
    "driver_hint",
]
