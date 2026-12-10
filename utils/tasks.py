"""
Фоновые задачи для PyQt5.

Долгие операции (поиск по 500+ записей, экспорт) выполняются в QThreadPool,
чтобы окно не «замирало». QRunnable не умеет испускать сигналы, поэтому
рядом живёт маленький QObject-holder с сигналами finished/failed.
"""
from __future__ import annotations

import logging

from PyQt5.QtCore import QObject, QRunnable, pyqtSignal

logger = logging.getLogger(__name__)


class TaskSignals(QObject):
    """Сигналы фоновой задачи."""

    finished = pyqtSignal(object)
    failed = pyqtSignal(str)


class FunctionTask(QRunnable):
    """Вызывает функцию в пуле потоков и сообщает результат сигналом."""

    def __init__(self, func, *args, **kwargs):
        super().__init__()
        self._func = func
        self._args = args
        self._kwargs = kwargs
        self.signals = TaskSignals()
        self.setAutoDelete(True)

    def run(self) -> None:  # pragma: no cover - выполняется в отдельном потоке
        try:
            result = self._func(*self._args, **self._kwargs)
        except Exception as exc:  # noqa: BLE001 - сообщаем текст в UI
            logger.exception("Ошибка фоновой задачи")
            self.signals.failed.emit(str(exc))
        else:
            self.signals.finished.emit(result)
