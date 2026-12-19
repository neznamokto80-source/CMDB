"""
Предупреждение о внешней СУБД.

Живое подключение к PostgreSQL проверено только на заглушках, поэтому при
работе с внешним движком программа один раз за сеанс показывает короткое
предупреждение. Работа при этом не блокируется.
"""
from __future__ import annotations

#: Текст предупреждения для PostgreSQL, MSSQL и Oracle.
WARNING_TEXT = (
    "Внешняя СУБД: подключение проверено только на заглушках. "
    "Сначала протестируйте на копии базы"
)

#: Названия внешних движков и их синонимы из db/dialect.py.
EXTERNAL_ENGINES = (
    "postgresql", "postgres", "pg",
    "mssql", "sqlserver", "sql server",
    "oracle", "oracledb",
)

#: Уже показанные предупреждения: ключ сеанса плюс движок.
_shown: set[tuple[str, str]] = set()


def is_external_engine(engine: object) -> bool:
    """Относится ли движок к внешним СУБД."""
    return str(engine or "").strip().lower() in EXTERNAL_ENGINES


def warning_for_engine(engine: object) -> str:
    """Текст предупреждения для движка; пустая строка для SQLite."""
    try:
        return WARNING_TEXT if is_external_engine(engine) else ""
    except Exception:  # noqa: BLE001 - предупреждение не должно падать
        return ""


def take_warning(engine: object, session: str = "gui") -> str:
    """Возвращает предупреждение один раз за сеанс.

    Повторный вызов с тем же сеансом и движком возвращает пустую строку,
    чтобы окно не показывало один и тот же текст снова.
    """
    text = warning_for_engine(engine)
    if not text:
        return ""
    key = (str(session or ""), str(engine or "").strip().lower())
    if key in _shown:
        return ""
    _shown.add(key)
    return text


def reset_warnings() -> None:
    """Сбрасывает отметки показа: нужно для тестов и нового запуска."""
    _shown.clear()


__all__ = [
    "EXTERNAL_ENGINES",
    "WARNING_TEXT",
    "is_external_engine",
    "reset_warnings",
    "take_warning",
    "warning_for_engine",
]
