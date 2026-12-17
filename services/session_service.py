"""
Активные пользователи базы.

В сетевом режиме важно видеть, кто ещё работает: тогда понятно, чьи правки
ждут своей очереди и кого стоит предупредить перед восстановлением из копии.
Каждый запущенный экземпляр пишет строку в app_sessions и обновляет её
раз в минуту; строки без обновления больше пяти минут считаются старыми.
"""
from __future__ import annotations

import logging
import socket
import uuid

from db.connection import Database
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

#: Через сколько минут отметка считается устаревшей.
STALE_MINUTES = 5


class SessionService:
    """Отметки работы пользователей с общей базой."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"
        self.session_id = uuid.uuid4().hex
        try:
            self.host = socket.gethostname()
        except Exception:  # pragma: no cover - экзотика
            self.host = ""
        self._started = False

    def start(self) -> None:
        """Пишет первую отметку о запуске."""
        try:
            moment = now_utc()
            with self.db.transaction() as conn:
                conn.execute(
                    "DELETE FROM app_sessions WHERE session_id = ?",
                    (self.session_id,),
                )
                conn.execute(
                    "INSERT INTO app_sessions"
                    "(session_id, user_login, host_name, started_at, heartbeat)"
                    " VALUES (?,?,?,?,?)",
                    (self.session_id, self.user, self.host, moment, moment),
                )
            self._started = True
        except Exception as exc:  # noqa: BLE001 - отметка не должна мешать работе
            logger.warning("Не удалось отметить начало работы: %s", exc)

    def heartbeat(self) -> None:
        """Обновляет отметку текущей сессии."""
        if not self._started:
            self.start()
            return
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    "UPDATE app_sessions SET heartbeat = ? WHERE session_id = ?",
                    (now_utc(), self.session_id),
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось обновить отметку работы: %s", exc)

    def stop(self) -> None:
        """Убирает отметку при закрытии приложения."""
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    "DELETE FROM app_sessions WHERE session_id = ?",
                    (self.session_id,),
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось снять отметку работы: %s", exc)
        self._started = False

    def active(self) -> list[dict]:
        """Кто работает сейчас: логин, компьютер и время начала."""
        try:
            rows = self.db.query(
                "SELECT session_id, user_login, host_name, started_at, heartbeat"
                " FROM app_sessions ORDER BY started_at"
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Список активных пользователей не прочитан: %s", exc)
            return []
        return [dict(row) for row in rows]

    def others(self) -> list[dict]:
        """Только другие сессии, без текущей."""
        return [
            item for item in self.active() if item["session_id"] != self.session_id
        ]


__all__ = ["SessionService", "STALE_MINUTES"]
