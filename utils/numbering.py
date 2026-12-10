"""
Префиксы номеров записей из настроек приложения.

Номер новой записи состоит из префикса и номера: префикс подставляет форма,
номер вводит пользователь. Префикс настраивается в меню «Файл → Настройки…»
и хранится в config.json в секции numbering. Если настройки нет, берётся
значение по умолчанию — оно совпадает с key_prefix репозиториев.
"""
from __future__ import annotations

import re

#: Префиксы по умолчанию: как у репозиториев.
DEFAULT_PREFIXES: dict[str, str] = {
    "workplaces": "РМ-",
    "users": "user-",
    "computers": "PC-",
    "laptops": "LT-",
    "printers": "PRN-",
    "monitors": "MON-",
    "phones": "PH-",
}

#: Разделы, у которых номер настраивается, в порядке диалога настроек.
NUMBERING_ENTITIES: tuple[str, ...] = (
    "workplaces",
    "users",
    "computers",
    "laptops",
    "printers",
    "monitors",
    "phones",
)

# Префикс: латинские буквы, цифры, точка, косая черта, дефис; до 16 символов.
_PREFIX_RE = re.compile(r"^[A-Za-zА-ЯЁа-яё0-9._/\-]{0,16}$")


def normalize_prefix(text: str) -> str:
    """Префикс без пробелов по краям."""
    return str(text or "").strip()


def prefix_is_valid(text: str) -> bool:
    """Годится ли префикс для номера записи."""
    return bool(_PREFIX_RE.match(normalize_prefix(text)))


def number_prefix(config, entity: str) -> str:
    """Префикс номера раздела: из настроек, иначе по умолчанию."""
    default = DEFAULT_PREFIXES.get(entity, "")
    if config is None:
        return default
    try:
        value = config.value("numbering", entity, default)
    except Exception:  # noqa: BLE001 - настройка не должна ломать форму
        return default
    text = normalize_prefix(value)
    return text if text else default


__all__ = [
    "DEFAULT_PREFIXES",
    "NUMBERING_ENTITIES",
    "normalize_prefix",
    "number_prefix",
    "prefix_is_valid",
]
