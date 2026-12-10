"""Модель истории версий записи (SCD Type 2)."""
from __future__ import annotations

from ui.models.base import Column, DictTableModel
from utils.fields import Field

# Тип поля формы → тип колонки таблицы (статус показываем подписью).
_KIND_MAP = {"combo": "status", "int": "int", "float": "float"}


class HistoryModel(DictTableModel):
    """Версии одной записи: поля сущности + интервал и автор.

    Колонки собираются из описания полей сущности, поэтому история выглядит
    так же, как форма ввода.
    """

    def __init__(self, fields: tuple[Field, ...], parent=None):
        super().__init__(parent)
        # Служебные колонки идут первыми: по ним читают интервалы.
        self.COLUMNS = (
            Column("valid_from", "Действует с", 150, "datetime"),
            Column("valid_to", "Действует по", 150, "datetime"),
            Column("created_by", "Автор", 120),
        ) + tuple(
            Column(field.name, field.label, 160, _KIND_MAP.get(field.kind, "text"))
            for field in fields
        )
