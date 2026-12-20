"""Окно запуска приложения: строка состояния и полоса заполнения.

Показывается вместо мелькающих окон при старте. Главное окно открывается
только после того, как полоса заполнена до 100%.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QApplication,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)


class StartupSplash(QWidget):
    """Небольшое окно со строкой состояния запуска."""

    def __init__(self, title: str = "CMDB", parent=None):
        super().__init__(parent)
        # Окно-заставка без заголовка и без кнопки на панели задач:
        # не мелькает отдельным окном «CMDB».
        self.setWindowTitle("")
        self.setWindowFlags(
            Qt.SplashScreen | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setFixedSize(430, 150)
        self.setStyleSheet(
            "QWidget { background-color: #1b2430; }"
            "QLabel#startup_title { color: #22c1e8; font-size: 24px; "
            "font-weight: 700; letter-spacing: 1px; }"
            "QLabel#startup_status { color: #dbe4ee; font-size: 13px; }"
            "QProgressBar { background-color: #2b3a4d; border: none; "
            "border-radius: 5px; height: 10px; }"
            "QProgressBar::chunk { background-color: #22c1e8; "
            "border-radius: 5px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        self.title_label = QLabel(title, self)
        self.title_label.setObjectName("startup_title")
        layout.addWidget(self.title_label)
        self.status_label = QLabel("Запуск приложения…", self)
        self.status_label.setObjectName("startup_status")
        layout.addWidget(self.status_label)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        layout.addStretch(1)

    def set_step(self, percent: int, text: str) -> None:
        """Обновляет строку состояния и заполнение полосы."""
        self.status_label.setText(text)
        self.progress.setValue(max(0, min(100, int(percent))))
        QApplication.processEvents()

    def finish(self) -> None:
        """Заполняет полосу до конца и закрывает окно запуска."""
        self.set_step(100, "Готово")
        self.close()

    def show_centered(self) -> None:
        """Показывает окно по центру экрана."""
        screen = QApplication.primaryScreen()
        if screen is not None:
            geometry = screen.availableGeometry()
            self.move(
                geometry.center().x() - self.width() // 2,
                geometry.center().y() - self.height() // 2,
            )
        self.show()
        QApplication.processEvents()


__all__ = ["StartupSplash"]
