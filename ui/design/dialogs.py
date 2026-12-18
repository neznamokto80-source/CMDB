"""
Общие правила для диалоговых окон.

В заголовке окна Windows по умолчанию показывает кнопку «?» (контекстная
справка). В CMDB она ничего не делает, поэтому у всех диалогов этот флаг
снимается: и через помощник prepare_dialog(), и общим фильтром событий
приложения, чтобы правило действовало для любого нового окна.
"""
from __future__ import annotations

from PyQt5.QtCore import QEvent, QObject, Qt
from PyQt5.QtWidgets import QApplication, QDialog, QWidget


def prepare_dialog(dialog: QWidget) -> QWidget:
    """Убирает кнопку «?» из заголовка диалогового окна."""
    if dialog is not None:
        dialog.setWindowFlags(
            dialog.windowFlags() & ~Qt.WindowContextHelpButtonHint
        )
    return dialog


class _DialogHelpFilter(QObject):
    """Фильтр приложения: снимает кнопку «?» при показе любого QDialog."""

    def eventFilter(self, obj, event):  # noqa: N802 - имя из Qt
        # Polish приходит до создания окна и первой отрисовки: смена флагов
        # здесь не пересоздаёт окно и не оставляет его пустым.
        if event.type() == QEvent.Polish and isinstance(obj, QDialog):
            flags = obj.windowFlags()
            if flags & Qt.WindowContextHelpButtonHint:
                obj.setWindowFlags(flags & ~Qt.WindowContextHelpButtonHint)
        return False


_filter: _DialogHelpFilter | None = None


def install_dialog_filter(app: QApplication | None = None) -> None:
    """Ставит общий фильтр на приложение (повторный вызов безопасен)."""
    global _filter
    application = app or QApplication.instance()
    if application is None:
        return
    if _filter is None:
        _filter = _DialogHelpFilter(application)
        application.installEventFilter(_filter)


__all__ = ["install_dialog_filter", "prepare_dialog"]
