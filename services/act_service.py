"""Акты приёма-передачи техники: уникальные номера и история.

Сервис работает только с базой данных и не зависит от интерфейса.
Номер акта генерируется в одной транзакции: счётчик года составления
увеличивается атомарно, поэтому два акта подряд не получат один номер.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime

from db.connection import Database
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

_ACT_TYPES = ("issue", "return")
_NO_RE = re.compile(r"^АКТ-\d{4}-\d{2,}$")


class ActService:
    """Создание и чтение актов приёма-передачи."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"

    # ------------------------------------------------------------------ #
    #  Вспомогательные
    # ------------------------------------------------------------------ #
    @staticmethod
    def _year_from_date(text: str) -> int:
        """Год составления акта из строки даты (ISO или ДД.ММ.ГГГГ)."""
        value = str(text or "").strip()
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(value, fmt).year
            except ValueError:
                continue
        if len(value) >= 4 and value[:4].isdigit():
            return int(value[:4])
        return datetime.now().year

    @staticmethod
    def _today() -> str:
        """Сегодняшняя дата в формате проекта ДД.ММ.ГГГГ."""
        return datetime.now().strftime("%d.%m.%Y")

    @staticmethod
    def _format_no(year: int, number: int) -> str:
        """Формат номера: АКТ-YYYY-NN (при >99 — три и более цифр)."""
        return f"АКТ-{year}-{number:02d}"

    # ------------------------------------------------------------------ #
    #  Генерация номера
    # ------------------------------------------------------------------ #
    def next_act_no(self, act_date: str | None = None) -> str:
        """Следующий уникальный номер акта за год даты составления."""
        date_text = act_date or self._today()
        year = self._year_from_date(date_text)
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT last_number FROM act_sequence WHERE year = ?",
                (year,),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO act_sequence(year, last_number) VALUES (?, 0)",
                    (year,),
                )
                last = 0
            else:
                last = int(row[0] or 0)
            new_number = last + 1
            conn.execute(
                "UPDATE act_sequence SET last_number = ? WHERE year = ?",
                (new_number, year),
            )
        return self._format_no(year, new_number)

    # ------------------------------------------------------------------ #
    #  Сохранение акта
    # ------------------------------------------------------------------ #
    def save_act(
        self,
        device_id: int,
        act_type: str,
        act_date: str | None = None,
        act_no: str | None = None,
    ) -> dict:
        """Создаёт запись акта с уникальным номером и возвращает её."""
        if act_type not in _ACT_TYPES:
            raise ValueError(f"Неизвестный тип акта: {act_type}")
        date_text = act_date or self._today()
        created_at = now_utc()
        if act_no is None:
            for _attempt in range(5):
                candidate = self.next_act_no(date_text)
                try:
                    with self.db.transaction() as conn:
                        cursor = conn.execute(
                            "INSERT INTO device_acts"
                            "(device_id, act_type, act_no, act_date, created_at, created_by)"
                            " VALUES (?, ?, ?, ?, ?, ?)",
                            (
                                int(device_id),
                                act_type,
                                candidate,
                                date_text,
                                created_at,
                                self.user,
                            ),
                        )
                        act_id = int(cursor.lastrowid)
                    return {
                        "act_id": act_id,
                        "device_id": int(device_id),
                        "act_type": act_type,
                        "act_no": candidate,
                        "act_date": date_text,
                        "created_at": created_at,
                        "created_by": self.user,
                    }
                except sqlite3.IntegrityError:
                    continue
            raise RuntimeError("Не удалось создать уникальный номер акта")
        # Номер передан извне (уже выдан next_act_no).
        try:
            with self.db.transaction() as conn:
                cursor = conn.execute(
                    "INSERT INTO device_acts"
                    "(device_id, act_type, act_no, act_date, created_at, created_by)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        int(device_id),
                        act_type,
                        act_no,
                        date_text,
                        created_at,
                        self.user,
                    ),
                )
                act_id = int(cursor.lastrowid)
        except sqlite3.IntegrityError as exc:
            raise RuntimeError("Номер акта уже использован") from exc
        return {
            "act_id": act_id,
            "device_id": int(device_id),
            "act_type": act_type,
            "act_no": act_no,
            "act_date": date_text,
            "created_at": created_at,
            "created_by": self.user,
        }

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def last_act(self, device_id: int, act_type: str) -> dict | None:
        """Последний акт указанного типа для устройства или None."""
        if act_type not in _ACT_TYPES:
            raise ValueError(f"Неизвестный тип акта: {act_type}")
        row = self.db.query_one(
            "SELECT act_id, device_id, act_type, act_no, act_date, "
            "created_at, created_by FROM device_acts "
            "WHERE device_id = ? AND act_type = ? "
            "ORDER BY created_at DESC, act_id DESC LIMIT 1",
            (int(device_id), act_type),
        )
        return dict(row) if row is not None else None

    @staticmethod
    def is_valid_no(value: str) -> bool:
        """Проверка формата номера акта."""
        return bool(_NO_RE.match(str(value or "")))


__all__ = ["ActService"]
