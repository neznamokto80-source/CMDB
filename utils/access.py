"""
Роли пользователя и права на действия.

Роль хранится в config.json (раздел access). Смысл простой:
  * администратор — всё, включая настройки, справочники и инвентаризацию;
  * редактор — записи, связи, импорт, но не настройки и не справочники;
  * просмотр — только чтение и печать документов.

Серверной проверки нет: база общая, поэтому роль ограничивает интерфейс.
Автор каждой правки по-прежнему пишется в историю и журнал.
"""
from __future__ import annotations

ROLE_ADMIN = "admin"
ROLE_EDITOR = "editor"
ROLE_VIEWER = "viewer"

#: Пары (значение, подпись) для выпадающего списка.
ROLES: tuple[tuple[str, str], ...] = (
    (ROLE_ADMIN, "Администратор — все действия"),
    (ROLE_EDITOR, "Редактор — записи и связи"),
    (ROLE_VIEWER, "Просмотр — только чтение"),
)

ROLE_LABELS = dict(ROLES)


def normalize_role(value: str) -> str:
    """Роль из конфига; неизвестное значение считается просмотром."""
    text = str(value or "").strip().lower()
    return text if text in ROLE_LABELS else ROLE_VIEWER


def can_edit(role: str) -> bool:
    """Можно ли менять записи и связи."""
    return normalize_role(role) in (ROLE_ADMIN, ROLE_EDITOR)


def can_admin(role: str) -> bool:
    """Можно ли менять настройки и справочники."""
    return normalize_role(role) == ROLE_ADMIN


__all__ = [
    "ROLES",
    "ROLE_LABELS",
    "ROLE_ADMIN",
    "ROLE_EDITOR",
    "ROLE_VIEWER",
    "can_admin",
    "can_edit",
    "normalize_role",
]
