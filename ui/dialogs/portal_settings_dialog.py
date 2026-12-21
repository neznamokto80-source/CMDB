"""Диалог настроек портала заявителя.

Портал настраивается в config.json (секция portal). Отдельного набора
параметров в коде нет, поэтому окно содержит пояснение и переключатель
включения.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
)


class PortalSettingsDialog(QDialog):
    """Настройки портала заявителя."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Настройки портала заявителя")
        self.setMinimumWidth(460)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Портал заявителя работает в веб-версии. Отдельных параметров "
            "портала (заголовок, текст приветствия) в коде нет — портал "
            "использует встроенные шаблоны. Здесь можно только включить или "
            "выключить портал. При выключении его страницы отдают 404, "
            "заявитель не может войти, а ссылки на портал скрываются. "
            "После смены галочки перезапустите веб-службу."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        root.addWidget(hint)

        self.enabled_box = QCheckBox("Портал заявителя включён")
        try:
            section = config.section("portal") if hasattr(config, "section") else {}
            enabled = bool(section.get("enabled", True)) if isinstance(section, dict) else True
        except Exception:  # noqa: BLE001
            enabled = True
        self.enabled_box.setChecked(enabled)
        root.addWidget(self.enabled_box)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Сохранить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _save(self) -> None:
        try:
            self.config.set("portal", "enabled", bool(self.enabled_box.isChecked()))
            self.config.save()
        except OSError:
            pass
        self.accept()

    def exec_(self):  # noqa: D401
        return super().exec_()


__all__ = ["PortalSettingsDialog"]