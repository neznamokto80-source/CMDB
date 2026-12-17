"""
Черновики: отдельный список неполных записей.

Черновик — актуальная версия записи с признаком is_draft = 1. В обычных
разделах такие записи не показываются: они ждут заполнения в разделе
«Черновики». Когда черновик заполнен и сохранён обычной кнопкой
«Сохранить», признак снимается, и запись уходит в свой раздел.
"""
from __future__ import annotations

from db.connection import Database

#: Вид техники → (сущность, подпись раздела).
DEVICE_DRAFTS = {
    "pc": ("computers", "Компьютеры"),
    "laptop": ("laptops", "Ноутбуки"),
    "printer": ("printers", "Принтеры"),
    "monitor": ("monitors", "Мониторы"),
    "phone": ("phones", "Телефоны"),
}


class DraftService:
    """Список черновиков техники, пользователей и рабочих мест."""

    def __init__(self, database: Database):
        self.db = database

    def list_drafts(self) -> list[dict]:
        """Все черновики: раздел, номер, название, статус и дата версии."""
        items: list[dict] = []
        rows = self.db.query(
            "SELECT device_type, inventory_no,"
            " COALESCE(NULLIF(TRIM(model), ''), NULLIF(TRIM(name), ''), '')"
            "   AS title,"
            " status, valid_from AS changed_at"
            " FROM devices WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 1"
        )
        for row in rows:
            entity, section = DEVICE_DRAFTS.get(
                str(row["device_type"] or ""), ("computers", "Компьютеры")
            )
            items.append({
                "entity": entity,
                "section": section,
                "key": str(row["inventory_no"] or ""),
                "title": str(row["title"] or "—"),
                "status": str(row["status"] or ""),
                "changed_at": str(row["changed_at"] or ""),
            })
        for row in self.db.query(
            "SELECT code, location, status, valid_from AS changed_at"
            " FROM workplaces WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 1"
        ):
            items.append({
                "entity": "workplaces",
                "section": "Рабочие места",
                "key": str(row["code"] or ""),
                "title": str(row["location"] or "—"),
                "status": str(row["status"] or ""),
                "changed_at": str(row["changed_at"] or ""),
            })
        for row in self.db.query(
            "SELECT login, fio, status, valid_from AS changed_at"
            " FROM users WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 1"
        ):
            items.append({
                "entity": "users",
                "section": "Пользователи",
                "key": str(row["login"] or ""),
                "title": str(row["fio"] or "—"),
                "status": str(row["status"] or ""),
                "changed_at": str(row["changed_at"] or ""),
            })
        items.sort(key=lambda item: item["changed_at"], reverse=True)
        return items

    def count(self) -> int:
        """Число черновиков."""
        return len(self.list_drafts())


__all__ = ["DraftService"]
