"""Модель результатов сквозного поиска."""
from __future__ import annotations

from ui.models.base import Column, DictTableModel
from utils.fields import ENTITY_LABELS


class SearchModel(DictTableModel):
    """Плоский список найденных объектов."""

    COLUMNS = (
        Column("kind", "Тип", 130),
        Column("key", "Ключ", 150),
        Column("title", "Наименование", 300),
        Column("details", "Детали", 420),
    )

    def load_rows(self) -> list[dict]:
        """Поиск заполняет модель через set_rows, а не через БД."""
        return []

    def row_entity(self, row: int) -> tuple[str, str] | None:
        """(сущность, ключ) строки — для перехода к карточке."""
        data = self.row_dict(row)
        if not data:
            return None
        entity = str(data.get("entity", ""))
        key = str(data.get("key", ""))
        if not entity or not key:
            return None
        return entity, key

    def row_title(self, row: int) -> str:
        """Подпись для открытия карточки."""
        data = self.row_dict(row) or {}
        entity = ENTITY_LABELS.get(str(data.get("entity", "")), "Запись")
        return f"{entity} {data.get('key', '')}".strip()
