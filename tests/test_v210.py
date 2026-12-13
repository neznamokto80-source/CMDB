"""Тесты 2.11.0: описания таблиц, колонок и представлений."""
from __future__ import annotations


def _objects(database) -> tuple[set[str], set[str], dict[str, set[str]]]:
    """Таблицы, представления и колонки каждой таблицы."""
    tables = {
        str(row[0])
        for row in database.query(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%'"
        )
    }
    views = {
        str(row[0])
        for row in database.query("SELECT name FROM sqlite_master WHERE type='view'")
    }
    columns = {
        table: {
            str(row[1]) for row in database.query(f"PRAGMA table_info({table})")
        }
        for table in tables
    }
    return tables, views, columns


def test_every_table_has_description(database):
    """У каждой таблицы есть непустое описание."""
    tables, _views, _columns = _objects(database)
    described = {
        str(row[0])
        for row in database.query(
            "SELECT object_name FROM schema_docs WHERE kind = 'table'"
        )
    }
    assert tables - described == set()
    empty = database.scalar(
        "SELECT COUNT(*) FROM schema_docs WHERE kind = 'table'"
        " AND TRIM(description) = ''"
    )
    assert int(empty) == 0


def test_every_column_has_description(database):
    """У каждой колонки каждой таблицы есть описание."""
    _tables, _views, columns = _objects(database)
    missing: list[str] = []
    for table, names in columns.items():
        described = {
            str(row[0])
            for row in database.query(
                "SELECT column_name FROM schema_docs"
                " WHERE kind = 'column' AND object_name = ?",
                (table,),
            )
        }
        for name in sorted(names - described):
            missing.append(f"{table}.{name}")
    assert missing == []


def test_every_view_has_description(database):
    """У каждого представления есть описание."""
    _tables, views, _columns = _objects(database)
    described = {
        str(row[0])
        for row in database.query(
            "SELECT object_name FROM schema_docs WHERE kind = 'view'"
        )
    }
    assert views - described == set()


def test_descriptions_are_human_readable(database):
    """Описание — короткий текст на русском, а не имя объекта."""
    rows = database.query("SELECT object_name, description FROM schema_docs")
    assert rows
    for row in rows:
        text = str(row["description"]).strip()
        assert len(text) >= 5, row["object_name"]
        assert text != str(row["object_name"])
