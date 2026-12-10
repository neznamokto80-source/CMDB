"""
Базовый диалог создания и изменения записи.

Форма строится из описания полей (utils/fields.py): подпись, валидатор и
тип виджета задаются в одном месте. Ошибки сервиса показываются текстом и
красной рамкой у конкретного поля — пользователь видит, что править.
"""
from __future__ import annotations

from PyQt5.QtCore import QRegExp
from PyQt5.QtGui import QRegExpValidator
from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from ui import style
from utils.errors import CmdbError, ValidationError
from utils.fields import ENTITY_KEYS, ENTITY_LABELS, FIELDS, Field, status_options


class EntityDialog(QDialog):
    """Форма сущности: создание или новая версия существующей записи."""

    #: Имя сущности: workplaces / computers / printers / monitors.
    ENTITY = ""

    def __init__(self, services: AppServices, key: str | None = None, parent=None):
        super().__init__(parent)
        self.services = services
        self.service = services.entity_service(self.ENTITY)
        self.key = key
        self.fields: tuple[Field, ...] = FIELDS[self.ENTITY]
        self.widgets: dict[str, QWidget] = {}
        self.missing = False

        label = ENTITY_LABELS[self.ENTITY]
        if key:
            self.setWindowTitle(f"Изменение: {label} {key}")
        else:
            self.setWindowTitle(f"Новая запись: {label.lower()}")
        self.setMinimumWidth(500)

        self._build_ui()
        if key:
            self._load(key)

    # ------------------------------------------------------------------ #
    #  Построение формы
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(16, 16, 16, 16)
        self.main_layout.setSpacing(12)

        self.group = QGroupBox("Реквизиты")
        self.form = QFormLayout(self.group)
        self.form.setContentsMargins(16, 12, 16, 12)
        self.form.setSpacing(8)

        for field in self.fields:
            widget = self._make_widget(field)
            self.widgets[field.name] = widget
            caption = field.label + (" *" if field.required else "")
            self.form.addRow(caption, widget)

        self.main_layout.addWidget(self.group)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        save_button = self.buttons.button(QDialogButtonBox.Ok)
        save_button.setText("Сохранить")
        save_button.setObjectName("primary")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.main_layout.addWidget(self.buttons)

    def _make_widget(self, field: Field) -> QWidget:
        """Создаёт виджет поля по его описанию."""
        if field.kind == "combo":
            combo = QComboBox()
            for value, label in status_options():
                combo.addItem(label, value)
            return combo

        if field.kind == "reference":
            # Значения справочника выбираются из выпадающего списка.
            combo = QComboBox()
            combo.addItem("— не выбрано —", "")
            if field.reference == "users":
                for value, label in self.services.users.choices():
                    combo.addItem(label, value)
            combo.setEditable(False)
            return combo

        edit = QLineEdit()
        if field.hint:
            edit.setPlaceholderText(field.hint)

        if field.name in ("code", "inventory_no"):
            # Заглавные буквы и разрешённые символы; строгость проверяет сервис.
            edit.setValidator(QRegExpValidator(QRegExp(r"[А-ЯЁA-Z0-9._/\-]{0,32}")))
            edit.textEdited.connect(lambda text, w=edit: self._apply_upper(w, text))
        elif field.kind == "ip":
            edit.setValidator(QRegExpValidator(QRegExp(r"[0-9.]{0,15}")))
        elif field.kind == "mac":
            edit.setValidator(QRegExpValidator(QRegExp(r"[0-9A-Fa-f:\-]{0,17}")))
        elif field.kind == "int":
            edit.setValidator(QRegExpValidator(QRegExp(r"[0-9]{0,7}")))
        elif field.kind == "float":
            edit.setValidator(QRegExpValidator(QRegExp(r"[0-9.,]{0,6}")))
        elif field.name == "login":
            # Логин — латиница в нижнем регистре, без пробелов.
            edit.setValidator(QRegExpValidator(QRegExp(r"[a-z0-9._\-]{0,32}")))
        elif field.name in ("phone", "phone_number"):
            edit.setValidator(QRegExpValidator(QRegExp(r"[0-9+()\- ]{0,24}")))
        elif field.name == "imei":
            edit.setValidator(QRegExpValidator(QRegExp(r"[0-9]{0,15}")))
        elif field.max_len and field.max_len <= 100:
            edit.setMaxLength(field.max_len)

        return edit

    @staticmethod
    def _apply_upper(widget: QLineEdit, text: str) -> None:
        """Приводит код/номер к верхнему регистру прямо при вводе."""
        upper = text.upper()
        if widget.text() != upper:
            widget.setText(upper)

    def key_field(self) -> str:
        """Имя бизнес-ключа сущности."""
        return ENTITY_KEYS[self.ENTITY]

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def _load(self, key: str) -> None:
        data = self.service.get_current(key)
        if data is None:
            self.missing = True
            QMessageBox.warning(
                self,
                "Запись не найдена",
                f"{ENTITY_LABELS[self.ENTITY]} «{key}» отсутствует в актуальных данных.",
            )
            return
        for field in self.fields:
            widget = self.widgets[field.name]
            value = data.get(field.name)
            if isinstance(widget, QComboBox):
                # Статус по умолчанию — active, справочное поле — пусто.
                default = "active" if field.kind == "combo" else ""
                index = widget.findData(value if value is not None else default)
                widget.setCurrentIndex(index if index >= 0 else 0)
            else:
                widget.setText("" if value is None else str(value))
                if field.name == self.key_field():
                    # Бизнес-ключ не меняется правкой: это уже другая запись.
                    widget.setReadOnly(True)

    def values(self) -> dict:
        """Значения формы в виде словаря для сервиса."""
        result: dict = {}
        for field in self.fields:
            widget = self.widgets[field.name]
            if isinstance(widget, QComboBox):
                result[field.name] = widget.currentData()
            else:
                result[field.name] = widget.text().strip()
        return result

    # ------------------------------------------------------------------ #
    #  Сохранение
    # ------------------------------------------------------------------ #
    def _save(self) -> bool:
        """Пишет запись через сервис. False — диалог остаётся открытым."""
        for widget in self.widgets.values():
            style.clear_error(widget)

        data = self.values()
        try:
            if self.key:
                self.service.update(self.key, data, self.services.user)
            else:
                self.service.create(data, self.services.user)
        except ValidationError as exc:
            widget = self.widgets.get(exc.field)
            if widget is not None:
                style.mark_error(widget)
                widget.setFocus()
            QMessageBox.warning(self, "Проверьте данные", exc.message)
            return False
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось сохранить", str(exc))
            return False
        return True

    def accept(self) -> None:
        """Сохраняет запись и закрывает диалог только при успехе."""
        if self.missing:
            self.reject()
            return
        if self._save():
            QDialog.accept(self)
