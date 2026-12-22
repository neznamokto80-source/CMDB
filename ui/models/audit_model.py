"""Модель журнала действий (audit_log)."""
from __future__ import annotations

from repositories.audit import AuditRepository
from ui.models.base import Column, DictTableModel
from utils.diff import describe_action


class AuditModel(DictTableModel):
    """Действия пользователей: создание, правки, привязки, удаления."""

    COLUMNS = (
        Column("changed_at", "Когда", 150, "datetime"),
        Column("table_name", "Объект", 140),
        Column("business_key", "Ключ", 160),
        Column("action", "Действие", 110),
        Column("changed_by", "Кто", 120),
        Column("summary", "Что изменилось", 320),
    )

    def __init__(self, repository: AuditRepository, limit: int = 500, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.limit = int(limit)

    def load_rows(
        self,
        table_name: str = "",
        business_key: str = "",
        device_id: int | None = None,
    ) -> list[dict]:
        """Читает журнал, добавляя читаемое описание изменения."""
        rows = self.repository.list_recent(
            self.limit, table_name, business_key, device_id
        )
        for row in rows:
            row["action"] = describe_action(str(row.get("action", "")))
            diff = row.get("diff") or {}
            if diff:
                parts = []
                for name, value in diff.items():
                    if isinstance(value, (list, tuple)) and len(value) >= 2:
                        old_value, new_value = value[0], value[1]
                    else:
                        old_value, new_value = "", value
                    old_text = "—" if old_value in (None, "") else str(old_value)
                    new_text = "—" if new_value in (None, "") else str(new_value)
                    parts.append(f"{name}: {old_text} → {new_text}")
                row["summary"] = chr(10).join(parts)
            else:
                row["summary"] = ""
        return rows
