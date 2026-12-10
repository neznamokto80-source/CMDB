"""
Единый формат времени.

В БД все метки времени хранятся строкой UTC ISO-8601 с микросекундами и
суффиксом Z: 2026-12-10T08:15:42.123456Z. Такой вид:
  * сортируется как обычная строка (важно для SCD2-сравнений в SQL);
  * не зависит от часового пояса рабочей станции;
  * не теряет точность при двух правках в одну секунду.

В интерфейсе значения показываются в локальном времени.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

# Формат хранения в БД.
ISO_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

# Формат отображения в интерфейсе и экспорте.
DISPLAY_FORMAT = "%d.%m.%Y %H:%M:%S"


def now_utc() -> str:
    """Текущий момент в формате хранения (UTC, микросекунды)."""
    return datetime.now(timezone.utc).strftime(ISO_FORMAT)


def to_utc_iso(moment: datetime) -> str:
    """Переводит datetime (naive считается локальным) в строку хранения."""
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(timezone.utc).strftime(ISO_FORMAT)


def parse_iso(text: str) -> datetime:
    """Разбирает строку хранения в осведомлённый о зоне UTC datetime."""
    value = (text or "").strip()
    if not value:
        raise ValueError("Пустая дата")
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def to_local_text(text: str) -> str:
    """Строка хранения → локальная дата для таблиц и форм (или пусто)."""
    if not text:
        return ""
    try:
        return parse_iso(text).astimezone().strftime(DISPLAY_FORMAT)
    except ValueError:
        return text


def next_after(previous: str) -> str:
    """Момент строго больше previous — защита от CHECK (valid_to > valid_from).

    Если системные часы отстают или правка идёт в ту же микросекунду,
    новая версия начинается на 1 микросекунду позже предыдущей.
    """
    moment = datetime.now(timezone.utc)
    try:
        base = parse_iso(previous)
    except ValueError:
        return moment.strftime(ISO_FORMAT)
    if moment <= base:
        moment = base + timedelta(microseconds=1)
    return moment.strftime(ISO_FORMAT)
