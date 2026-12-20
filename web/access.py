"""
Права доступа: одна точка проверки для всех страниц и POST.

Раньше каждая страница сама сравнивала роль. Так легко забыть проверку в
новом разделе, поэтому правила собраны в одном месте:

| Действие | admin | editor | viewer |
| --- | --- | --- | --- |
| `read` — смотреть списки, карточки, отчёты | да | да | да |
| `write` — создавать и править записи | да | да | нет |
| `admin` — учётные записи, настройки, журнал всех | да | нет | нет |

Матрица по объектам — в `docs/SECURITY.md`.

Область подразделения: чужая запись выглядит как отсутствующая (404), а не
как запрещённая (403): иначе по ответу видно, что запись существует.
"""
from __future__ import annotations

#: Какие роли что могут.
ALLOWED: dict[str, tuple[str, ...]] = {
    "read": ("admin", "editor", "viewer"),
    "write": ("admin", "editor"),
    "admin": ("admin",),
    "portal": ("requester", "admin", "editor"),
}

#: Действия, доступные роли «просмотр»: только просмотр и выход.
READ_ONLY_METHODS = ("GET", "HEAD", "OPTIONS")

#: Объекты и действие, нужное для правки.
ENTITY_ACTIONS: dict[str, str] = {
    "workplaces": "write",
    "users": "write",
    "computers": "write",
    "laptops": "write",
    "printers": "write",
    "monitors": "write",
    "phones": "write",
    "software": "write",
    "licenses": "write",
    "inventory": "write",
    "attachments": "write",
    "accounts": "admin",
    "server": "admin",
}


def role_of(account: dict | None) -> str:
    return str((account or {}).get("role") or "")


def allowed(account: dict | None, action: str) -> bool:
    """Можно ли учётной записи выполнить действие."""
    roles = ALLOWED.get(str(action), ())
    return role_of(account) in roles


def denied(account: dict | None, action: str) -> bool:
    """Обратная проверка: True — действие запрещено."""
    return not allowed(account, action)


def can_write(account: dict | None) -> bool:
    return allowed(account, "write")


def is_admin(account: dict | None) -> bool:
    return allowed(account, "admin")


def post_denied(account: dict | None, method: str) -> bool:
    """Роль «просмотр» не делает ни одного POST."""
    return str(method).upper() not in READ_ONLY_METHODS and denied(account, "write")


__all__ = [
    "ALLOWED",
    "ENTITY_ACTIONS",
    "READ_ONLY_METHODS",
    "allowed",
    "can_write",
    "denied",
    "is_admin",
    "post_denied",
    "role_of",
]
