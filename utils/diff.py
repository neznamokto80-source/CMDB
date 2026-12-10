"""
Сравнение версий записи.

Diff нужен в двух местах: запись в audit_log.details и окно «Было / Стало».
Служебные поля (row_id, интервалы, автор) в сравнение не входят — иначе
любая правка выглядела бы как изменение всей строки.
"""
from __future__ import annotations

import json

# Поля, которые меняются технически и не являются содержанием записи.
IGNORED_FIELDS = {"row_id", "valid_from", "valid_to", "created_by"}


def diff_dicts(
    before: dict | None,
    after: dict,
    fields: list[str] | tuple[str, ...] | None = None,
) -> dict[str, list]:
    """Возвращает {поле: [было, стало]} только для изменившихся полей."""
    before = before or {}
    names = list(fields) if fields is not None else list(after.keys())
    result: dict[str, list] = {}
    for name in names:
        if name in IGNORED_FIELDS:
            continue
        old = before.get(name)
        new = after.get(name)
        if old != new:
            result[name] = [old, new]
    return result


def diff_to_json(diff: dict[str, list] | None) -> str | None:
    """Diff → JSON для audit_log.details (None, если изменений нет)."""
    if not diff:
        return None
    return json.dumps(diff, ensure_ascii=False)


def diff_from_json(text: str | None) -> dict[str, list]:
    """JSON из audit_log.details → обычный словарь (устойчиво к мусору)."""
    if not text:
        return {}
    try:
        loaded = json.loads(text)
    except (TypeError, ValueError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    return {str(key): value for key, value in loaded.items()}


def describe_action(action: str) -> str:
    """Русская подпись действия из audit_log."""
    return {
        "CREATE": "Создание",
        "UPDATE": "Изменение",
        "DELETE": "Удаление",
        "ATTACH": "Привязка",
        "DETACH": "Отвязка",
    }.get((action or "").upper(), action or "")
