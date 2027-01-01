"""Счётчики заявок по пользователям из архивной таблицы tickets_data.

После выноса ITSM таблица остаётся в базе CMDB как архив. Сервис читает её
только на чтение и не падает, если таблицы нет (новая база).
"""
from __future__ import annotations

from services.ticket_archive import TicketArchiveService


def _add_archive(database) -> int:
    """Создаёт архивную tickets_data и возвращает user_id пользователя."""
    database.execute(
        "CREATE TABLE IF NOT EXISTS tickets_data ("
        " row_id INTEGER PRIMARY KEY, ticket_id INTEGER, ticket_number TEXT,"
        " ticket_type TEXT, title TEXT, status TEXT, requester_user_id INTEGER,"
        " valid_from TEXT, valid_to TEXT)"
    )
    uid = int(database.scalar(
        "SELECT user_id FROM users WHERE login = 'ivanov' AND valid_to IS NULL"
    ))
    rows = [
        (1, 1, "HD-00001", "interaction", "Сброс пароля", "closed", uid,
         "2026-12-01T10:00:00Z", None),
        (2, 2, "INC-00001", "incident", "Нет сети", "in_progress", uid,
         "2026-12-02T11:00:00Z", None),
        (3, 3, "INC-00002", "incident", "Не печатает", "resolved", uid,
         "2026-12-03T12:00:00Z", None),
        (4, 4, "CHG-00001", "change", "Плановое ТО", "cancelled", uid,
         "2026-12-04T13:00:00Z", None),
        # Старая версия заявки (valid_to заполнен) не считается.
        (5, 5, "HD-00002", "interaction", "Старая версия", "closed", uid,
         "2026-11-01T10:00:00Z", "2026-12-01T10:00:00Z"),
        # Заявка без заявителя и заявка другого пользователя не считаются.
        (6, 6, "CHG-00002", "change", "Без заявителя", "closed", None,
         "2026-12-05T10:00:00Z", None),
        (7, 7, "INC-00003", "incident", "Чужая заявка", "new", 999999,
         "2026-12-06T10:00:00Z", None),
    ]
    for row in rows:
        database.execute(
            "INSERT INTO tickets_data(row_id, ticket_id, ticket_number,"
            " ticket_type, title, status, requester_user_id, valid_from,"
            " valid_to) VALUES (?,?,?,?,?,?,?,?,?)",
            row,
        )
    return uid


def test_new_database_has_no_ticket_counters(services):
    """Новая база: таблицы нет — счётчики недоступны и пустые."""
    archive = TicketArchiveService(services.database)
    assert archive.available() is False
    assert archive.user_stats_list() == []
    detail = archive.user_stats_detail(1)
    assert detail["total_tickets"] == 0
    assert detail["active_tickets"] == 0
    assert detail["past_tickets"] == 0
    assert detail["tickets"] == []


def test_archive_counts_active_and_past_tickets(services):
    """Архив: активные и прошлые заявки считаются по пользователю."""
    services.users.create({"login": "ivanov", "fio": "Иванов Иван",
                           "status": "active"})
    uid = _add_archive(services.database)
    archive = TicketArchiveService(services.database)
    assert archive.available() is True

    stats = archive.user_stats_list()
    by_user = {int(item["user_id"]): item for item in stats}
    assert uid in by_user
    item = by_user[uid]
    # Закрытая и отменённая — прошлые, в работе и решённая — активные.
    assert item["total_tickets"] == 4
    assert item["active_tickets"] == 2
    assert item["past_tickets"] == 2
    assert item["last_ticket_number"] == "CHG-00001"
    assert item["last_ticket_at"] == "2026-12-04T13:00:00Z"
    # Заявки без заявителя не превращаются в «пользователя 0».
    assert 0 not in by_user

    detail = archive.user_stats_detail(uid)
    assert detail["total_tickets"] == 4
    assert len(detail["tickets"]) == 4
    assert detail["tickets"][0]["ticket_number"] == "CHG-00001"


def test_users_model_shows_ticket_counters_only_with_archive(services, qapp):
    """Таблица пользователей: колонка заявок видна только при архиве."""
    from ui.models.users_model import UsersModel

    services.users.create({"login": "ivanov", "fio": "Иванов Иван",
                           "status": "active"})
    _add_archive(services.database)
    archive = TicketArchiveService(services.database)

    hidden = UsersModel(services.users, limit=50)
    assert not any(col.attr == "tickets" for col in hidden.COLUMNS)
    rows = hidden.load_rows()
    assert rows and "tickets" not in rows[0]

    shown = UsersModel(services.users, limit=50, show_tickets=True,
                       archive_service=archive)
    assert any(col.attr == "tickets" for col in shown.COLUMNS)
    rows = shown.load_rows()
    ivanov = next(row for row in rows if row["login"] == "ivanov")
    assert ivanov["tickets"] == "2/4"
