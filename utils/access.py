"""
Роли пользователя и права на действия.

Роль хранится в таблице `app_users` и выдаётся при входе. Смысл простой:
  * администратор — всё, включая настройки, справочники и инвентаризацию;
  * редактор — записи, связи, импорт, но не настройки и не справочники;
  * просмотр — только чтение и печать документов.

Раздел `access` в config.json остался только запасным вариантом: при входе
через приложение роль берётся из базы, и правка config.json прав не даёт.
Автор каждой правки — логин из базы; он пишется в историю и журнал.
Дополнительное ограничение — права по подразделениям в веб-версии
(`web/main.py`).
"""
from __future__ import annotations

ROLE_ADMIN = "admin"
ROLE_EDITOR = "editor"
ROLE_VIEWER = "viewer"
ROLE_REQUESTER = "requester"

#: Пары (значение, подпись) для выпадающего списка.
ROLES: tuple[tuple[str, str], ...] = (
    (ROLE_ADMIN, "Администратор — все действия"),
    (ROLE_EDITOR, "Редактор — записи и связи"),
    (ROLE_VIEWER, "Просмотр — только чтение"),
    (ROLE_REQUESTER, "Заявитель — портал самообслуживания"),
)

ROLE_LABELS = dict(ROLES)


def normalize_role(value: str) -> str:
    """Роль из конфига; неизвестное значение считается просмотром."""
    text = str(value or "").strip().lower()
    return text if text in ROLE_LABELS else ROLE_VIEWER


def can_edit(role: str) -> bool:
    """Можно ли менять записи и связи."""
    return normalize_role(role) in (ROLE_ADMIN, ROLE_EDITOR)


def is_requester(role: str) -> bool:
    """Роль заявителя: доступ только к порталу самообслуживания."""
    return normalize_role(role) == ROLE_REQUESTER


def can_admin(role: str) -> bool:
    """Можно ли менять настройки и справочники."""
    return normalize_role(role) == ROLE_ADMIN


__all__ = [
    "ROLES",
    "ROLE_LABELS",
    "ROLE_ADMIN",
    "ROLE_EDITOR",
    "ROLE_VIEWER",
    "ROLE_REQUESTER",
    "can_admin",
    "can_edit",
    "is_requester",
    "normalize_role",
]
