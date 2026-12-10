"""Строка поиска с задержкой ввода."""
from __future__ import annotations

from PyQt5.QtCore import QTimer, pyqtSignal
from PyQt5.QtWidgets import QLineEdit


class SearchLineEdit(QLineEdit):
    """QLineEdit, который сообщает о вводе после паузы.

    Без задержки каждый символ запускал бы запрос к БД: на 500 РМ это
    заметно. 300 мс — комфортный компромисс.
    """

    searchTriggered = pyqtSignal(str)

    def __init__(self, placeholder: str = "Поиск…", delay: int = 300, parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(int(delay))
        self._timer.timeout.connect(self._emit)
        self.textChanged.connect(self._restart)

    def _restart(self, _text: str) -> None:
        self._timer.start()

    def _emit(self) -> None:
        self.searchTriggered.emit(self.text())

    def trigger_now(self) -> None:
        """Немедленный поиск (кнопка «Найти», Enter)."""
        self._timer.stop()
        self._emit()
