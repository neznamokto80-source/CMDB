"""
Диалекты SQL для SQLite, PostgreSQL, MSSQL и Oracle.

SQLite-диалект ничего не меняет: существующие запросы идут в sqlite3 как
есть. Для внешних СУБД тот же SQL переводится в синтаксис выбранной СУБД:
  * заполнители `?` → `%s` (PostgreSQL), `:1, :2…` (Oracle), `?` (MSSQL);
  * функции: IFNULL → COALESCE, cf() → LOWER(), GROUP_CONCAT → STRING_AGG
    (PostgreSQL, MSSQL) или LISTAGG (Oracle);
  * INSERT OR IGNORE: дубликат пропускается (внешний слой ловит ошибку);
  * LIMIT → FETCH FIRST (Oracle) или OFFSET/FETCH (MSSQL);
  * LIKE → ILIKE (PostgreSQL), || → + (MSSQL);
  * DDL: типы колонок, автоинкремент (IDENTITY), частичные индексы,
    CREATE OR REPLACE / CREATE OR ALTER для представлений.

Здесь нет драйверов СУБД: модуль можно проверять тестами без сервера.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

ENGINES = ("sqlite", "postgresql", "mssql", "oracle")

ENGINE_ALIASES = {
    "sqlite": "sqlite",
    "sqlite3": "sqlite",
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "pg": "postgresql",
    "mssql": "mssql",
    "sqlserver": "mssql",
    "sql server": "mssql",
    "sql_server": "mssql",
    "oracle": "oracle",
    "oracledb": "oracle",
    "ora": "oracle",
}

ENGINE_TITLES = {
    "sqlite": "SQLite",
    "postgresql": "PostgreSQL",
    "mssql": "MSSQL",
    "oracle": "Oracle",
}


def normalize_engine(value: object) -> str:
    """Имя движка БД к каноническому виду: sqlite, postgresql, mssql, oracle."""
    text = str(value or "sqlite").strip().lower().replace("-", "_")
    engine = ENGINE_ALIASES.get(text)
    if engine is None:
        raise ValueError(
            f"Неизвестный движок БД: {value}. "
            "Допустимо: sqlite, postgresql, mssql, oracle."
        )
    return engine


# --------------------------------------------------------------------------- #
#  Разбор SQL: строки, комментарии, скобки
# --------------------------------------------------------------------------- #
def _split_outside_strings(sql: str) -> list[tuple[bool, str]]:
    """Делит SQL на куски: (внутри строки/кавычек или нет, текст).

    Нужно, чтобы замены ключевых слов не трогали содержимое строковых
    литералов: например, 'INSERT OR IGNORE' в комментарии или тексте.
    """
    parts: list[tuple[bool, str]] = []
    buf: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch in ("'", '"'):
            if buf:
                parts.append((False, "".join(buf)))
                buf = []
            quote = ch
            start = i
            i += 1
            while i < n:
                if sql[i] == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            parts.append((True, sql[start:i]))
            continue
        buf.append(ch)
        i += 1
    if buf:
        parts.append((False, "".join(buf)))
    return parts


def _replace_outside(sql: str, func) -> str:
    """Применяет func к тексту вне строковых литералов."""
    return "".join(text if inside else func(text)
                   for inside, text in _split_outside_strings(sql))


def split_scripts(script: str) -> list[str]:
    """Разбивает скрипт на операторы по «;» вне строк и комментариев."""
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if ch == "-" and i + 1 < n and script[i + 1] == "-":
            end = script.find("\n", i)
            if end == -1:
                break
            i = end + 1
            continue
        if ch == "/" and i + 1 < n and script[i + 1] == "*":
            end = script.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        if ch in ("'", '"'):
            quote = ch
            start = i
            i += 1
            while i < n:
                if script[i] == quote:
                    if i + 1 < n and script[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            buf.append(script[start:i])
            continue
        if ch == ";":
            text = "".join(buf).strip()
            if text:
                statements.append(text)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    text = "".join(buf).strip()
    if text:
        statements.append(text)
    return statements


def oracle_default_before_not_null(text: str) -> str:
    """Oracle требует `DEFAULT expr NOT NULL`, а не `NOT NULL DEFAULT expr`."""
    pattern = re.compile(r"\bNOT\s+NULL\s+DEFAULT\s+", re.I)
    pos = 0
    while True:
        match = pattern.search(text, pos)
        if match is None:
            return text
        i = match.end()
        n = len(text)
        start = i
        if i < n and text[i] == "'":
            i += 1
            while i < n:
                if text[i] == "'":
                    if i + 1 < n and text[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
        elif i < n and text[i] == "(":
            depth = 0
            while i < n:
                ch = text[i]
                if ch == "'":
                    i += 1
                    while i < n:
                        if text[i] == "'":
                            if i + 1 < n and text[i + 1] == "'":
                                i += 2
                                continue
                            i += 1
                            break
                        i += 1
                    continue
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
        else:
            while i < n and not text[i].isspace() and text[i] not in ",;":
                i += 1
        expr = text[start:i]
        replacement = f"DEFAULT {expr} NOT NULL"
        text = text[:match.start()] + replacement + text[i:]
        pos = match.start() + len(replacement)


def split_top_level(text: str, separator: str = ",") -> list[str]:
    """Делит текст по разделителю вне скобок и строк."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"'):
            quote = ch
            start = i
            i += 1
            while i < n:
                if text[i] == quote:
                    if i + 1 < n and text[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            buf.append(text[start:i])
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == separator and depth == 0:
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


# --------------------------------------------------------------------------- #
#  Перевод запросов
# --------------------------------------------------------------------------- #
@dataclass
class Translation:
    """Результат перевода запроса."""

    sql: str
    ignore_duplicate: bool = False


class Dialect:
    """Базовый диалект SQLite: запросы не меняются."""

    name = "sqlite"
    title = "SQLite"
    placeholder = "?"

    def translate_runtime(self, sql: str) -> Translation:
        return Translation(sql)

    def placeholders(self, sql: str, params) -> str:
        return sql

    def bind_params(self, params):
        """Параметры для драйвера (список/кортеж или словарь)."""
        if isinstance(params, dict):
            return params
        return list(params or ())

    def translate_ddl(self, statement: str,
                      extra_indexed: dict | None = None) -> str:
        return statement

    def script_index_columns(self, script: str) -> dict[str, set[str]]:
        """Колонки из CREATE INDEX всего скрипта: таблица → колонки.

        Нужно MSSQL: текстовые колонки индексов получают NVARCHAR(450),
        иначе SQL Server не даёт создать индекс по NVARCHAR(MAX).
        """
        return {}

    def is_unique_error(self, exc: BaseException) -> bool:
        return False

    def is_exists_error(self, exc: BaseException) -> bool:
        return False

    def translate_error(self, exc: BaseException) -> BaseException:
        return exc

    def timestamp_now(self) -> str:
        return "datetime('now')"


class ExternalDialect(Dialect):
    """Общая часть диалектов PostgreSQL, MSSQL и Oracle."""

    #: Зарезервированные слова Oracle, которые встречаются как имена колонок.
    reserved_columns: tuple[str, ...] = ()

    def quote_columns(self, text: str) -> str:
        """Заключает зарезервированные имена колонок в кавычки."""
        if not self.reserved_columns:
            return text
        pattern = re.compile(
            r"\b(" + "|".join(self.reserved_columns) + r")\b", re.I
        )
        return _replace_outside(
            text, lambda t: pattern.sub(lambda m: f'"{m.group(1).lower()}"', t)
        )

    def translate_runtime(self, sql: str) -> Translation:
        text, ignore = self.base_translate(sql)
        return Translation(text, ignore)

    def base_translate(self, sql: str) -> tuple[str, bool]:
        """Общие замены функций и конструкций SQLite."""
        # INSERT OR IGNORE распознаём до замен: дальше слово IGNORE исчезает.
        plain = "".join(
            text for inside, text in _split_outside_strings(sql) if not inside
        )
        ignore = bool(re.search(r"\bINSERT\s+OR\s+IGNORE\b", plain, re.I))

        # datetime('now') заменяем до разбора строк: кавычки внутри вызова.
        sql = re.sub(
            r"datetime\s*\(\s*'now'\s*\)", self.timestamp_now(), sql,
            flags=re.IGNORECASE,
        )

        def repl(text: str) -> str:
            text = re.sub(r"\bIFNULL\s*\(", "COALESCE(", text, flags=re.I)
            text = re.sub(r"\bcf\s*\(", "LOWER(", text, flags=re.I)
            text = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b",
                          "INSERT INTO", text, flags=re.I)
            text = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+",
                          "INSERT ", text, flags=re.I)
            text = re.sub(r"\bINSERT\s+OR\s+REPLACE\s+INTO\b",
                          "INSERT INTO", text, flags=re.I)
            text = re.sub(
                r"\b([A-Za-z_][\w.]*)\s*=\s*\?\s+COLLATE\s+NOCASE\b",
                r"LOWER(\1) = LOWER(?)", text, flags=re.I,
            )
            text = re.sub(r"\s+COLLATE\s+NOCASE\b", "", text, flags=re.I)
            if self.name in ("mssql", "oracle"):
                # Булево выражение в ORDER BY запрещено: заменяем на CASE.
                text = re.sub(
                    r"([\w.\"]+)\s+IS\s+(NOT\s+)?NULL\s+(ASC|DESC)\b",
                    lambda m: (
                        f"CASE WHEN {m.group(1)} IS "
                        f"{(m.group(2) or '').strip()} NULL".replace("  ", " ")
                        + f" THEN 1 ELSE 0 END {m.group(3)}"
                    ),
                    text, flags=re.I,
                )
            if self.name == "mssql":
                text = re.sub(r"\bAS\s+TEXT\b", "AS NVARCHAR(MAX)",
                              text, flags=re.I)
                text = re.sub(r"\blength\s*\(", "LEN(", text, flags=re.I)
            elif self.name == "oracle":
                text = re.sub(r"\bAS\s+TEXT\b", "AS VARCHAR2(4000)",
                              text, flags=re.I)
                text = re.sub(r"\bAS\s+REAL\b", "AS BINARY_DOUBLE",
                              text, flags=re.I)
            return text

        sql = _replace_outside(sql, repl)
        sql = self.group_concat(sql)
        sql = self.limit(sql)
        return sql, ignore

    def group_concat(self, sql: str) -> str:
        """GROUP_CONCAT(expr, sep) → строковая агрегация СУБД."""
        out: list[str] = []
        i = 0
        n = len(sql)
        pattern = re.compile(r"GROUP_CONCAT\s*\(", re.I)
        while True:
            match = pattern.search(sql, i)
            if match is None:
                out.append(sql[i:])
                break
            out.append(sql[i:match.start()])
            depth = 1
            j = match.end()
            while j < n and depth > 0:
                ch = sql[j]
                if ch in ("'", '"'):
                    quote = ch
                    j += 1
                    while j < n:
                        if sql[j] == quote:
                            if j + 1 < n and sql[j + 1] == quote:
                                j += 2
                                continue
                            j += 1
                            break
                        j += 1
                    continue
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                j += 1
            inner = sql[match.end():j - 1]
            args = split_top_level(inner)
            expr = args[0].strip()
            sep = args[1].strip() if len(args) > 1 else "','"
            if self.name == "oracle":
                # LISTAGG требует WITHIN GROUP; порядок — по выражению.
                out.append(
                    f"LISTAGG({expr}, {sep}) WITHIN GROUP (ORDER BY {expr})"
                )
            else:
                out.append(f"STRING_AGG({expr}, {sep})")
            i = j
        return "".join(out)

    def limit(self, sql: str) -> str:
        return sql

    def placeholders(self, sql: str, params) -> str:
        if self.name == "postgresql":
            has_params = bool(params)
            if has_params:
                # psycopg2 воспринимает % как маркер формата: экранируем.
                sql = _replace_outside(sql, lambda t: t.replace("%", "%%"))
            return _replace_outside(
                sql, lambda t: t.replace("?", "%s")
            )
        if self.name == "oracle":
            counter = 0

            def convert(text: str) -> str:
                nonlocal counter

                def one(_match):
                    nonlocal counter
                    counter += 1
                    return f":{counter}"

                return re.sub(r"\?", one, text)

            return _replace_outside(sql, convert)
        return sql

    # --- DDL -------------------------------------------------------------- #
    def indexed_text_columns(self, table: str, body: str,
                             parts: list[str]) -> set[str]:
        """Текстовые колонки, которые попадают в первичный ключ или индекс."""
        columns: set[str] = set()
        table_name = table.strip('"').lower()
        for match in re.finditer(
            r"(?:PRIMARY\s+KEY|UNIQUE)\s*\(([^)]+)\)", body, re.I
        ):
            for item in match.group(1).split(","):
                name = item.strip().strip('"').split()[0].lower()
                columns.add(name)
        for part in parts:
            text = part.strip()
            if not text:
                continue
            match = re.match(r'^"?([A-Za-z_]\w*)"?\s+(TEXT|INTEGER|REAL)\b(.*)$',
                             text, re.I | re.S)
            if not match:
                continue
            tail = match.group(3)
            if re.search(r"\bPRIMARY\s+KEY\b|\bUNIQUE\b", tail, re.I):
                columns.add(match.group(1).lower())
        if table_name.startswith("attr_"):
            # У attr-таблиц уникальный индекс по value_text создаётся отдельно.
            columns.add("value_text")
        return columns

    def text_type(self, table: str, column: str, indexed: bool) -> str:
        return "TEXT"

    def int_type(self) -> str:
        return "INTEGER"

    def real_type(self) -> str:
        return "REAL"

    def identity_primary_key(self) -> str:
        return "INTEGER PRIMARY KEY AUTOINCREMENT"

    def script_index_columns(self, script: str) -> dict[str, set[str]]:
        """Колонки из CREATE INDEX всего скрипта: таблица → колонки."""
        result: dict[str, set[str]] = {}
        pattern = re.compile(
            r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?"
            r'(?:"[^"]+"|\w+)\s+ON\s+("[^"]+"|\w+)\s*\(([^)]*)\)',
            re.I,
        )
        for match in pattern.finditer(script):
            table = match.group(1).strip('"').lower()
            columns = result.setdefault(table, set())
            for item in match.group(2).split(","):
                token = item.strip().strip('"').split()
                if token:
                    columns.add(token[0].strip('"').lower())
        return result

    def translate_table(self, statement: str,
                        extra_indexed: dict | None = None) -> str:
        # Значения по умолчанию в DDL тоже бывают функциями SQLite:
        # DEFAULT (datetime('now')). Переводим их до разбора колонок.
        statement = re.sub(
            r"datetime\s*\(\s*'now'\s*\)", self.timestamp_now(), statement,
            flags=re.IGNORECASE,
        )
        match = re.match(
            r"(\s*CREATE\s+TABLE\s+)(IF\s+NOT\s+EXISTS\s+)?"
            r'("[^"]+"|\w+)\s*\((.*)\)\s*$',
            statement, re.I | re.S,
        )
        if not match:
            return statement
        head, if_not_exists, table, body = match.groups()
        table_clean = table.strip('"')
        if self.name in ("mssql", "oracle"):
            if_not_exists = ""
        parts = split_top_level(body)
        indexed = self.indexed_text_columns(table_clean, body, parts)
        if extra_indexed:
            indexed |= set(extra_indexed.get(table_clean.lower(), set()))
        new_parts: list[str] = []
        for part in parts:
            text = part
            column = re.match(
                r'\s*"?([A-Za-z_]\w*)"?\s+(TEXT|INTEGER|REAL)\b(.*)$',
                text, re.I | re.S,
            )
            if column:
                name, kind, tail = column.group(1), column.group(2).upper(), column.group(3)
                if (kind == "INTEGER"
                        and re.search(r"\bPRIMARY\s+KEY\b", tail, re.I)
                        and not re.search(r"\b(?:GENERATED|IDENTITY)\b", tail, re.I)):
                    # В SQLite INTEGER PRIMARY KEY — псевдоним rowid и
                    # заполняется сам. Во внешних СУБД это IDENTITY.
                    tail = re.sub(
                        r"\bPRIMARY\s+KEY(?:\s+AUTOINCREMENT)?\b", "",
                        tail, flags=re.I,
                    )
                    text = f"    {name} {self.identity_primary_key()}{tail}"
                else:
                    if kind == "TEXT":
                        sql_type = self.text_type(
                            table_clean, name, name.lower() in indexed
                        )
                    elif kind == "INTEGER":
                        sql_type = self.int_type()
                    else:
                        sql_type = self.real_type()
                    text = f"    {name} {sql_type}{tail}"
                if self.name == "oracle":
                    if name.lower() in self.reserved_columns:
                        name = f'"{name.lower()}"'
                    text = f"    {name} " + text.split(None, 1)[1]
                    # Oracle требует DEFAULT до NOT NULL.
                    text = oracle_default_before_not_null(text)
                    if re.search(r"DEFAULT\s+''", text, re.I):
                        # В Oracle пустая строка — это NULL: снимаем NOT NULL
                        # у колонок со значением по умолчанию ''.
                        text = re.sub(r"\bNOT\s+NULL\b", "", text, flags=re.I)
                        text = re.sub(
                            r"DEFAULT\s+''", "DEFAULT NULL", text, flags=re.I
                        )
            new_parts.append(text)
        if self.name == "oracle":
            # В Oracle имена без кавычек приводятся к верхнему регистру;
            # запросы тоже без кавычек, поэтому кавычки в DDL убираем.
            table = table_clean
        if_not = "IF NOT EXISTS " if if_not_exists else ""
        return f"{head.strip()} {if_not}{table} (\n" + ",\n".join(new_parts) + "\n)"

    def translate_index(self, statement: str) -> str:
        match = re.match(
            r"\s*CREATE\s+(UNIQUE\s+)?INDEX\s+(IF\s+NOT\s+EXISTS\s+)?"
            r'("[^"]+"|\w+)\s+ON\s+("[^"]+"|\w+)\s*\((.+?)\)\s*'
            r"(WHERE\s+.+)?$",
            statement, re.I | re.S,
        )
        if not match:
            return statement
        unique, if_not_exists, name, table, columns, where = match.groups()
        unique_sql = "UNIQUE " if unique else ""
        where = (where or "").strip()
        if self.name == "postgresql":
            if_not = "IF NOT EXISTS " if if_not_exists else ""
            sql = (
                f"CREATE {unique_sql}INDEX {if_not}{name} ON {table}"
                f"({columns})"
            )
            return sql + (f" {where}" if where else "")
        if self.name == "mssql":
            sql = f"CREATE {unique_sql}INDEX {name} ON {table}({columns})"
            return sql + (f" {where}" if where else "")
        # Oracle не умеет частичные индексы. Уникальность актуальных
        # версий задаётся функциональным индексом по CASE.
        if unique and where and re.search(r"valid_to\s+IS\s+NULL", where, re.I):
            items = []
            for item in split_top_level(columns):
                expr = re.sub(r"\s+(ASC|DESC)\s*$", "", item.strip(), flags=re.I)
                items.append(f"CASE WHEN valid_to IS NULL THEN {expr} END")
            return (
                f"CREATE UNIQUE INDEX {name} ON {table}"
                f"({', '.join(items)})"
            )
        sql = f"CREATE {unique_sql}INDEX {name} ON {table}({columns})"
        return sql

    def translate_view(self, statement: str) -> str:
        # SQLite-функции внутри представлений переводим теми же правилами.
        translated = self.translate_runtime(statement).sql
        if self.name == "postgresql":
            return re.sub(r"\bCREATE\s+VIEW\b", "CREATE OR REPLACE VIEW",
                          translated, count=1, flags=re.I)
        if self.name == "oracle":
            return re.sub(r"\bCREATE\s+VIEW\b", "CREATE OR REPLACE VIEW",
                          translated, count=1, flags=re.I)
        # MSSQL: ORDER BY во VIEW допустим только с TOP.
        result = re.sub(r"\bCREATE\s+VIEW\b", "CREATE OR ALTER VIEW",
                        translated, count=1, flags=re.I)
        if re.search(r"\bORDER\s+BY\b", result, re.I) and not re.search(
            r"\bTOP\b", result, re.I
        ):
            result = re.sub(r"\bSELECT\b", "SELECT TOP 100 PERCENT",
                            result, count=1, flags=re.I)
        return result

    def translate_ddl(self, statement: str,
                      extra_indexed: dict | None = None) -> str:
        text = statement.strip()
        if re.match(r"CREATE\s+TABLE\b", text, re.I):
            return self.translate_table(text, extra_indexed)
        if re.match(r"CREATE\s+(UNIQUE\s+)?INDEX\b", text, re.I):
            return self.translate_index(text)
        if re.match(r"CREATE\s+VIEW\b", text, re.I):
            return self.translate_view(text)
        if re.match(r"DROP\s+VIEW\s+IF\s+EXISTS\b", text, re.I) and self.name == "oracle":
            # В Oracle нет DROP VIEW IF EXISTS: представления создаются
            # через CREATE OR REPLACE, удалять их заранее не нужно.
            return ""
        if self.name in ("mssql", "oracle"):
            text = re.sub(r"\bIF\s+NOT\s+EXISTS\b", "", text, flags=re.I)
        return text


class PostgresDialect(ExternalDialect):
    name = "postgresql"
    title = "PostgreSQL"
    placeholder = "%s"

    def translate_runtime(self, sql: str) -> Translation:
        text, ignore = self.base_translate(sql)
        text = _replace_outside(
            text, lambda t: re.sub(r"\bLIKE\b", "ILIKE", t, flags=re.I)
        )
        if ignore:
            # PostgreSQL: дубликат пропускает сама БД, без ошибки и отката
            # транзакции.
            text = text.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
            ignore = False
        return Translation(text, ignore)

    def real_type(self) -> str:
        return "DOUBLE PRECISION"

    def identity_primary_key(self) -> str:
        return "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"

    def timestamp_now(self) -> str:
        return (
            "to_char((now() AT TIME ZONE 'UTC'),"
            " 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"
        )

    def is_unique_error(self, exc: BaseException) -> bool:
        return type(exc).__name__ in ("UniqueViolation", "IntegrityError") or (
            getattr(exc, "pgcode", "") == "23505"
        )

    def is_exists_error(self, exc: BaseException) -> bool:
        return getattr(exc, "pgcode", "") in ("42P07", "42710", "42701")

    def translate_error(self, exc: BaseException) -> BaseException:
        import sqlite3

        from utils.secrets_store import sanitize

        name = type(exc).__name__
        text = sanitize(str(exc))
        if name in ("UniqueViolation", "IntegrityError") or getattr(
            exc, "pgcode", ""
        ) in ("23505", "23503", "23502", "23514"):
            return sqlite3.IntegrityError(text)
        if name in ("OperationalError", "InterfaceError") or getattr(
            exc, "pgcode", ""
        ) in ("40001", "40P01", "57014", "53300"):
            return sqlite3.OperationalError(text)
        return sqlite3.DatabaseError(text)


class MssqlDialect(ExternalDialect):
    name = "mssql"
    title = "MSSQL"
    placeholder = "?"

    def translate_ddl(self, statement: str,
                      extra_indexed: dict | None = None) -> str:
        text = super().translate_ddl(statement, extra_indexed)
        return _replace_outside(
            text,
            lambda t: re.sub(r"\blength\s*\(", "LEN(", t, flags=re.I),
        )

    def translate_runtime(self, sql: str) -> Translation:
        text, ignore = self.base_translate(sql)
        text = _replace_outside(
            text, lambda t: t.replace("||", "+")
        )
        text = _replace_outside(
            text, lambda t: re.sub(r"\bsubstr\s*\(", "SUBSTRING(", t, flags=re.I)
        )
        return Translation(text, ignore)

    def limit(self, sql: str) -> str:
        """LIMIT → ORDER BY (SELECT NULL) OFFSET 0 ROWS FETCH NEXT n ROWS ONLY.

        Если в том же SELECT уже есть ORDER BY, он остаётся; иначе
        добавляется ORDER BY (SELECT NULL), потому что MSSQL требует ORDER BY
        для OFFSET/FETCH.
        """
        matches = list(re.finditer(r"\bLIMIT\s+(\?|\d+)", sql, re.I))
        for match in reversed(matches):
            amount = match.group(1)
            start = match.start()
            depth = 0
            select_pos = 0
            i = start - 1
            while i >= 0:
                ch = sql[i]
                if ch == "'":
                    # Пропускаем строковый литерал назад.
                    j = i - 1
                    while j >= 0:
                        if sql[j] == "'":
                            if j > 0 and sql[j - 1] == "'":
                                j -= 2
                                continue
                            break
                        j -= 1
                    i = j - 1
                    continue
                if ch == ")":
                    depth += 1
                elif ch == "(":
                    if depth == 0:
                        break
                    depth -= 1
                if depth == 0:
                    before = sql[:i + 1]
                    if re.search(r"\bSELECT\b", before[-600:], re.I):
                        select_match = list(
                            re.finditer(r"\bSELECT\b", before[-600:], re.I)
                        )[-1]
                        select_pos = max(0, i + 1 - 600) + select_match.start()
                        break
                i -= 1
            segment = sql[select_pos:start]
            has_order = bool(re.search(r"\bORDER\s+BY\b", segment, re.I))
            tail = f"OFFSET 0 ROWS FETCH NEXT {amount} ROWS ONLY"
            if not has_order:
                tail = "ORDER BY (SELECT NULL) " + tail
            sql = sql[:start] + tail + sql[match.end():]
        return sql

    def int_type(self) -> str:
        return "INT"

    def real_type(self) -> str:
        return "FLOAT"

    def text_type(self, table: str, column: str, indexed: bool) -> str:
        return "NVARCHAR(450)" if indexed else "NVARCHAR(MAX)"

    def identity_primary_key(self) -> str:
        return "INT IDENTITY(1,1) PRIMARY KEY"

    def timestamp_now(self) -> str:
        return "CONVERT(VARCHAR(20), GETUTCDATE(), 127)"

    @staticmethod
    def _has_code(exc: BaseException, *codes: int) -> bool:
        """Есть ли код ошибки SQL Server в тексте pyodbc.

        pyodbc кладёт в args[0] SQLSTATE, а номер ошибки — в текст:
        «… (2714) (SQLExecDirectW)».
        """
        args = getattr(exc, "args", ())
        if args and isinstance(args[0], int):
            return args[0] in codes
        text = " ".join(str(item) for item in args)
        return any(f"({code})" in text for code in codes)

    def is_unique_error(self, exc: BaseException) -> bool:
        text = str(exc).lower()
        return self._has_code(exc, 2627, 2601) or (
            "duplicate key" in text or "unique" in text
        )

    def is_exists_error(self, exc: BaseException) -> bool:
        return self._has_code(exc, 2714, 1913)

    def translate_error(self, exc: BaseException) -> BaseException:
        import sqlite3

        from utils.secrets_store import sanitize

        text = sanitize(str(exc))
        if self.is_unique_error(exc) or self._has_code(exc, 547, 515, 2628):
            return sqlite3.IntegrityError(text)
        return sqlite3.OperationalError(text)


class OracleDialect(ExternalDialect):
    name = "oracle"
    title = "Oracle"
    placeholder = ":1"
    reserved_columns = ("comment", "size")

    def translate_runtime(self, sql: str) -> Translation:
        result = super().translate_runtime(sql)
        text = self.quote_columns(result.sql)
        # Oracle не разрешает AS перед псевдонимом таблицы/подзапроса
        # (и перед псевдонимом колонки-выражения). Убираем AS после «)».
        text = _replace_outside(
            text,
            lambda t: re.sub(r"\)\s+AS\s+([A-Za-z_]\w*)", r") \1", t),
        )
        # В Oracle пустая строка — NULL: сравнение с '' заменяем на IS NULL.
        text = re.sub(r"([\w.()]+|\"[^\"]+\")\s*<>\s*''",
                      r"\1 IS NOT NULL", text)
        text = re.sub(r"([\w.()]+|\"[^\"]+\")\s*=\s*''",
                      r"\1 IS NULL", text)
        return Translation(text, result.ignore_duplicate)

    def limit(self, sql: str) -> str:
        return _replace_outside(
            sql,
            lambda t: re.sub(
                r"\bLIMIT\s+(\?|\d+)", r"FETCH FIRST \1 ROWS ONLY", t,
                flags=re.I,
            ),
        )

    def int_type(self) -> str:
        return "NUMBER(10)"

    def real_type(self) -> str:
        return "BINARY_DOUBLE"

    def text_type(self, table: str, column: str, indexed: bool) -> str:
        return "VARCHAR2(450 CHAR)" if indexed else "VARCHAR2(4000 CHAR)"

    def identity_primary_key(self) -> str:
        return "NUMBER(19) GENERATED BY DEFAULT ON NULL AS IDENTITY PRIMARY KEY"

    def timestamp_now(self) -> str:
        return (
            "TO_CHAR(SYS_EXTRACT_UTC(SYSTIMESTAMP),"
            " 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"
        )

    def is_unique_error(self, exc: BaseException) -> bool:
        text = str(exc).upper()
        return "ORA-00001" in text or type(exc).__name__ == "IntegrityError"

    def is_exists_error(self, exc: BaseException) -> bool:
        text = str(exc).upper()
        return any(
            code in text
            for code in ("ORA-00955", "ORA-01408", "ORA-02260")
        )

    def translate_error(self, exc: BaseException) -> BaseException:
        import sqlite3

        from utils.secrets_store import sanitize

        text = sanitize(str(exc))
        upper = text.upper()
        if self.is_unique_error(exc) or any(
            code in upper for code in ("ORA-02290", "ORA-02291", "ORA-01400")
        ):
            return sqlite3.IntegrityError(text)
        return sqlite3.OperationalError(text)


_DIALECTS = {
    "sqlite": Dialect(),
    "postgresql": PostgresDialect(),
    "mssql": MssqlDialect(),
    "oracle": OracleDialect(),
}


def get_dialect(engine: object) -> Dialect:
    """Диалект по имени движка (с синонимами)."""
    return _DIALECTS[normalize_engine(engine)]


__all__ = [
    "Dialect",
    "ENGINES",
    "ENGINE_TITLES",
    "ExternalDialect",
    "MssqlDialect",
    "OracleDialect",
    "PostgresDialect",
    "Translation",
    "get_dialect",
    "normalize_engine",
    "split_scripts",
    "split_top_level",
]
