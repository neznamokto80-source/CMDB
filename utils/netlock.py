"""
Блокировка записи в базу для сетевого режима.

SQLite на сетевом ресурсе теряет надёжность, когда несколько людей пишут
одновременно: блокировки SMB ведут себя иначе, чем локальный файл. Режим
«одна запись за раз» ставит рядом с БД файл-замок: пока один пользователь
сохраняет, остальные ждут своей очереди, а не получают ошибку.

Замок снимается сам, если державший его процесс упал: файл старше
`stale_seconds` считается брошенным.
"""
from __future__ import annotations

import logging
import os
import socket
import time
from pathlib import Path

logger = logging.getLogger(__name__)

LOCK_NAME = "cmdb.write.lock"


class WriteLockTimeout(RuntimeError):
    """Замок не удалось получить за отведённое время."""


class WriteLock:
    """Межпроцессный замок записи: файл рядом с базой данных."""

    def __init__(self, path: Path | str, timeout: float = 30.0,
                 stale_seconds: float = 120.0):
        self.path = Path(path)
        self.timeout = float(timeout)
        self.stale_seconds = float(stale_seconds)
        self._held = False

    def acquire(self) -> None:
        """Ждёт замок и берёт его; по таймауту — WriteLockTimeout."""
        deadline = time.monotonic() + self.timeout
        delay = 0.05
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                handle = os.open(
                    str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY
                )
            except FileExistsError:
                if self._drop_stale():
                    continue
                if time.monotonic() >= deadline:
                    raise WriteLockTimeout(
                        "База данных занята другим пользователем. "
                        "Повторите сохранение через минуту."
                    )
                time.sleep(delay)
                delay = min(delay * 1.5, 0.5)
                continue
            try:
                text = f"{os.getpid()}|{socket.gethostname()}|{time.time():.0f}"
                os.write(handle, text.encode("ascii", "replace"))
            finally:
                os.close(handle)
            self._held = True
            return

    def release(self) -> None:
        """Снимает замок, если он наш."""
        if not self._held:
            return
        try:
            self.path.unlink()
        except OSError:  # pragma: no cover - файл уже удалён
            logger.debug("Замок уже снят: %s", self.path)
        self._held = False

    def _drop_stale(self) -> bool:
        """Удаляет брошенный замок. True — можно пробовать снова."""
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:
            return True  # файла уже нет
        if age < self.stale_seconds:
            return False
        logger.warning("Снимаю брошенный замок записи (возраст %.0f с)", age)
        try:
            self.path.unlink()
        except OSError:  # pragma: no cover - гонка двух процессов
            return False
        return True

    def __enter__(self) -> "WriteLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


__all__ = ["LOCK_NAME", "WriteLock", "WriteLockTimeout"]
