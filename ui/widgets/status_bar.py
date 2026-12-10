"""Статус-бар приложения: путь к БД, счётчики, пользователь."""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtWidgets import QLabel, QStatusBar


class AppStatusBar(QStatusBar):
    """Строка состояния в стиле BO_API: слева БД, справа счётчики и автор."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("app_status")
        self.setSizeGripEnabled(False)
        self.setFixedHeight(26)

        self.db_label = QLabel("БД: —")
        self.stats_label = QLabel("")
        self.user_label = QLabel("")

        self.addWidget(self.db_label, 1)
        self.addPermanentWidget(self.stats_label)
        self.addPermanentWidget(self.user_label)

    def set_database(self, path: Path | str, version: int) -> None:
        """Показывает путь к БД и версию схемы."""
        self.db_label.setText(f"БД: {path}  ·  схема v{version}")
        self.db_label.setToolTip(str(path))

    def set_counts(self, stats: dict) -> None:
        """Счётчики актуальных записей (компактно, чтобы влезали в строку)."""
        self.stats_label.setText(
            "РМ {workplaces} · польз. {users} · ПК {computers} · ноут. {laptops} · "
            "принт. {printers} · мон. {monitors} · тел. {phones} · "
            "связи {placement}/{assignment}".format(
                workplaces=stats.get("workplaces", 0),
                users=stats.get("users", 0),
                computers=stats.get("computers", 0),
                laptops=stats.get("laptops", 0),
                printers=stats.get("printers", 0),
                monitors=stats.get("monitors", 0),
                phones=stats.get("phones", 0),
                placement=stats.get("placement", 0),
                assignment=stats.get("assignment", 0),
            )
        )

    def set_user(self, user: str) -> None:
        """Текущий пользователь (пишется в created_by)."""
        self.user_label.setText(f"Пользователь: {user}")

    def flash(self, text: str, msec: int = 5000) -> None:
        """Временное сообщение в статус-баре."""
        self.showMessage(text, msec)
