"""
Базовый диалог создания и изменения записи.

Форма строится из описания полей (utils/fields.py): подпись, валидатор и
тип виджета задаются в одном месте.

Каждое редактируемое поле — выпадающий список с уже введёнными значениями
(редактируемый: можно и выбрать, и напечатать своё) и кнопка «…» рядом. Кнопка
открывает таблицу значений этого атрибута: видно значение и сколько записей
его используют, двойной клик подставляет значение в поле. Бизнес-ключ (код,
инвентарный номер, логин) такой кнопки не имеет: его значения уникальны.

Ошибки сервиса показываются текстом и красной рамкой у конкретного поля —
пользователь видит, что править.
"""
from __future__ import annotations

import html
import logging
import math
import re

from PyQt5.QtCore import QDate, QRegExp, Qt
from PyQt5.QtGui import QRegExpValidator
from PyQt5.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from services.model_service import DEVICE_TYPES, FILL_FIELDS, ModelService
from ui import style
from ui.dialogs.changes_dialog import (
    ReviewField,
    diff_fields,
    review_changes,
    snapshot,
)
from ui.dialogs.values_dialog import ValuesDialog
from ui.widgets.field_options import field_values
from utils.errors import CmdbError, StaleVersionError, ValidationError
from utils.fields import (
    ENTITY_EQUIPMENT_TYPE,
    ENTITY_KEYS,
    ENTITY_LABELS,
    FIELDS,
    LINK_FIELDS,
    Field,
    entity_status_scope,
    status_options,
)
from utils.numbering import number_prefix
from utils.soft_hints import find_suggestion, hint_text
from utils.validators import STATUS_LABELS, warranty_until_from

logger = logging.getLogger(__name__)


def _parse_date_value(value) -> QDate | None:
    """2021, dd.mm.yyyy или ISO → дата; иначе None."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit() and len(text) == 4:
        return QDate(int(text), 1, 1)
    for fmt in ("dd.MM.yyyy", "yyyy-MM-dd"):
        parsed = QDate.fromString(text[:10], fmt)
        if parsed.isValid():
            return parsed
    return None


def _unique_values(values) -> list[str]:
    """Значения без повторов с сохранением порядка."""
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        text = str(raw or "").strip()
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        result.append(text)
    return result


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
        # Связи техники: рабочее место и пользователь. Колонок в БД у них нет,
        # поэтому они не входят в поля записи и применяются после сохранения.
        self.link_fields: tuple[Field, ...] = LINK_FIELDS.get(self.ENTITY, ())
        self.widgets: dict[str, QWidget] = {}
        self.link_widgets: dict[str, QComboBox] = {}
        self.pickers: dict[str, QToolButton] = {}
        self.hints: dict[str, QLabel] = {}
        self._hint_values: dict[str, str] = {}
        self._hint_fields = {field.name: field for field in self.fields}
        self.missing = False
        self._opened_valid_from = ""
        self._values_filled = False
        # Автозаполнение по модели: ручные правки не затираются.
        self._touched_fields: set[str] = set()
        self._default_values: dict[str, str] = {}
        self._applying_model = False
        self._applying_warranty = False
        self._warranty_empty = False
        self._loading = True

        label = ENTITY_LABELS[self.ENTITY]
        if key:
            self.setWindowTitle(f"Изменение: {label} {key}")
        else:
            self.setWindowTitle(f"Новая запись: {label.lower()}")
        self.saved_key = ""
        self._build_ui()
        if key:
            self._load(key)
        else:
            self._capture_new_defaults()
            self._fill_key_prefix()
        self._initial_values = snapshot(self._review_fields())
        self._loading = False
        if self.ENTITY in DEVICE_TYPES:
            if not self.key or self._warranty_empty:
                self._recalculate_warranty()
        self.fit_to_content()

    # ------------------------------------------------------------------ #
    #  Построение формы
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(16, 16, 16, 16)
        self.main_layout.setSpacing(12)

        self.group = QGroupBox("Реквизиты")
        self.form_columns = self._form_columns()
        columns_layout = QHBoxLayout(self.group)
        columns_layout.setContentsMargins(16, 10, 16, 10)
        columns_layout.setSpacing(18)
        self.form_layouts: list[QFormLayout] = []
        for _index in range(self.form_columns):
            column = QFormLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setHorizontalSpacing(10)
            column.setVerticalSpacing(6)
            # Подпись всегда на одной строке с полем: поле не наезжает на
            # подпись и не переносится под неё.
            column.setRowWrapPolicy(QFormLayout.DontWrapRows)
            column.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            column.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.form_layouts.append(column)
            columns_layout.addLayout(column, 1)
        # Первая колонка остаётся доступной как self.form.
        self.form = self.form_layouts[0]

        total_rows = len(self.fields) + len(self.link_fields)
        per_column = max(1, math.ceil(total_rows / self.form_columns))
        row_number = 0
        for field in self.fields:
            column = self.form_layouts[
                min(row_number // per_column, self.form_columns - 1)
            ]
            widget = self._make_widget(field)
            self.widgets[field.name] = widget
            caption = field.label + (" *" if field.required else "")
            column.addRow(caption, self._with_picker(field, widget))
            row_number += 1
            if self._has_soft_hint(field):
                hint = QLabel()
                hint.setObjectName("soft_hint")
                hint.setTextFormat(Qt.RichText)
                hint.setWordWrap(True)
                hint.linkActivated.connect(
                    lambda _link, name=field.name: self._apply_soft_hint(name)
                )
                hint.hide()
                self.hints[field.name] = hint
                column.addRow("", hint)

        self._wire_autofill_fields()

        for field in self.link_fields:
            column = self.form_layouts[
                min(row_number // per_column, self.form_columns - 1)
            ]
            widget = self._make_link_widget(field)
            self.link_widgets[field.name] = widget
            if field.name == "assigned_login":
                # Поле «Пользователь» — как «Зарезервировано для»: список
                # сотрудников и кнопка «…» с таблицей пользователей.
                column.addRow(field.label, self._with_link_picker(field, widget))
            else:
                column.addRow(field.label, widget)
            row_number += 1

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setWidget(self.group)
        self.main_layout.addWidget(self.scroll, 1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        save_button = self.buttons.button(QDialogButtonBox.Ok)
        save_button.setText("Проверить")
        save_button.setObjectName("primary")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        self.draft_button = self.buttons.addButton(
            "Сохранить черновик", QDialogButtonBox.ActionRole
        )
        self.draft_button.setToolTip(
            "Сохранить неполную запись и вернуться к ней позже"
        )
        self.draft_button.clicked.connect(self.accept_draft)
        self.buttons.accepted.connect(self.review)
        self.buttons.rejected.connect(self.reject)
        # Подсказка про дату: календарь открывается стрелкой у поля.
        if any(field.kind in ("date", "month") for field in self.fields):
            note = QLabel(
                "Дата подставляется сегодняшняя. Дата производства — "
                "только месяц и год, например 12.2026."
            )
            note.setObjectName("hint")
            note.setWordWrap(True)
            self.main_layout.addWidget(note)
        if self.link_fields:
            note = QLabel(
                "Рабочее место и пользователь применяются сразу после сохранения: "
                "техника появится в карточке РМ и у пользователя."
            )
            note.setObjectName("hint")
            note.setWordWrap(True)
            self.main_layout.addWidget(note)
        self.main_layout.addWidget(self.buttons)

    def _form_columns(self) -> int:
        """Число колонок формы: короткая форма в одну, длинная — в три."""
        total = len(self.fields) + len(self.link_fields)
        if total <= 8:
            return 1
        if total <= 16:
            return 2
        return 3

    def fit_to_content(self) -> None:
        """Подбирает размер окна по содержимому.

        На экране 1920×1080 все реквизиты видны сразу, без прокрутки.
        Прокрутка остаётся запасным вариантом, если окно уменьшить вручную.
        Кнопки всегда находятся вне прокручиваемой области.
        """
        self.ensurePolished()
        self.group.adjustSize()
        hint = self.group.sizeHint()
        margins = self.main_layout.contentsMargins()
        inner_width = max(540, hint.width() + margins.left() + margins.right() + 6)
        if self.form_columns >= 3:
            # Три колонки: используем ширину экрана 1920, чтобы значения
            # в полях не обрезались.
            inner_width = max(inner_width, 1380)
        elif self.form_columns == 2:
            inner_width = max(inner_width, 860)
        width = min(inner_width, 1460)
        extra = 0
        visible_items = 0
        text_width = max(320, width - margins.left() - margins.right())
        for index in range(self.main_layout.count()):
            item = self.main_layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None or widget is self.scroll or widget.isHidden():
                continue
            visible_items += 1
            height = widget.sizeHint().height()
            if isinstance(widget, QLabel) and widget.wordWrap():
                height = max(height, widget.heightForWidth(text_width))
            extra += height
        gaps = max(0, visible_items)
        total_height = (
            margins.top() + margins.bottom() + hint.height() + extra
            + gaps * self.main_layout.spacing() + 6
        )
        height = int(min(max(420, total_height), 860))
        self.setMinimumWidth(560)
        self.resize(width, height)

    def _with_picker(self, field: Field, widget: QWidget) -> QWidget:
        """Поле и кнопка «…» для таблицы значений атрибута."""
        if field.name == self.key_field():
            # Ключ уникален у каждой записи: список значений не нужен.
            return widget

        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(widget, 1)

        button = QToolButton()
        button.setText("…")
        button.setToolTip(f"Таблица значений: {field.label}")
        button.setObjectName("picker")
        button.clicked.connect(
            lambda _checked=False, name=field.name: self.open_values(name)
        )
        self.pickers[field.name] = button
        layout.addWidget(button)
        return row

    def _make_widget(self, field: Field) -> QWidget:
        """Создаёт виджет поля по его описанию."""
        if field.kind == "date":
            # Календарь: по умолчанию текущая дата, а не 2000 год.
            edit = QDateEdit()
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd.MM.yyyy")
            edit.setSpecialValueText("Не указана")
            edit.setMinimumDate(QDate(1970, 1, 1))
            edit.setDate(QDate.currentDate())
            edit.setToolTip(field.hint or "Выберите дату в календаре")
            return edit
        if field.kind == "month":
            # Дата производства: только месяц и год, например 12.2026.
            edit = QLineEdit()
            edit.setPlaceholderText(field.hint or "ММ.ГГГГ")
            edit.setMaxLength(10)
            edit.setToolTip(field.hint or "Укажите месяц и год: 12.2026")
            edit.setText(QDate.currentDate().toString("MM.yyyy"))
            return edit
        if field.kind == "combo":
            # Список статусов — из справочника, только для этого объекта.
            combo = QComboBox()
            for value, label in status_options(entity_status_scope(self.ENTITY)):
                combo.addItem(label, value)
            return combo

        if field.kind == "reference":
            if field.name == "user_login":
                # «Ответственный»: свободный ручной ввод с подсказками из
                # справочника и уже введённых значений. После выбора текст
                # можно очистить до пустого (ответственный снимается).
                combo = QComboBox()
                combo.setEditable(True)
                combo.setInsertPolicy(QComboBox.NoInsert)
                edit = combo.lineEdit()
                edit.setClearButtonEnabled(True)
                edit.setPlaceholderText(
                    field.hint or "Фамилия, имя, отчество или выбор из списка"
                )
                edit.textEdited.connect(
                    lambda text, name=field.name: self._update_soft_hint(name, text)
                )
                combo.activated.connect(
                    lambda _index, name=field.name: self._clear_soft_hint(name)
                )
                combo.setToolTip(
                    "Можно выбрать сотрудника, ввести новое имя или оставить пустым"
                )
                return combo
            # Значения справочника выбираются из выпадающего списка.
            combo = QComboBox()
            combo.addItem("— не выбрано —", "")
            if field.reference == "users":
                for value, label in self.services.users.choices():
                    combo.addItem(label, value)
            combo.setEditable(False)
            return combo

        # Остальные поля: выпадающий список с уже введёнными значениями.
        # Список заполняется при первом показе формы, значение можно набрать.
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.NoInsert)
        edit = combo.lineEdit()
        if field.hint:
            edit.setPlaceholderText(field.hint)

        if field.name in ("code", "inventory_no"):
            # Заглавные буквы и разрешённые символы; строгость проверяет сервис.
            edit.setValidator(QRegExpValidator(QRegExp(r"[А-ЯЁA-Z0-9._/\-]{0,32}")))
            edit.textEdited.connect(lambda text, w=combo: self._apply_upper(w, text))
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

        if self._has_soft_hint(field):
            edit.textEdited.connect(
                lambda text, name=field.name: self._update_soft_hint(name, text)
            )
            combo.activated.connect(
                lambda _index, name=field.name: self._clear_soft_hint(name)
            )

        return combo

    # ------------------------------------------------------------------ #
    #  Автозаполнение по справочнику моделей
    # ------------------------------------------------------------------ #
    def _capture_new_defaults(self) -> None:
        """На новой записи дата и месяц по умолчанию считаются пустыми."""
        for field in self.fields:
            if field.kind not in ("date", "month"):
                continue
            widget = self.widgets.get(field.name)
            if isinstance(widget, QDateEdit):
                self._default_values[field.name] = widget.text().strip()
            elif isinstance(widget, QLineEdit):
                self._default_values[field.name] = widget.text().strip()

    def _field_text(self, name: str) -> str:
        """Текущее текстовое значение поля формы."""
        widget = self.widgets.get(name)
        if widget is None:
            return ""
        if isinstance(widget, QDateEdit):
            text = widget.text().strip()
            return "" if text == "Не указана" else text
        if isinstance(widget, QComboBox):
            return str(widget.currentText() or "").strip()
        return str(widget.text() or "").strip()

    def _mark_touched(self, name: str) -> None:
        """Поле изменено вручную — автозаполнение его не трогает."""
        if self._loading or self._applying_model or self._applying_warranty:
            return
        self._touched_fields.add(name)

    def _wire_autofill_fields(self) -> None:
        """Следит за ручным вводом полей модели и характеристик."""
        if self.ENTITY not in DEVICE_TYPES:
            return
        model_widget = self.widgets.get("model")
        if isinstance(model_widget, QComboBox):
            if model_widget.isEditable():
                model_widget.lineEdit().textEdited.connect(
                    lambda _text: self._on_model_changed()
                )
            model_widget.activated.connect(
                lambda _index: self._on_model_changed()
            )
            if model_widget.isEditable():
                model_widget.lineEdit().textEdited.connect(
                    lambda _text: self._mark_touched("model")
                )
            model_widget.activated.connect(
                lambda _index: self._mark_touched("model")
            )
        for name in FILL_FIELDS:
            widget = self.widgets.get(name)
            if widget is None or name == "model":
                continue
            if isinstance(widget, QDateEdit):
                widget.dateChanged.connect(
                    lambda _value, n=name: self._mark_touched(n)
                )
            elif isinstance(widget, QComboBox):
                if widget.isEditable():
                    widget.lineEdit().textEdited.connect(
                        lambda _text, n=name: self._mark_touched(n)
                    )
                widget.activated.connect(
                    lambda _index, n=name: self._mark_touched(n)
                )
            elif isinstance(widget, QLineEdit):
                widget.textEdited.connect(
                    lambda _text, n=name: self._mark_touched(n)
                )

        # Гарантия автоматически следует за датой производства.
        if self.ENTITY in DEVICE_TYPES:
            manufacture = self.widgets.get("manufacture_date")
            if isinstance(manufacture, QLineEdit):
                manufacture.textChanged.connect(
                    lambda _text: self._recalculate_warranty()
                )

    def _on_model_changed(self) -> None:
        """Пользователь ввёл или выбрал модель — подставить пустые поля."""
        if self._loading or self._applying_model:
            return
        self._apply_model_autofill()

    def _apply_model_autofill(self) -> None:
        """Заполняет пустые характеристики из справочника моделей."""
        if self.ENTITY not in DEVICE_TYPES:
            return
        model_text = self._field_text("model")
        if not model_text:
            return
        try:
            catalog = self.services.models.find_model(
                model_text, DEVICE_TYPES[self.ENTITY]
            )
        except Exception:  # noqa: BLE001 - справочник не ломает форму
            catalog = None
        if catalog is None:
            return
        device: dict = {}
        columns: list[str] = []
        for name in FILL_FIELDS:
            if name not in self.widgets or name in self._touched_fields:
                continue
            value = self._field_text(name)
            if (
                name in self._default_values
                and value == self._default_values[name]
            ):
                value = ""
            device[name] = value
            columns.append(name)
        if not columns:
            return
        changes = ModelService.device_changes(catalog, device, columns)
        if not changes:
            return
        self._applying_model = True
        try:
            for name, value in changes.items():
                if name == "manufacture_date":
                    text = str(value)
                    if len(text) >= 7 and text[4] == "-":
                        text = f"{text[5:7]}.{text[:4]}"
                    self._apply_value(name, text)
                else:
                    self._apply_value(name, str(value))
        finally:
            self._applying_model = False

    def _manufacture_iso(self) -> str:
        """Дата производства из поля формы в виде YYYY-MM."""
        text = self._field_text("manufacture_date").strip()
        if not text:
            return ""
        if len(text) >= 7 and text[4] == "-":
            return text[:7]
        match = re.fullmatch(r"(\d{1,2})[.\-/](\d{4})", text)
        if match:
            month, year = match.groups()
            if 1 <= int(month) <= 12:
                return f"{year}-{int(month):02d}"
        if re.fullmatch(r"\d{4}", text):
            return text
        return text

    def _warranty_months_for_model(self) -> int:
        """Срок гарантии из выбранной модели или 12 месяцев по умолчанию."""
        months = 12
        if self.ENTITY not in DEVICE_TYPES:
            return months
        model_text = self._field_text("model")
        if not model_text:
            return months
        try:
            catalog = self.services.models.find_model(
                model_text, DEVICE_TYPES[self.ENTITY]
            )
        except Exception:  # noqa: BLE001 - справочник не ломает форму
            catalog = None
        if catalog is not None:
            try:
                months = int(catalog.get("warranty_months", 12))
            except (TypeError, ValueError):
                months = 12
        if months < 0:
            months = 12
        return months

    def _recalculate_warranty(self) -> None:
        """Пересчитывает гарантию по дате производства, если её не меняли."""
        if self._loading or self._applying_warranty:
            return
        if "warranty_until" in self._touched_fields:
            return
        if "warranty_until" not in self.widgets:
            return
        manufacture = self._manufacture_iso()
        if not manufacture:
            return
        warranty = warranty_until_from(manufacture, self._warranty_months_for_model())
        if not warranty:
            return
        parsed = _parse_date_value(warranty)
        if parsed is None:
            return
        self._applying_warranty = True
        try:
            self.widgets["warranty_until"].setDate(parsed)
        finally:
            self._applying_warranty = False

    def _with_link_picker(self, field: Field, widget: QWidget) -> QWidget:
        """Поле связи и кнопка «…» со списком пользователей."""
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(widget, 1)
        button = QToolButton()
        button.setText("…")
        button.setToolTip(f"Таблица значений: {field.label}")
        button.setObjectName("picker")
        button.clicked.connect(
            lambda _checked=False, name=field.name: self.open_link_values(name)
        )
        self.pickers[field.name] = button
        layout.addWidget(button)
        return row

    def open_link_values(self, name: str) -> None:
        """Таблица пользователей для поля «Пользователь»."""
        field = next(
            (item for item in self.link_fields if item.name == name), None
        )
        if field is None:
            return
        items = self._value_items(
            Field("assigned_login", field.label, kind="reference",
                  reference="users")
        )
        dialog = ValuesDialog(
            f"Значения: {field.label}", items, parent=self,
            add_factory=lambda parent: self._add_value(
                Field("assigned_login", field.label, kind="reference",
                      reference="users"),
                parent,
            ),
        )
        if dialog.exec_() == QDialog.Accepted:
            self._reload_lists()
            self._select_link(name, dialog.selected_value() or "")

    def _reload_link_lists(self) -> None:
        """Перечитывает списки связей после добавления пользователя или РМ."""
        for name, combo in self.link_widgets.items():
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            if name == "workplace_code":
                combo.addItem("— не размещена —", "")
                for code, label in self.services.workplaces.choices():
                    combo.addItem(label, code)
            else:
                combo.addItem("— не выдана —", "")
                for value, label in self.services.users.choices():
                    combo.addItem(label, value)
            index = combo.findData(current)
            combo.setCurrentIndex(index if index >= 0 else 0)
            combo.blockSignals(False)

    def _make_link_widget(self, field: Field) -> QComboBox:
        """Список рабочих мест или пользователей для связи техники."""
        combo = QComboBox()
        combo.setMinimumWidth(280)
        combo.setEditable(False)
        if field.reference == "workplaces":
            combo.addItem("— не размещена —", "")
            for code, label in self.services.workplaces.choices():
                combo.addItem(label, code)
        else:
            combo.addItem("— не выдана —", "")
            for value, label in self.services.users.choices():
                combo.addItem(label, value)
        combo.setToolTip(field.hint)
        return combo

    @staticmethod
    def _apply_upper(widget: QComboBox, text: str) -> None:
        """Приводит код/номер к верхнему регистру прямо при вводе."""
        upper = text.upper()
        if widget.currentText() != upper:
            widget.setEditText(upper)

    def key_field(self) -> str:
        """Имя бизнес-ключа сущности."""
        return ENTITY_KEYS[self.ENTITY]

    def _fill_key_prefix(self) -> None:
        """Новая запись: номер выдаётся автоматически.

        Префикс берётся из настроек приложения (Файл → Настройки…), номер —
        следующий свободный по порядку. Поле только для чтения: так номер
        не задваивается из-за ручного ввода.
        """
        name = self.key_field()
        widget = self.widgets.get(name)
        if widget is None:
            return
        prefix = number_prefix(getattr(self.services, "config", None), self.ENTITY)
        try:
            number = self.service.repo.next_key(prefix)
        except Exception:  # noqa: BLE001 - номер не должен ломать форму
            number = prefix
        note = "Номер выдаётся автоматически: следующий свободный по порядку."
        if isinstance(widget, QComboBox):
            widget.setEditText(number)
            edit = widget.lineEdit()
            if self.ENTITY == "users" and name == "login":
                # Логин можно изменить: подсказка покажет уже существующий.
                edit.setToolTip(
                    "Логин выдан автоматически. При вводе подсказка "
                    "покажет уже существующий логин."
                )
            else:
                edit.setReadOnly(True)
                edit.setToolTip(note)
        else:
            widget.setText(number)
            widget.setReadOnly(True)
            widget.setToolTip(note)

    # ------------------------------------------------------------------ #
    #  Списки значений
    # ------------------------------------------------------------------ #
    def showEvent(self, event) -> None:  # noqa: N802 - имя из Qt
        """При первом показе заполняет выпадающие списки значениями из БД."""
        super().showEvent(event)
        self._fill_values()

    def _fill_values(self) -> None:
        """Значения полей, которые уже есть в актуальных записях."""
        if self._values_filled:
            return
        self._values_filled = True
        for field in self.fields:
            if field.name == "user_login":
                self._fill_responsible()
                continue
            if field.kind in ("combo", "reference", "date"):
                continue
            if field.name == self.key_field() and field.name != "login":
                continue
            widget = self.widgets[field.name]
            if not isinstance(widget, QComboBox):
                continue
            if field.name == "login":
                values = [
                    str(row.get("login") or "").strip()
                    for row in self.services.users.list_current("", "", 1000)
                ]
                values = [value for value in values if value]
            else:
                values = field_values(self.services, self.ENTITY, field)
            if field.name == "model" and self.ENTITY in DEVICE_TYPES:
                try:
                    catalog = self.services.models.model_names(self.ENTITY)
                except Exception:  # noqa: BLE001 - подсказки не ломают форму
                    catalog = []
                values = _unique_values(list(catalog) + list(values))
            text = widget.currentText()
            widget.blockSignals(True)
            widget.clear()
            for value in values:
                widget.addItem(value, value)
            # Текущее значение остаётся в списке, даже если его нет в справочнике.
            if text and text not in values:
                widget.insertItem(0, text, text)
            widget.setEditText(text)
            widget.blockSignals(False)

    def _responsible_users(self) -> list[tuple[str, str]]:
        """Пары (логин, отображаемое имя) сотрудников для поля «Ответственный»."""
        try:
            rows = self.services.users.list_current("", "", 1000)
        except Exception:  # noqa: BLE001 - список не должен ломать форму
            rows = []
        pairs: list[tuple[str, str]] = []
        for row in rows:
            login = str(row.get("login") or "").strip()
            if not login:
                continue
            fio = str(row.get("fio") or "").strip()
            pairs.append((login, fio or login))
        return pairs

    def _responsible_display(self, value) -> str:
        """Отображаемое имя ответственного: ФИО вместо логина, если оно есть."""
        text = str(value or "").strip()
        if not text:
            return ""
        for login, display in self._responsible_users():
            if login.casefold() == text.casefold():
                return display
            if display.casefold() == text.casefold():
                return display
        return text

    def _fill_responsible(self) -> None:
        """Заполняет поле «Ответственный» подсказками из справочника и данных."""
        widget = self.widgets.get("user_login")
        if not isinstance(widget, QComboBox):
            return
        current = widget.currentText().strip()
        pairs = self._responsible_users()
        known: list[str] = []
        try:
            known = field_values(self.services, self.ENTITY, self._hint_fields["user_login"], limit=1000)
        except Exception:  # noqa: BLE001 - подсказки не должны ломать форму
            known = []
        seen = {display.casefold() for _login, display in pairs}
        logins = {login.casefold() for login, _display in pairs}
        extra: list[tuple[str, str]] = []
        for value in known:
            text = str(value or "").strip()
            if not text:
                continue
            # Уже введённое значение: логин превращаем в ФИО, новый текст
            # оставляем как есть.
            display = self._responsible_display(text)
            if display.casefold() in seen or text.casefold() in logins:
                continue
            seen.add(display.casefold())
            extra.append((display, display))
        widget.blockSignals(True)
        widget.clear()
        for login, display in pairs:
            widget.addItem(display, login)
        for value, display in extra:
            widget.addItem(display, value)
        if current and not any(
            widget.itemText(index) == current for index in range(widget.count())
        ):
            widget.insertItem(0, current, current)
        widget.setEditText(current)
        widget.blockSignals(False)

    def _value_items(self, field: Field) -> list[dict]:
        """Строки таблицы значений атрибута: значение, подпись, число записей."""
        if field.kind == "combo":
            scope = entity_status_scope(self.ENTITY)
            items = []
            for row in self.services.statuses.list_items():
                if str(row["applies_to"]) not in ("all", scope):
                    continue
                items.append(
                    {
                        "value": str(row["code"]),
                        "title": str(row["label"]),
                        "total": int(row["usage"]),
                    }
                )
            return items

        if field.kind == "reference":
            if field.reference != "users":
                return []
            return [
                {
                    "value": str(user["login"]),
                    "title": f"{user['login']} — {user.get('fio') or 'без ФИО'}",
                    "total": None,
                }
                for user in self.services.users.list_current("", "", 1000)
            ]

        if field.name == "model" and self.ENTITY in DEVICE_TYPES:
            known = field_values(
                self.services, self.ENTITY, field, limit=1000
            )
            try:
                catalog = self.services.models.model_names(self.ENTITY)
            except Exception:  # noqa: BLE001 - подсказки не ломают форму
                catalog = []
            return [
                {"value": value, "title": value, "total": None}
                for value in _unique_values(list(catalog) + list(known))
            ]

        if field.source:
            return [
                {"value": value, "title": value, "total": None}
                for value in field_values(self.services, self.ENTITY, field, limit=1000)
            ]

        return [
            {"value": item["value"], "title": item["value"], "total": item["total"]}
            for item in self.service.repo.known_values(field.name, limit=1000)
        ]

    def open_values(self, name: str) -> None:
        """Таблица значений атрибута; выбор подставляет значение в поле."""
        field = next((item for item in self.fields if item.name == name), None)
        if field is None:
            return
        dialog = ValuesDialog(
            f"Значения: {field.label}",
            self._value_items(field),
            parent=self,
            add_factory=lambda parent: self._add_value(field, parent),
        )
        if dialog.exec_() == QDialog.Accepted:
            self._reload_lists()
            self._values_filled = False
            self._fill_values()
            self._apply_value(name, dialog.selected_value())
            if name == "model":
                self._on_model_changed()

    def _add_value(self, field: Field, parent) -> str:
        """Добавляет новое значение в БД и возвращает его.

        Текст, число, IP — в справочник значений атрибута (`attribute_values`),
        статус — в справочник `statuses`, ответственный — в `users`.
        """
        if field.kind == "combo":
            # Импорт внутри: справочник статусов сам использует формы записей.
            from ui.tabs.statuses_tab import StatusDialog

            dialog = StatusDialog(self.services, None, parent)
            if dialog.exec_() != QDialog.Accepted:
                return ""
            return dialog.created_code

        if field.kind == "reference":
            from ui.dialogs.user_dialog import UserDialog

            dialog = UserDialog(self.services, None, parent)
            if dialog.exec_() != QDialog.Accepted:
                return ""
            return str(dialog.values().get("login", "") or "")

        text, accepted = QInputDialog.getText(
            parent, "Новое значение", f"{field.label}:"
        )
        if not accepted or not str(text).strip():
            return ""
        try:
            cleaned = self.service.repo.clean({field.name: text}, partial=True)
        except ValidationError as exc:
            QMessageBox.warning(parent, "Проверьте данные", exc.message)
            return ""
        value = str(cleaned.get(field.name) or "")
        if not value:
            return ""
        self.service.repo.remember_value(field.name, value, self.services.user)
        return value

    def _reload_lists(self) -> None:
        """Перечитывает статусы и справочник пользователей в списках."""
        for field in self.fields:
            widget = self.widgets[field.name]
            if not isinstance(widget, QComboBox) or widget.isEditable():
                continue
            current = widget.currentData()
            widget.blockSignals(True)
            widget.clear()
            if field.kind == "combo":
                for value, label in status_options(entity_status_scope(self.ENTITY)):
                    widget.addItem(label, value)
            else:
                widget.addItem("— не выбрано —", "")
                if field.reference == "users":
                    for value, label in self.services.users.choices():
                        widget.addItem(label, value)
            index = widget.findData(current)
            widget.setCurrentIndex(index if index >= 0 else 0)
            widget.blockSignals(False)
        self._reload_link_lists()

    def _apply_value(self, name: str, value: str) -> None:
        """Подставляет выбранное значение в поле формы."""
        if not value and name != "user_login":
            return
        widget = self.widgets[name]
        if isinstance(widget, QDateEdit):
            parsed = _parse_date_value(value)
            if parsed is not None:
                widget.setDate(parsed)
            return
        if isinstance(widget, QComboBox) and not widget.isEditable():
            index = widget.findData(value)
            if index >= 0:
                widget.setCurrentIndex(index)
            return
        if isinstance(widget, QComboBox):
            if name == "user_login":
                # Логин из таблицы значений показываем фамилией; пустое
                # значение очищает поле.
                widget.setEditText(
                    self._responsible_display(value) if value else ""
                )
                return
            widget.setEditText(value)
            return
        widget.setText(value)
        if name == "model":
            self._on_model_changed()

    # ------------------------------------------------------------------ #
    #  Мягкая подсказка существующего значения
    # ------------------------------------------------------------------ #
    def _has_soft_hint(self, field: Field) -> bool:
        """Есть ли у поля мягкая подсказка уже введённого значения."""
        if field.name == "user_login":
            return True
        if field.kind in ("date", "month", "combo", "reference"):
            return False
        if field.name == self.key_field() and field.name != "login":
            return False
        return True

    def _clear_soft_hint(self, name: str) -> None:
        """Прячет подсказку поля."""
        hint = self.hints.get(name)
        if hint is not None:
            hint.hide()
        self._hint_values.pop(name, None)

    def _update_soft_hint(self, name: str, text: str) -> None:
        """Показывает существующее значение, похожее на введённый текст."""
        hint = self.hints.get(name)
        widget = self.widgets.get(name)
        if hint is None or not isinstance(widget, QComboBox):
            return
        candidates: list[str] = []
        seen: set[str] = set()
        for index in range(widget.count()):
            if name == "user_login":
                value = str(widget.itemText(index)).strip()
            else:
                data = widget.itemData(index)
                value = str(
                    data if data not in (None, "") else widget.itemText(index)
                ).strip()
            if not value or value in seen:
                continue
            seen.add(value)
            candidates.append(value)
        field = self._hint_fields.get(name)
        suggestion = find_suggestion(
            text, candidates, name, field.kind if field else ""
        )
        if suggestion is None:
            self._clear_soft_hint(name)
            return
        if not suggestion.unique and str(text).strip() == suggestion.value:
            self._clear_soft_hint(name)
            return
        self._hint_values[name] = suggestion.value
        label = html.escape(hint_text(suggestion))
        hint.setText(f"<a href='apply'>{label}</a>")
        hint.setToolTip("Нажмите, чтобы подставить значение в поле")
        hint.show()

    def _apply_soft_hint(self, name: str) -> None:
        """Подставляет значение из мягкой подсказки в поле."""
        value = self._hint_values.get(name)
        if not value:
            return
        self._apply_value(name, value)
        self._clear_soft_hint(name)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def _load(self, key: str) -> None:
        # Запоминаем версию, с которой открыта форма (блокировка правки).
        record = self.service.get_current(key)
        self._opened_valid_from = str(record.get("valid_from") or "") if record else ""

        data = self.service.get_current(key)
        if data is None:
            self.missing = True
            QMessageBox.warning(
                self,
                "Запись не найдена",
                f"{ENTITY_LABELS[self.ENTITY]} «{key}» отсутствует в актуальных данных.",
            )
            return
        if data.get("is_draft"):
            self.setWindowTitle(self.windowTitle() + " — черновик")
        for field in self.fields:
            widget = self.widgets[field.name]
            value = data.get(field.name)
            if field.name == "warranty_until" and value in (None, ""):
                self._warranty_empty = True
            if field.kind == "month" and not isinstance(widget, QDateEdit):
                text = "" if value is None else str(value)
                if len(text) >= 7 and text[4] == "-":
                    text = f"{text[5:7]}.{text[:4]}"
                widget.setText(text)
            elif isinstance(widget, QDateEdit):
                parsed = _parse_date_value(value)
                if parsed is not None:
                    widget.setDate(parsed)
                else:
                    widget.setDate(QDate.currentDate())
                    self._default_values[field.name] = widget.text().strip()
            elif isinstance(widget, QComboBox) and not widget.isEditable():
                # Статус по умолчанию — active, справочное поле — пусто.
                default = "active" if field.kind == "combo" else ""
                index = widget.findData(value if value is not None else default)
                if index < 0 and value:
                    # Статус исключён из области применения уже после записи —
                    # показываем его, чтобы правка не потеряла значение.
                    widget.addItem(STATUS_LABELS.get(str(value), str(value)), value)
                    index = widget.count() - 1
                widget.setCurrentIndex(index if index >= 0 else 0)
            elif isinstance(widget, QComboBox):
                if field.name == "user_login":
                    widget.setEditText(self._responsible_display(value))
                else:
                    widget.setEditText("" if value is None else str(value))
                if field.name == self.key_field():
                    # Бизнес-ключ не меняется правкой: это уже другая запись.
                    edit = widget.lineEdit()
                    edit.setReadOnly(True)
                    edit.setToolTip("Номер существующей записи не меняется.")
            else:
                widget.setText("" if value is None else str(value))
                if field.name == self.key_field():
                    widget.setReadOnly(True)

        # Связи техники: где стоит сейчас и кому выдана.
        if self.link_fields:
            placement = data.get("placement") or {}
            self._select_link("workplace_code", str(placement.get("workplace_code") or ""))
            owner = next(
                (
                    link
                    for link in (data.get("users") or [])
                    if str(link.get("relation") or "owner") == "owner"
                ),
                None,
            )
            self._select_link(
                "assigned_login",
                str(owner["user_login"]) if owner else "",
            )

    def _select_link(self, name: str, value: str) -> None:
        """Выбирает значение в списке связи."""
        combo = self.link_widgets.get(name)
        if combo is None:
            return
        index = combo.findData(value)
        combo.setCurrentIndex(index if index >= 0 else 0)

    def _link_value(self, name: str) -> str:
        """Выбранное значение списка связи."""
        combo = self.link_widgets.get(name)
        return str(combo.currentData() or "") if combo is not None else ""

    def _apply_links(self, data: dict) -> None:
        """Применяет рабочее место и пользователя после сохранения записи."""
        if not self.link_fields:
            return
        key = str(data.get(self.key_field()) or self.key or "").strip()
        if not key:
            return
        equipment_type = ENTITY_EQUIPMENT_TYPE[self.ENTITY]
        author = self.services.user
        errors: list[str] = []

        workplace = self._link_value("workplace_code")
        current = self.services.links.owner_of(equipment_type, key)
        current_code = str(current["workplace_code"]) if current else ""
        if workplace != current_code:
            try:
                if current:
                    self.services.links.detach_by_row(int(current["row_id"]), author)
                if workplace:
                    self.services.links.attach(workplace, equipment_type, key, user=author)
            except CmdbError as exc:
                errors.append(str(exc))

        login = self._link_value("assigned_login")
        links = self.services.assignments.users_of_device(equipment_type, key)
        logins = [str(link["user_login"]) for link in links]
        if login and login not in logins:
            try:
                # Сначала выдаём выбранному, затем снимаем остальные: так
                # техника не остаётся без пользователя при ошибке.
                self.services.assignments.attach(
                    login, equipment_type, key, "owner", "", author
                )
                for link in links:
                    self.services.assignments.detach_by_row(int(link["row_id"]), author)
            except CmdbError as exc:
                errors.append(str(exc))
        elif not login and links:
            try:
                for link in links:
                    self.services.assignments.detach_by_row(int(link["row_id"]), author)
            except CmdbError as exc:
                errors.append(str(exc))

        if errors:
            QMessageBox.warning(
                self,
                "Связи не сохранены",
                "Запись сохранена, но связи изменились не полностью:\n"
                + "\n".join(errors),
            )

    def values(self) -> dict:
        """Значения формы в виде словаря для сервиса."""
        result: dict = {}
        for field in self.fields:
            widget = self.widgets[field.name]
            if isinstance(widget, QDateEdit):
                text = widget.text().strip()
                result[field.name] = "" if text == "Не указана" else text
            elif isinstance(widget, QComboBox):
                if widget.isEditable():
                    result[field.name] = widget.currentText().strip()
                else:
                    result[field.name] = widget.currentData()
            else:
                result[field.name] = widget.text().strip()
        return result

    # ------------------------------------------------------------------ #
    #  Сохранение
    # ------------------------------------------------------------------ #
    def _save(self, draft: bool = False) -> bool:
        """Пишет запись через сервис. False — диалог остаётся открытым.

        draft=True — сохранить как черновик: обязательные поля можно не
        заполнять и вернуться к записи позже.
        """
        for widget in self.widgets.values():
            style.clear_error(widget)

        data = self.values()
        if "user_login" in self.widgets:
            raw_name = str(data.get("user_login") or "").strip()
            try:
                data["user_login"] = (
                    self.services.users.ensure_by_name(
                        raw_name, self.services.user
                    )
                    if raw_name else None
                )
            except ValidationError as exc:
                widget = self.widgets.get("user_login")
                if widget is not None:
                    style.mark_error(widget)
                    widget.setFocus()
                QMessageBox.warning(self, "Проверьте данные", exc.message)
                return False
            except CmdbError as exc:
                QMessageBox.warning(self, "Не удалось сохранить", str(exc))
                return False
        try:
            if self.key:
                # Версию, с которой открыта форма, сверяет сам репозиторий
                # внутри транзакции: правка не затрёт чужую.
                self.service.update(
                    self.key,
                    data,
                    self.services.user,
                    expected_valid_from=getattr(self, "_opened_valid_from", ""),
                    draft=draft,
                )
                self.saved_key = self.key
            else:
                self.service.create(data, self.services.user, draft=draft)
                self.saved_key = str(data.get(self.key_field()) or "")
                if "user_login" in self.widgets:
                    widget = self.widgets["user_login"]
                    if isinstance(widget, QComboBox):
                        self._fill_responsible()
                        widget.setEditText(
                            self._responsible_display(data.get("user_login"))
                        )
            self._apply_links(data)
        except ValidationError as exc:
            widget = self.widgets.get(exc.field)
            if widget is not None:
                style.mark_error(widget)
                widget.setFocus()
            QMessageBox.warning(self, "Проверьте данные", exc.message)
            return False
        except StaleVersionError as exc:
            # Запись изменили, пока форма была открыта. Сохранять поверх
            # нельзя: второй пользователь затёр бы чужую правку.
            QMessageBox.warning(self, "Запись изменилась", str(exc))
            if QMessageBox.question(
                self,
                "Перечитать запись",
                "Показать текущие значения записи?\n"
                "Несохранённые правки этой формы будут потеряны.",
            ) == QMessageBox.Yes:
                self._load(self.key)
            return False
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось сохранить", str(exc))
            return False
        return True

    def _review_fields(self) -> list[ReviewField]:
        """Поля формы для окна изменений."""
        fields: list[ReviewField] = []
        for field in self.fields:
            widget = self.widgets.get(field.name)
            if widget is not None:
                fields.append(ReviewField(field.name, field.label, widget=widget))
        for field in self.link_fields:
            widget = self.link_widgets.get(field.name)
            if widget is not None:
                fields.append(ReviewField(field.name, field.label, widget=widget))
        return fields

    def review(self) -> None:
        """Проверяет изменения и сохраняет запись после подтверждения."""
        if self.missing:
            self.reject()
            return
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self.accept()

    def accept(self) -> None:
        """Сохраняет запись и закрывает диалог только при успехе."""
        if self.missing:
            self.reject()
            return
        if self._save(False):
            QDialog.accept(self)

    def accept_draft(self) -> None:
        """Сохраняет неполную запись как черновик."""
        if self.missing:
            self.reject()
            return
        if self._save(True):
            QDialog.accept(self)
