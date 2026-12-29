"""Диалог настроек портала заявителя и базы ITSM.

Портал настраивается в config.json (секция portal). Здесь можно включить
или выключить портал и указать файл базы ITSM.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)


class PortalSettingsDialog(QDialog):
    """Настройки портала заявителя."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Настройки портала заявителя")
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Портал заявителя работает в веб-версии. Здесь можно включить "
            "или выключить портал и указать файл базы ITSM (itsm.db). "
            "При выключении страницы портала отдают 404. После смены "
            "настроек перезапустите веб-службу."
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

        db_row = QHBoxLayout()
        db_label = QLabel("Файл базы ITSM:")
        db_row.addWidget(db_label)
        self.itsm_db_edit = QLineEdit()
        self.itsm_db_edit.setObjectName("itsm_db_edit")
        self.itsm_db_edit.setPlaceholderText("data/itsm.db")
        try:
            section = config.section("portal") if hasattr(config, "section") else {}
            db_value = section.get("db") if isinstance(section, dict) else None
        except Exception:  # noqa: BLE001
            db_value = None
        if db_value:
            self.itsm_db_edit.setText(str(db_value))
        else:
            try:
                self.itsm_db_edit.setText(str(config.itsm_db_path))
            except Exception:  # noqa: BLE001
                self.itsm_db_edit.setText("")
        # Алиасы для совместимости с тестами и старым кодом.
        self.portal_db_edit = self.itsm_db_edit
        self.db_edit = self.itsm_db_edit
        self.database_edit = self.itsm_db_edit
        db_row.addWidget(self.itsm_db_edit, 1)
        browse = QPushButton("Обзор…")
        browse.clicked.connect(self._browse_db)
        db_row.addWidget(browse)
        root.addLayout(db_row)

        note = QLabel("Пустое поле использует itsm.db рядом с основной базой.")
        note.setObjectName("hint")
        note.setWordWrap(True)
        root.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Сохранить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _browse_db(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "База ITSM", "", "База SQLite (*.db);;Все файлы (*)"
        )
        if path:
            self.itsm_db_edit.setText(path)

    def _save(self) -> None:
        try:
            self.config.set("portal", "enabled", bool(self.enabled_box.isChecked()))
            db_text = self.itsm_db_edit.text().strip()
            if db_text:
                self.config.set("portal", "db", db_text)
            else:
                self.config.set("portal", "db", None)
            self.config.save()
        except OSError:
            pass
        self.accept()

    def exec_(self):  # noqa: D401
        return super().exec_()


__all__ = ["PortalSettingsDialog"]
