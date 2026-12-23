"""Настройка видимости и порядка столбцов таблиц.

Настройка своя у каждой вкладки и хранится в профиле пользователя, в
config.json в разделе ``ui.columns``:

    "columns": {
      "laptops": {"order": ["inventory_no", "model"], "hidden": ["serial_no"]}
    }

Функции чтения и записи не зависят от Qt: их удобно проверять тестами.
Порядок и скрытые столбцы всегда приводятся к известным колонкам вкладки,
поэтому старая или повреждённая настройка не ломает таблицу.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: Раздел и ключ config.json, где лежат настройки столбцов.
SETTINGS_SECTION = "ui"
SETTINGS_KEY = "columns"


def normalize_columns(columns) -> list[tuple[str, str]]:
    """Приводит описание колонок к списку пар (ключ, подпись)."""
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in columns or ():
        if isinstance(item, str):
            key, label = item, item
        elif isinstance(item, dict):
            key = str(item.get("key") or item.get("attr") or "")
            label = str(item.get("label") or item.get("header") or key)
        elif hasattr(item, "attr") and hasattr(item, "header"):
            key, label = str(item.attr), str(item.header)
        else:
            key = str(item[0])
            label = str(item[1]) if len(item) > 1 else key
        key = key.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append((key, label or key))
    return result


def default_column_settings(columns) -> dict:
    """Настройка по умолчанию: все столбцы видны в исходном порядке."""
    defs = normalize_columns(columns)
    return {"order": [key for key, _label in defs], "hidden": []}


def normalize_column_settings(columns, settings) -> dict:
    """Проверяет настройку: только известные колонки, все в порядке."""
    defs = normalize_columns(columns)
    keys = [key for key, _label in defs]
    known = set(keys)
    raw = settings if isinstance(settings, dict) else {}
    result_order: list[str] = []
    for raw_key in raw.get("order") or ():
        key = str(raw_key or "")
        if key in known and key not in result_order:
            result_order.append(key)
    for key in keys:
        if key not in result_order:
            result_order.append(key)
    hidden_set = {
        str(raw_key or "")
        for raw_key in (raw.get("hidden") or ())
        if str(raw_key or "") in known
    }
    return {
        "order": result_order,
        "hidden": [key for key in result_order if key in hidden_set],
    }


def _read_map(config) -> dict:
    """Раздел ui.columns из конфига или пустой словарь."""
    if config is None:
        return {}
    try:
        raw = config.value(SETTINGS_SECTION, SETTINGS_KEY, {})
    except Exception:  # noqa: BLE001 - настройка не должна ломать вкладку
        logger.warning("Не удалось прочитать настройки столбцов", exc_info=True)
        return {}
    return dict(raw) if isinstance(raw, dict) else {}


def load_column_settings(config, tab_key: str, columns) -> dict:
    """Загружает настройку вкладки; без записи — умолчание."""
    raw_map = _read_map(config)
    raw = raw_map.get(str(tab_key), {})
    return normalize_column_settings(columns, raw)


def save_column_settings(config, tab_key: str, columns, settings) -> dict:
    """Сохраняет настройку вкладки в профиль пользователя."""
    normalized = normalize_column_settings(columns, settings)
    if config is not None:
        raw_map = _read_map(config)
        raw_map[str(tab_key)] = {
            "order": list(normalized["order"]),
            "hidden": list(normalized["hidden"]),
        }
        config.set(SETTINGS_SECTION, SETTINGS_KEY, raw_map)
        config.save()
    return normalized


def reset_column_settings(config, tab_key: str, columns) -> dict:
    """Сбрасывает настройку вкладки к умолчанию и сохраняет профиль."""
    normalized = default_column_settings(columns)
    if config is not None:
        raw_map = _read_map(config)
        raw_map.pop(str(tab_key), None)
        config.set(SETTINGS_SECTION, SETTINGS_KEY, raw_map)
        config.save()
    return normalized


def apply_column_settings(view, columns, settings) -> dict:
    """Применяет скрытие и порядок столбцов к QTableView/QTableWidget."""
    defs = normalize_columns(columns)
    normalized = normalize_column_settings(defs, settings)
    if view is None:
        return normalized
    header = view.horizontalHeader()
    if header is None:
        return normalized
    key_to_index = {key: index for index, (key, _label) in enumerate(defs)}
    hidden = set(normalized["hidden"])
    count = int(header.count())
    for key, index in key_to_index.items():
        if index < count:
            view.setColumnHidden(index, key in hidden)
    header.blockSignals(True)
    try:
        for target, key in enumerate(normalized["order"]):
            logical = key_to_index.get(key)
            if logical is None or logical >= count:
                continue
            current = int(header.visualIndex(logical))
            if current >= 0 and current != target:
                header.moveSection(current, target)
    finally:
        header.blockSignals(False)
    return normalized


__all__ = [
    "SETTINGS_SECTION",
    "SETTINGS_KEY",
    "normalize_columns",
    "default_column_settings",
    "normalize_column_settings",
    "load_column_settings",
    "save_column_settings",
    "reset_column_settings",
    "apply_column_settings",
]
