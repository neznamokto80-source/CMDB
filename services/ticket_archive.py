"""Счётчики заявок пользователей из архивных ITSM-таблиц базы CMDB.

После выноса ITSM таблицы tickets_data остаются в базе CMDB как архив.
Сервис только читает их и не падает, если таблиц нет (новая база).
"""
from __future__ import annotations


class TicketArchiveService:
    """Счётчики активных и прошлых заявок по пользователям (только чтение)."""

    PAST_STATUSES = ("closed", "cancelled")

    def __init__(self, database):
        self.db = database

    def available(self) -> bool:
        """Есть ли в базе архивная таблица заявок."""
        try:
            from db.introspect import table_exists

            return bool(table_exists(self.db.connection(), "tickets_data"))
        except Exception:  # noqa: BLE001 - архив не должен ломать работу
            return False

    def user_stats_list(self, department: str = "") -> list[dict]:
        """Счётчики по пользователям: всего, активные, прошлые, последняя."""
        if not self.available():
            return []
        try:
            rows = self.db.query(
                "SELECT requester_user_id, ticket_number, status, valid_from"
                " FROM tickets_data"
                " WHERE valid_to IS NULL AND requester_user_id IS NOT NULL"
                " ORDER BY valid_from DESC"
            )
        except Exception:  # noqa: BLE001 - другая структура архива
            return []
        stats: dict[int, dict] = {}
        for row in rows:
            uid = int(row["requester_user_id"])
            status = str(row["status"] or "")
            item = stats.get(uid)
            if item is None:
                item = {
                    "user_id": uid,
                    "total_tickets": 0,
                    "active_tickets": 0,
                    "past_tickets": 0,
                    "last_ticket_number": None,
                    "last_ticket_at": None,
                }
                stats[uid] = item
            item["total_tickets"] += 1
            if status in self.PAST_STATUSES:
                item["past_tickets"] += 1
            else:
                item["active_tickets"] += 1
            if item["last_ticket_number"] is None:
                item["last_ticket_number"] = str(row["ticket_number"] or "")
                item["last_ticket_at"] = row["valid_from"]
        return list(stats.values())

    def user_stats_detail(self, user_id: int) -> dict:
        """Счётчики и последние заявки одного пользователя."""
        empty = {
            "user_id": int(user_id), "total_tickets": 0,
            "active_tickets": 0, "past_tickets": 0,
            "last_ticket_number": None, "last_ticket_at": None,
            "tickets": [],
        }
        if not self.available():
            return empty
        stats = next(
            (item for item in self.user_stats_list()
             if int(item["user_id"]) == int(user_id)),
            None,
        )
        result = dict(stats) if stats is not None else dict(empty)
        try:
            tickets = self.db.query(
                "SELECT ticket_number, ticket_type, title, status, valid_from"
                " FROM tickets_data"
                " WHERE valid_to IS NULL AND requester_user_id = ?"
                " ORDER BY valid_from DESC LIMIT 5",
                (int(user_id),),
            )
            result["tickets"] = [dict(item) for item in tickets]
        except Exception:  # noqa: BLE001
            result["tickets"] = []
        return result
