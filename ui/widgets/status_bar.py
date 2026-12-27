"""Статус-бар приложения: путь к БД, счётчики, пользователь."""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QLabel, QSizePolicy, QStatusBar


class AppStatusBar(QStatusBar):
    """Строка состояния в стиле BO_API: слева БД, справа счётчики и автор."""

    def __init__(self, parent=None, services=None):
        super().__init__(parent)
        self._services = services
        if services is None and parent is not None and hasattr(parent, "services"):
            services = parent.services
            self._services = services
        self._admin = True
        if services is not None:
            self._admin = bool(getattr(services, "can_admin", True))
        self._last_path = None
        self._last_version = None
        self.setObjectName("app_status")
        self.setSizeGripEnabled(False)
        self.setFixedHeight(26)

        self.db_label = QLabel("БД: —")
        self.db_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.stats_label = QLabel("")
        self.stats_label.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        self.user_label = QLabel("")
        self.user_label.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        # Отступ справа: текст не упирается в край окна.
        self.user_label.setContentsMargins(0, 0, 10, 0)
        self._db_text = "БД: —"
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._restore_database)

        self.addWidget(self.db_label, 1)
        self.addPermanentWidget(self.stats_label)
        self.addPermanentWidget(self.user_label)

    def set_admin(self, admin: bool) -> None:
        """Обновляет признак администратора и перерисовывает строку."""
        self._admin = bool(admin)
        if self._last_path is not None:
            self.set_database(self._last_path, self._last_version)

    def set_database(self, path: Path | str, version: int,
                     admin: bool | None = None) -> None:
        """Показывает путь к БД и версию схемы (путь — только админу)."""
        if admin is not None:
            self._admin = bool(admin)
        self._last_path = path
        self._last_version = version
        if self._admin:
            self._db_text = f"БД: {path}  ·  схема v{version}"
            self.db_label.setToolTip(str(path))
        else:
            self._db_text = f"схема v{version}"
            self.db_label.setToolTip("")
        if not self._flash_timer.isActive():
            self.db_label.setText(self._db_text)

    def _restore_database(self) -> None:
        """Возвращает в строку состояния путь к базе."""
        self.db_label.setText(self._db_text)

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
        """Временное сообщение в статус-баре вместо пути к базе."""
        self.db_label.setText(text)
        self._flash_timer.start(max(100, int(msec)))
