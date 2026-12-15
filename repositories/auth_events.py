"""
Журнал безопасности: попытки входа, события учётных записей и история паролей.

Три таблицы, три простых репозитория. Записи только добавляются: правка и
удаление журнала не предусмотрены — иначе журнал ничего не доказывает.

  * `login_attempts` — каждая попытка входа: удачная или нет, откуда;
  * `auth_events` — что случилось с учётной записью: вход, выход, неудача,
    блокировка, сброс пароля, смена роли, удаление;
  * `password_history` — прежние хеши: пароль нельзя повторить.
"""
from __future__ import annotations

from db.connection import Database
from utils.timeutil import now_utc

#: Виды событий учётных записей.
EVENT_LOGIN = "login"
EVENT_LOGOUT = "logout"
EVENT_LOGIN_FAILED = "login_failed"
EVENT_LOCKED = "locked"
EVENT_UNLOCKED = "unlocked"
EVENT_PASSWORD_CHANGED = "password_changed"
EVENT_PASSWORD_RESET = "password_reset"
EVENT_KEYWORD_CHANGED = "reset_keyword_changed"
EVENT_ACCOUNT_CREATED = "account_created"
EVENT_ACCOUNT_DELETED = "account_deleted"
EVENT_ROLE_CHANGED = "role_changed"
EVENT_SESSION_REVOKED = "session_revoked"
EVENT_REQUEST_BLOCKED = "request_blocked"

#: Подписи событий для экрана журнала.
EVENT_LABELS = {
    EVENT_LOGIN: "Вход",
    EVENT_LOGOUT: "Выход",
    EVENT_LOGIN_FAILED: "Неудачный вход",
    EVENT_LOCKED: "Блокировка",
    EVENT_UNLOCKED: "Разблокировка",
    EVENT_PASSWORD_CHANGED: "Смена пароля",
    EVENT_PASSWORD_RESET: "Сброс пароля",
    EVENT_KEYWORD_CHANGED: "Ключевое слово сброса",
    EVENT_ACCOUNT_CREATED: "Создание учётной записи",
    EVENT_ACCOUNT_DELETED: "Удаление учётной записи",
    EVENT_ROLE_CHANGED: "Смена роли",
    EVENT_SESSION_REVOKED: "Отзыв сеанса",
    EVENT_REQUEST_BLOCKED: "Запрос отклонён",
}


class AuthEventRepository:
    """События учётных записей: только добавление и чтение."""

    def __init__(self, database: Database):
        self.db = database

    def add(self, event_type: str, actor: str = "", target: str = "",
            address: str = "", details: str = "") -> int:
        """Пишет событие. Ошибка записи не должна ломать вход."""
        cursor = self.db.execute(
            "INSERT INTO auth_events(occurred_at, event_type, actor, target,"
            " address, details) VALUES (?,?,?,?,?,?)",
            (
                now_utc(),
                str(event_type),
                str(actor or "")[:120] or None,
                str(target or "")[:120] or None,
                str(address or "")[:120] or None,
                str(details or "")[:1000] or None,
            ),
        )
        return int(cursor.lastrowid or 0)

    def list(self, limit: int = 500, target: str = "") -> list[dict]:
        """Последние события: свежие сверху."""
        sql = "SELECT event_id, occurred_at, event_type, actor, target,"\
              " address, details FROM auth_events"
        params: list = []
        if target:
            sql += " WHERE target = ?"
            params.append(str(target))
        sql += " ORDER BY event_id DESC LIMIT ?"
        params.append(max(1, int(limit)))
        return [dict(row) for row in self.db.query(sql, tuple(params))]


class LoginAttemptRepository:
    """Попытки входа: по ним считается перебор."""

    def __init__(self, database: Database):
        self.db = database

    def add(self, login: str, address: str = "", result: str = "fail",
            reason: str = "") -> int:
        cursor = self.db.execute(
            "INSERT INTO login_attempts(login, attempted_at, address, result,"
            " reason) VALUES (?,?,?,?,?)",
            (
                str(login or "")[:120],
                now_utc(),
                str(address or "")[:120] or None,
                str(result or "fail")[:20],
                str(reason or "")[:300] or None,
            ),
        )
        return int(cursor.lastrowid or 0)

    def recent(self, limit: int = 100) -> list[dict]:
        rows = self.db.query(
            "SELECT attempt_id, login, attempted_at, address, result, reason"
            " FROM login_attempts ORDER BY attempt_id DESC LIMIT ?",
            (max(1, int(limit)),),
        )
        return [dict(row) for row in rows]


class PasswordHistoryRepository:
    """Прежние хеши паролей учётной записи."""

    def __init__(self, database: Database):
        self.db = database

    def add(self, login: str, password_hash: str, password_salt: str,
            algorithm: str = "pbkdf2_sha256", iterations: int = 0) -> None:
        self.db.execute(
            "INSERT INTO password_history(login, password_hash, password_salt,"
            " algorithm, iterations, created_at) VALUES (?,?,?,?,?,?)",
            (
                str(login).strip().lower(),
                str(password_hash),
                str(password_salt),
                str(algorithm),
                int(iterations),
                now_utc(),
            ),
        )

    def recent(self, login: str, limit: int = 3) -> list[dict]:
        rows = self.db.query(
            "SELECT password_hash, password_salt, algorithm, iterations,"
            " created_at FROM password_history WHERE login = ?"
            " ORDER BY history_id DESC LIMIT ?",
            (str(login).strip().lower(), max(1, int(limit))),
        )
        return [dict(row) for row in rows]

    def count(self, login: str) -> int:
        return int(self.db.scalar(
            "SELECT COUNT(*) FROM password_history WHERE login = ?",
            (str(login).strip().lower(),),
            default=0,
        ))


__all__ = [
    "AuthEventRepository",
    "LoginAttemptRepository",
    "PasswordHistoryRepository",
    "EVENT_ACCOUNT_CREATED",
    "EVENT_ACCOUNT_DELETED",
    "EVENT_LABELS",
    "EVENT_LOCKED",
    "EVENT_LOGIN",
    "EVENT_LOGIN_FAILED",
    "EVENT_LOGOUT",
    "EVENT_PASSWORD_CHANGED",
    "EVENT_PASSWORD_RESET",
    "EVENT_REQUEST_BLOCKED",
    "EVENT_ROLE_CHANGED",
    "EVENT_SESSION_REVOKED",
    "EVENT_UNLOCKED",
]
