"""
Сеансы веб-версии: сервер помнит вход, а не только браузер.

Раньше логин и срок были подписаны ключом и лежали в cookie: выйти
«по бездействию» и отозвать сеанс было нельзя. Теперь строка сеанса лежит в
таблице `web_sessions`, а cookie содержит случайный номер и подпись.

Сроки:
  * бездействие — 20 минут, у роли «администратор» — 15 минут;
  * абсолютный срок — 8 часов, он не продлевается.
Сроки приходят из настроек, а не из кода.

Подпись не даёт подделать номер: подпись считается ключом сервера.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone

from db.connection import Database
from utils.timeutil import now_utc, parse_iso

logger = logging.getLogger(__name__)

#: Сроки по умолчанию, если настройки не заданы.
DEFAULT_IDLE_MINUTES = 20
DEFAULT_ADMIN_IDLE_MINUTES = 15
DEFAULT_ABSOLUTE_HOURS = 8


def _moment(text: str) -> datetime | None:
    try:
        return parse_iso(text)
    except (ValueError, TypeError):
        return None


class WebSessionService:
    """Сеансы веб-версии: создание, проверка, отзыв."""

    def __init__(self, database: Database, secret: str,
                 idle_minutes: int = DEFAULT_IDLE_MINUTES,
                 admin_idle_minutes: int = DEFAULT_ADMIN_IDLE_MINUTES,
                 absolute_hours: int = DEFAULT_ABSOLUTE_HOURS):
        self.db = database
        self.secret = str(secret or "")
        self.idle_minutes = max(1, int(idle_minutes or DEFAULT_IDLE_MINUTES))
        self.admin_idle_minutes = max(
            1, int(admin_idle_minutes or DEFAULT_ADMIN_IDLE_MINUTES)
        )
        self.absolute_hours = max(1, int(absolute_hours or DEFAULT_ABSOLUTE_HOURS))

    # ------------------------------------------------------------------ #
    #  Подпись и токен
    # ------------------------------------------------------------------ #
    def _sign(self, session_id: str) -> str:
        return hmac.new(
            self.secret.encode("utf-8"), session_id.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:32]

    def make_token(self, session_id: str) -> str:
        """Токен cookie: номер сеанса и подпись."""
        return f"{session_id}.{self._sign(session_id)}"

    def read_token(self, token: str | None) -> str | None:
        """Номер сеанса из токена. None — подпись неверна."""
        if not token:
            return None
        parts = str(token).split(".")
        if len(parts) != 2:
            return None
        session_id, signature = parts
        if not session_id or not signature:
            return None
        if not hmac.compare_digest(signature, self._sign(session_id)):
            return None
        return session_id

    # ------------------------------------------------------------------ #
    #  Создание и чтение
    # ------------------------------------------------------------------ #
    def create(self, login: str, address: str = "", user_agent: str = "",
               role: str = "viewer") -> tuple[str, dict]:
        """Открывает сеанс и возвращает (токен cookie, строка сеанса)."""
        session_id = secrets.token_urlsafe(32)
        moment = datetime.now(timezone.utc)
        expires = moment + timedelta(hours=self.absolute_hours)
        csrf = secrets.token_urlsafe(32)
        row = {
            "session_id": session_id,
            "login": str(login).strip().lower(),
            "created_at": moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "last_seen": moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "expires_at": expires.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "address": str(address or "")[:120] or None,
            "user_agent": str(user_agent or "")[:300] or None,
            "csrf_token": csrf,
            "revoked": 0,
        }
        self.db.execute(
            "INSERT INTO web_sessions(session_id, login, created_at, last_seen,"
            " expires_at, address, user_agent, csrf_token, revoked)"
            " VALUES (?,?,?,?,?,?,?,?,0)",
            (
                row["session_id"], row["login"], row["created_at"],
                row["last_seen"], row["expires_at"], row["address"],
                row["user_agent"], row["csrf_token"],
            ),
        )
        return self.make_token(session_id), row

    def get(self, token: str | None) -> dict | None:
        """Живой сеанс по токену: подпись, отзыв и абсолютный срок."""
        session_id = self.read_token(token)
        if session_id is None:
            return None
        row = self.db.query_one(
            "SELECT * FROM web_sessions WHERE session_id = ?", (session_id,)
        )
        if row is None:
            return None
        session = dict(row)
        if int(session.get("revoked") or 0):
            return None
        limit = _moment(str(session.get("expires_at") or ""))
        if limit is None or limit <= datetime.now(timezone.utc):
            return None
        return session

    def idle_limit(self, role: str) -> int:
        """Предел бездействия для роли, в секундах."""
        minutes = (self.admin_idle_minutes if str(role) == "admin"
                   else self.idle_minutes)
        return minutes * 60

    def is_idle(self, session: dict, role: str) -> bool:
        """Сеанс простоял без запросов дольше своего предела."""
        last = _moment(str(session.get("last_seen") or ""))
        if last is None:
            return True
        limit = self.idle_limit(role)
        return (datetime.now(timezone.utc) - last).total_seconds() > limit

    def touch(self, session_id: str) -> None:
        """Отмечает активность: бездействие отсчитывается заново."""
        self.db.execute(
            "UPDATE web_sessions SET last_seen = ? WHERE session_id = ?",
            (now_utc(), str(session_id)),
        )

    def revoke(self, session_id: str) -> None:
        """Отзывает один сеанс."""
        self.db.execute(
            "UPDATE web_sessions SET revoked = 1 WHERE session_id = ?",
            (str(session_id),),
        )

    def revoke_login(self, login: str, except_id: str = "") -> int:
        """Отзывает все сеансы учётной записи. Возвращает число отзывов."""
        text = str(login).strip().lower()
        if except_id:
            cursor = self.db.execute(
                "UPDATE web_sessions SET revoked = 1"
                " WHERE login = ? AND revoked = 0 AND session_id <> ?",
                (text, str(except_id)),
            )
        else:
            cursor = self.db.execute(
                "UPDATE web_sessions SET revoked = 1"
                " WHERE login = ? AND revoked = 0",
                (text,),
            )
        return int(cursor.rowcount or 0)

    def active(self, login: str = "") -> list[dict]:
        """Живые сеансы: для экрана учётных записей."""
        sql = ("SELECT session_id, login, created_at, last_seen, expires_at,"
               " address, user_agent FROM web_sessions WHERE revoked = 0")
        params: list = []
        if login:
            sql += " AND login = ?"
            params.append(str(login).strip().lower())
        sql += " ORDER BY last_seen DESC"
        result = []
        now = datetime.now(timezone.utc)
        for row in self.db.query(sql, tuple(params)):
            item = dict(row)
            limit = _moment(str(item.get("expires_at") or ""))
            if limit is None or limit <= now:
                continue
            result.append(item)
        return result

    def purge(self, days: int = 7) -> int:
        """Убирает старые строки сеансов, чтобы таблица не росла."""
        limit = datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))
        stamp = limit.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        cursor = self.db.execute(
            "DELETE FROM web_sessions WHERE expires_at < ?"
            " OR (revoked = 1 AND last_seen < ?)",
            (stamp, stamp),
        )
        return int(cursor.rowcount or 0)


__all__ = [
    "DEFAULT_ABSOLUTE_HOURS",
    "DEFAULT_ADMIN_IDLE_MINUTES",
    "DEFAULT_IDLE_MINUTES",
    "WebSessionService",
]
