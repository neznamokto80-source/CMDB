"""Тесты исправлений живой проверки PostgreSQL/MSSQL (ветка 3.26.2).

Серверы не нужны: проверяются перевод диалектов, сгенерированная схема и
SQL-запросы сервисов, на которых ломались внешние СУБД.
"""
from __future__ import annotations

from pathlib import Path

from db.connection import schema_full_sql
from db.dialect import get_dialect
from repositories.statuses import StatusRepository
from services.consistency_service import ConsistencyService
from services.report_service import ReportService
from services.search_service import SearchService

ROOT = Path(__file__).resolve().parent.parent


class _Recorder:
    """Двойник Database: запоминает SQL и возвращает пустой результат."""

    def __init__(self):
        self.queries: list[tuple] = []

    def query(self, sql, params=None):
        self.queries.append((sql, params))
        return []

    def query_one(self, sql, params=None):
        self.queries.append((sql, params))
        return None

    def scalar(self, sql, params=None, default=None):
        self.queries.append((sql, params))
        return default


def test_ddl_datetime_now_translated_to_native_default():
    """DEFAULT (datetime('now')) в DDL не должен доходить до PG и MSSQL."""
    ddl = (
        "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "created_at TEXT DEFAULT (datetime('now')))"
    )
    for engine, marker in (
        ("postgresql", "TO_CHAR"),
        ("mssql", "GETUTCDATE"),
        ("oracle", "SYS_EXTRACT_UTC"),
    ):
        sql = get_dialect(engine).translate_table(ddl)
        assert "datetime('now')" not in sql.lower(), engine
        assert marker in sql.upper(), f"{engine}: {sql}"


def test_schema_full_is_actual_and_seed_skips_identity_columns():
    """schema_full.sql содержит TOTP-поля, а seed не задаёт status_id явно."""
    sql = schema_full_sql()
    assert "totp_enabled" in sql and "totp_secret" in sql
    assert "totp_locked_until" in sql
    assert "INSERT OR IGNORE INTO statuses(code, label" in sql
    assert "INSERT OR IGNORE INTO statuses(status_id" not in sql
    assert "INSERT OR IGNORE INTO entity_types(code, title)" in sql
    assert "INSERT OR IGNORE INTO entity_types(type_id" not in sql


def test_status_usage_subquery_has_alias():
    """Подзапрос в StatusRepository.usage имеет псевдоним (нужен MSSQL)."""
    db = _Recorder()
    StatusRepository(db).usage("active")
    sql = db.queries[-1][0]
    assert sql.rstrip().endswith("AS status_usage")
    assert "UNION ALL" in sql


def test_workplaces_search_uses_derived_table():
    """Псевдоним devices доступен в WHERE через производную таблицу."""
    db = _Recorder()
    SearchService(db)._workplaces("%x%", 10)
    sql = db.queries[-1][0]
    assert ") AS w_all" in sql
    assert "cf(w_all.devices)" in sql
    assert "WHERE w_all.valid_to IS NULL" in sql


def test_reports_group_by_only_real_expressions():
    """В отчётах нет GROUP BY 1 и групп по неполному набору колонок."""
    db = _Recorder()
    service = ReportService(db)
    service._report_by_cabinet(30)
    service._report_models(30)
    service._report_load_by_user(30)
    sqls = [item[0] for item in db.queries]
    assert sqls, "запросы отчётов не выполнялись"
    for sql in sqls:
        assert "GROUP BY 1" not in sql.upper(), sql
    load_sql = [sql for sql in sqls if "user_equipment" in sql][0]
    assert "GROUP BY u.login, u.fio, u.department" in load_sql


def test_consistency_checks_cast_ids_before_concat():
    """Склейка числовых id идёт через CAST(... AS TEXT) (MSSQL: ошибка 245)."""
    sqls = [sql for _title, sql in ConsistencyService(_Recorder())._checks()]
    assert sqls
    for sql in sqls:
        if "|| ' / ' ||" in sql:
            assert "CAST(" in sql, sql
    check_sql = [sql for sql in sqls if "workplace_equipment_data" in sql][0]
    assert "CAST(e.workplace_id AS TEXT)" in check_sql
    assert "CAST(e.device_id AS TEXT)" in check_sql


def test_itsm_service_has_no_sqlite_only_syntax():
    """В services/itsm_service.py нет ON CONFLICT и PRAGMA table_info."""
    source = (ROOT / "services" / "itsm_service.py").read_text(encoding="utf-8")
    assert "ON CONFLICT" not in source
    assert "PRAGMA table_info" not in source


def test_itsm_ticket_columns_have_no_duplicate_created_by():
    """created_by не попадает в INSERT дважды (PG: column specified more than once)."""
    from services import itsm_service

    sql_part = itsm_service.TICKET_COLUMNS
    assert sql_part.count("created_by") <= 1
    source = (ROOT / "services" / "itsm_service.py").read_text(encoding="utf-8")
    assert 'name != "created_by"' in source
    assert 'table_columns(conn, "tickets_data")' in source


def test_web_external_db_path_is_path_not_target():
    """Веб-версия держит db_path путём, а внешнюю цель — в db_target."""
    source = (ROOT / "web" / "main.py").read_text(encoding="utf-8")
    assert "application.state.db_target" in source
    assert 'application.state.db_path = (\n        Path(database.path) if external' in source
    assert "if external:\n        application.state.itsm_database = database" in source
