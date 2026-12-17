"""
Вкладка «Обзор»: сводка IT-активов по данным базы.

Состав как на макете: заголовок с переключателем темы и кнопкой
«Добавить устройство», четыре карточки (всего, в эксплуатации, в ремонте,
черновики) с изменением за 7 дней, таблица «Учёт оборудования» с
фильтрами, экспортом, сортировкой и страницами, кольцевая диаграмма по
типам техники и последние изменения журнала. Только реальные данные.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from ui import style
from ui.widgets import icons
from ui.widgets.status_delegate import StatusChipDelegate
from utils.export import default_name, export_csv
from utils.paths import app_dir
from utils.timeutil import ISO_FORMAT, parse_iso

#: Сколько строк оборудования на одной странице (как на макете — 6).
PAGE_SIZE = 6
#: Высота строки таблицы оборудования.
ROW_HEIGHT = 34

#: Вид техники → сущность раздела и подпись.
ENTITY_BY_TYPE = {
    "pc": "computers",
    "laptop": "laptops",
    "printer": "printers",
    "monitor": "monitors",
    "phone": "phones",
}
TYPE_LABELS = {
    "pc": "ПК",
    "laptop": "Ноутбуки",
    "printer": "Принтеры",
    "monitor": "Мониторы",
    "phone": "Телефоны",
}
#: Группы для диаграммы: четыре вида и «Прочее».
CHART_GROUPS = (
    ("pc", "ПК"),
    ("laptop", "Ноутбуки"),
    ("monitor", "Мониторы"),
    ("printer", "Принтеры"),
)
#: Подписи статусов в списке обзора.
STATUS_OVERVIEW = {"active": "В эксплуатации"}
#: Вид техники → подпись раздела для блока «Последние изменения».
CHANGE_SECTIONS = {
    "pc": "Компьютеры",
    "laptop": "Ноутбуки",
    "monitor": "Мониторы",
    "printer": "Принтеры",
    "phone": "Телефоны",
}

#: Таблица журнала → подпись объекта.
TABLE_LABELS = {
    "devices": "Оборудование",
    "devices_data": "Оборудование",
    "workplaces": "Рабочие места",
    "workplaces_data": "Рабочие места",
    "users": "Пользователи",
    "users_data": "Пользователи",
    "workplace_equipment": "Размещение",
    "workplace_equipment_data": "Размещение",
    "user_equipment": "Выдача",
    "user_equipment_data": "Выдача",
    "equipment_kit_data": "Комплекты",
    "software": "Программы",
    "licenses": "Лицензии",
    "service_jobs": "Обслуживание",
    "cartridges": "Картриджи",
}

#: Поле в изменениях → начало описания действия.
FIELD_ACTIONS = {
    "status": "Изменён статус",
    "owner": "Назначено ответственное лицо",
    "owner_attr_id": "Назначено ответственное лицо",
    "user_id": "Назначен ответственный",
    "user_login": "Назначен ответственный",
    "model": "Изменена модель",
    "model_attr_id": "Изменена модель",
    "location": "Изменено расположение",
    "location_attr_id": "Изменено расположение",
    "cabinet": "Изменён кабинет",
    "department": "Изменено подразделение",
    "storage_place": "Изменено место хранения",
}

#: Колонки таблицы оборудования: ключ сортировки, заголовок.
COLUMNS = (
    ("inventory_no", "Инв. номер"),
    ("device", "Устройство"),
    ("owner", "Ответственный"),
    ("workplace", "Рабочее место"),
    ("status_label", "Статус"),
    ("changed_at", "Последнее изменение"),
)


def short_time(text: str) -> str:
    """Дата изменения для обзора: 15.05.2026, 15:42."""
    try:
        return parse_iso(str(text or "")).astimezone().strftime("%d.%m.%Y, %H:%M")
    except ValueError:
        return str(text or "")


def _delta_text(value: int) -> str:
    """Подпись изменения за 7 дней."""
    if value > 0:
        return f"+{value} за 7 дней"
    return f"{value} за 7 дней"


class ClickableFrame(QFrame):
    """Панель, которая реагирует на щелчок мышью."""

    clicked = pyqtSignal()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - имя из Qt
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class CircleDot(QWidget):
    """Цветная точка для легенды диаграммы."""

    def __init__(self, color: QColor, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedSize(10, 10)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(0.5, 0.5, 9, 9))
        painter.end()


class DonutChart(QWidget):
    """Кольцевая диаграмма «Распределение техники»."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(150, 150)
        self._items: list[tuple[str, int, QColor]] = []
        self._total = 0

    def set_data(self, items: list[tuple[str, int, QColor]], total: int) -> None:
        self._items = list(items)
        self._total = int(total)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(12, 12, 126, 126)
        thickness = 16
        pen = QPen()
        pen.setWidthF(thickness)
        pen.setCapStyle(Qt.FlatCap)
        painter.setPen(pen)
        total = max(1, self._total)
        start = 90 * 16
        drawn = 0
        for _label, count, color in self._items:
            if count <= 0:
                continue
            span = int(round(360 * 16 * count / total))
            if span <= 0:
                continue
            pen.setColor(color)
            painter.setPen(pen)
            painter.drawArc(rect, start, span)
            start += span
            drawn += count
        if drawn == 0:
            pen.setColor(style.color("surface2"))
            painter.setPen(pen)
            painter.drawArc(rect, 0, 360 * 16)
        center = rect.center()
        painter.setPen(style.color("text"))
        font = painter.font()
        font.setPointSize(20)
        font.setBold(True)
        painter.setFont(font)
        value_rect = QRectF(center.x() - 62, center.y() - 30, 124, 34)
        painter.drawText(value_rect, Qt.AlignCenter, str(self._total))
        painter.setPen(style.color("muted"))
        font.setPointSize(9)
        font.setBold(False)
        painter.setFont(font)
        painter.drawText(QRectF(center.x() - 62, center.y() + 4, 124, 20),
                         Qt.AlignCenter, "ед. техники")
        painter.end()


class OverviewTab(QWidget):
    """Информационная панель: карточки, учёт оборудования, диаграмма."""

    #: Запрос открыть форму добавления сущности.
    addRequested = pyqtSignal(str)
    #: Запрос открыть карточку объекта (сущность, ключ).
    openRequested = pyqtSignal(str, str)
    #: Запрос сменить тему («Тёмная» или «Светлая»).
    themeRequested = pyqtSignal(str)
    #: Запрос открыть раздел («computers», «audit»).
    sectionRequested = pyqtSignal(str)

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self._page = 1
        self._filter = ""
        self._sort_column = 0
        self._sort_asc = True
        self._rows: list[dict] = []
        self._page_rows: list[dict] = []
        self._draft_count = 0
        self._status_labels: dict[str, str] = {}
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(18, 14, 18, 18)
        root.setSpacing(12)
        scroll.setWidget(content)

        root.addLayout(self._build_header())
        root.addLayout(self._build_cards())
        root.addWidget(self._build_table_panel())
        root.addLayout(self._build_bottom())
        root.addStretch(1)

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title = QLabel("Обзор инфраструктуры")
        self.title.setObjectName("page_title")
        self.subtitle = QLabel("Сводка IT-активов")
        self.subtitle.setObjectName("page_subtitle")
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        header.addLayout(titles)
        header.addStretch(1)

        # Переключатель темы: солнце (светлая) и луна (тёмная).
        pill = QFrame()
        pill.setObjectName("theme_pill")
        pill.setFixedHeight(32)
        pill_layout = QHBoxLayout(pill)
        pill_layout.setContentsMargins(3, 3, 3, 3)
        pill_layout.setSpacing(2)
        self.sun_button = QPushButton()
        self.sun_button.setObjectName("theme_segment")
        self.sun_button.setCheckable(True)
        self.sun_button.setFixedSize(28, 26)
        self.sun_button.setCursor(Qt.PointingHandCursor)
        self.sun_button.setToolTip("Светлая тема")
        self.sun_button.clicked.connect(
            lambda: self.themeRequested.emit("Светлая")
        )
        self.moon_button = QPushButton()
        self.moon_button.setObjectName("theme_segment")
        self.moon_button.setCheckable(True)
        self.moon_button.setFixedSize(28, 26)
        self.moon_button.setCursor(Qt.PointingHandCursor)
        self.moon_button.setToolTip("Тёмная тема")
        self.moon_button.clicked.connect(lambda: self.themeRequested.emit("Тёмная"))
        pill_layout.addWidget(self.sun_button)
        pill_layout.addWidget(self.moon_button)
        header.addWidget(pill)

        self.add_button = QPushButton("Добавить устройство")
        self.add_button.setObjectName("primary")
        self.add_button.setCursor(Qt.PointingHandCursor)
        menu = QMenu(self.add_button)
        for label, entity in (
            ("Компьютер", "computers"),
            ("Ноутбук", "laptops"),
            ("Принтер", "printers"),
            ("Монитор", "monitors"),
            ("Телефон", "phones"),
            ("Пользователь", "users"),
            ("Рабочее место", "workplaces"),
        ):
            action = menu.addAction(label)
            action.triggered.connect(
                lambda _checked=False, name=entity: self.addRequested.emit(name)
            )
        self.add_button.setMenu(menu)
        header.addWidget(self.add_button)
        return header

    def _build_cards(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(10)
        self._values: dict[str, QLabel] = {}
        self._notes: dict[str, QLabel] = {}
        defs = (
            ("total", "Всего устройств", "computer", "blue"),
            ("active", "В эксплуатации", "check", "green"),
            ("repair", "В ремонте", "maintenance", "orange"),
            ("drafts", "Черновики", "note", "violet"),
        )
        for key, title, icon_name, tone in defs:
            card = QFrame()
            card.setObjectName("stat_card")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(14, 12, 14, 12)
            card_layout.setSpacing(8)
            text_box = QVBoxLayout()
            text_box.setSpacing(2)
            title_label = QLabel(title)
            title_label.setObjectName("stat_title")
            value_label = QLabel("0")
            value_label.setObjectName("stat_value")
            note_label = QLabel("0 за 7 дней")
            note_label.setObjectName("card_note_muted")
            text_box.addWidget(title_label)
            text_box.addWidget(value_label)
            text_box.addWidget(note_label)
            card_layout.addLayout(text_box, 1)

            badge = QFrame()
            badge.setObjectName(f"stat_icon_{tone}")
            badge.setFixedSize(42, 42)
            badge_layout = QHBoxLayout(badge)
            badge_layout.setContentsMargins(0, 0, 0, 0)
            icon_label = QLabel()
            icon_label.setAlignment(Qt.AlignCenter)
            icon_label.setPixmap(icons.icon(icon_name).pixmap(22, 22))
            badge_layout.addWidget(icon_label)
            card_layout.addWidget(badge, 0, Qt.AlignTop)
            layout.addWidget(card, 1)
            self._values[key] = value_label
            self._notes[key] = note_label
        return layout

    def _build_table_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("Учёт оборудования")
        title.setObjectName("section_title")
        head.addWidget(title)
        head.addStretch(1)

        self.filters_button = QPushButton("Фильтры")
        self.filters_button.setObjectName("secondary")
        self.filters_button.setMenu(self._build_filters_menu())
        self.export_button = QPushButton("Экспорт")
        self.export_button.setObjectName("secondary")
        self.export_button.clicked.connect(self.export_csv)
        self.more_button = QPushButton()
        self.more_button.setObjectName("secondary")
        self.more_button.setToolTip("Другие действия")
        self.more_button.setMenu(self._build_more_menu())
        head.addWidget(self.filters_button)
        head.addWidget(self.export_button)
        head.addWidget(self.more_button)
        layout.addLayout(head)

        self.table = QTableWidget(PAGE_SIZE, len(COLUMNS))
        self.table.setObjectName("overview_table")
        self.table.setHorizontalHeaderLabels([header for _key, header in COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setFocusPolicy(Qt.NoFocus)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(48)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(0, Qt.AscendingOrder)
        header.sectionClicked.connect(self._on_header_clicked)
        self.table.setItemDelegateForColumn(4, StatusChipDelegate(self.table))
        self.table.doubleClicked.connect(self._on_row_double_clicked)
        self.table.setFixedHeight(36 + PAGE_SIZE * ROW_HEIGHT + 6)
        layout.addWidget(self.table)

        pager_row = QHBoxLayout()
        self.range_label = QLabel("Показано 0 из 0")
        self.range_label.setObjectName("stat_note")
        pager_row.addWidget(self.range_label)
        pager_row.addStretch(1)
        self.pager_box = QHBoxLayout()
        self.pager_box.setSpacing(4)
        pager_row.addLayout(self.pager_box)
        layout.addLayout(pager_row)
        return panel

    def _build_bottom(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(12)

        # Распределение техники: диаграмма и легенда.
        left = QFrame()
        left.setObjectName("panel")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 10, 14, 12)
        left_layout.setSpacing(8)
        left_title = QLabel("Распределение техники")
        left_title.setObjectName("section_title")
        left_layout.addWidget(left_title)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.donut = DonutChart()
        body.addWidget(self.donut, 0, Qt.AlignVCenter)
        self.legend_box = QVBoxLayout()
        self.legend_box.setSpacing(6)
        body.addLayout(self.legend_box, 1)
        left_layout.addLayout(body)
        self.all_categories_button = QPushButton("Все категории")
        self.all_categories_button.setObjectName("secondary")
        self.all_categories_button.setCursor(Qt.PointingHandCursor)
        self.all_categories_button.setSizePolicy(QSizePolicy.Expanding,
                                                 QSizePolicy.Fixed)
        self.all_categories_button.clicked.connect(
            lambda: self.sectionRequested.emit("computers")
        )
        left_layout.addWidget(self.all_categories_button)
        layout.addWidget(left, 1)

        # Последние изменения журнала.
        right = QFrame()
        right.setObjectName("panel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(14, 10, 14, 12)
        right_layout.setSpacing(6)
        changes_head = QHBoxLayout()
        right_title = QLabel("Последние изменения")
        right_title.setObjectName("section_title")
        changes_head.addWidget(right_title)
        changes_head.addStretch(1)
        self.all_changes_button = QPushButton("Все изменения →")
        self.all_changes_button.setObjectName("link_button")
        self.all_changes_button.setCursor(Qt.PointingHandCursor)
        self.all_changes_button.clicked.connect(
            lambda: self.sectionRequested.emit("audit")
        )
        changes_head.addWidget(self.all_changes_button)
        right_layout.addLayout(changes_head)
        self.changes_box = QVBoxLayout()
        self.changes_box.setSpacing(4)
        right_layout.addLayout(self.changes_box)
        right_layout.addStretch(1)
        layout.addWidget(right, 1)
        return layout

    def _build_filters_menu(self) -> QMenu:
        menu = QMenu(self)
        for label, value in (
            ("Все устройства", ""),
            ("В эксплуатации", "active"),
            ("На складе", "storage"),
            ("В ремонте", "repair"),
        ):
            action = menu.addAction(label)
            action.triggered.connect(
                lambda _checked=False, name=value: self._set_filter(name)
            )
        menu.addSeparator()
        open_list = menu.addAction("Открыть раздел «Компьютеры»")
        open_list.triggered.connect(lambda: self.sectionRequested.emit("computers"))
        return menu

    def _build_more_menu(self) -> QMenu:
        menu = QMenu(self)
        refresh = menu.addAction("Обновить")
        refresh.triggered.connect(self.refresh)
        open_computers = menu.addAction("Открыть список «Компьютеры»")
        open_computers.triggered.connect(
            lambda: self.sectionRequested.emit("computers")
        )
        open_audit = menu.addAction("Открыть журнал изменений")
        open_audit.triggered.connect(lambda: self.sectionRequested.emit("audit"))
        return menu

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def set_theme(self, theme: str) -> None:
        """Отмечает активную тему в переключателе и перерисовывает значки."""
        dark = str(theme) != "Светлая"
        self.moon_button.setChecked(dark)
        self.sun_button.setChecked(not dark)
        self.refresh()

    def refresh(self) -> None:
        """Перечитывает показатели, таблицу, диаграмму и журнал."""
        try:
            self._load_statuses()
            self._load_rows()
            self._render_cards()
            self._render_table()
            self._render_distribution()
            self._render_changes()
            self._render_icons()
        except Exception:  # noqa: BLE001 - обзор не должен ронять окно
            self.subtitle.setText("Сводка IT-активов (данные временно недоступны)")

    def _render_icons(self) -> None:
        """Ставит значки кнопкам и переключателю под текущую тему."""
        tokens = style.tokens()
        self.add_button.setIcon(icons.icon("plus", color=tokens["accent_text"]))
        self.sun_button.setIcon(icons.icon("sun"))
        self.moon_button.setIcon(icons.icon("moon"))
        self.filters_button.setIcon(icons.icon("filter"))
        self.export_button.setIcon(icons.icon("download"))
        self.more_button.setIcon(icons.icon("dots"))
        self.all_categories_button.setIcon(icons.icon("chevron_right"))

    def _load_statuses(self) -> None:
        rows = self.services.database.query(
            "SELECT code, label FROM statuses WHERE deleted = 0"
        )
        self._status_labels = {
            str(row["code"]): str(row["label"]) for row in rows
        }

    def _load_rows(self) -> None:
        self._rows = [dict(row) for row in self.services.database.query(
            "SELECT d.device_type, d.inventory_no,"
            " COALESCE(NULLIF(d.model, ''), NULLIF(d.name, ''), '') AS device,"
            " COALESCE(d.owner, '') AS owner,"
            " COALESCE((SELECT wc.value_text"
            "   FROM workplace_equipment_data we"
            "   JOIN workplaces_data wd ON wd.workplace_id = we.workplace_id"
            "     AND wd.valid_to IS NULL"
            "   JOIN attr_workplace_code wc ON wc.id = wd.code_attr_id"
            "   WHERE we.device_id = d.device_id AND we.valid_to IS NULL"
            "   LIMIT 1), '') AS workplace,"
            " d.status, COALESCE(d.is_draft, 0) AS is_draft,"
            " COALESCE((SELECT MAX(a.changed_at) FROM audit_log a"
            "   WHERE a.business_key = d.inventory_no), d.valid_from)"
            "   AS changed_at"
            " FROM devices d WHERE d.valid_to IS NULL"
            " AND COALESCE(d.is_draft, 0) = 0"
        )]
        # Черновики хранятся отдельно: в таблице и счётчиках их нет.
        self._draft_count = int(self.services.database.scalar(
            "SELECT COUNT(*) FROM devices"
            " WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 1",
            default=0,
        ) or 0)
        for row in self._rows:
            raw = str(row.get("status") or "")
            row["status_label"] = STATUS_OVERVIEW.get(
                raw, self._status_labels.get(raw, raw)
            )

    def _delta(self, kind: str) -> int:
        """Реальное изменение показателя за 7 дней по версиям техники."""
        db = self.services.database
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=7)
        ).strftime(ISO_FORMAT)
        non_draft = (
            " AND device_id IN (SELECT device_id FROM devices"
            " WHERE valid_to IS NULL AND IFNULL(is_draft, 0) = 0)"
        )
        if kind == "total":
            created = int(db.scalar(
                "SELECT COUNT(*) FROM (SELECT device_id,"
                " MIN(valid_from) AS first_at FROM devices_data"
                " WHERE 1 = 1" + non_draft +
                " GROUP BY device_id) WHERE first_at >= ?",
                (cutoff,), default=0,
            ))
            removed = int(db.scalar(
                "SELECT COUNT(*) FROM (SELECT device_id, MAX(row_id) AS rid"
                " FROM devices_data WHERE 1 = 1" + non_draft +
                " GROUP BY device_id) x"
                " JOIN devices_data d ON d.row_id = x.rid"
                " WHERE d.valid_to IS NOT NULL AND d.valid_to >= ?",
                (cutoff,), default=0,
            ))
            return created - removed

        def change(condition: str, params: tuple) -> int:
            scope_sql = "" if kind == "drafts" else non_draft
            entered = int(db.scalar(
                "SELECT COUNT(*) FROM devices_data"
                " WHERE valid_from >= ? AND " + condition + scope_sql,
                (cutoff, *params), default=0,
            ))
            left = int(db.scalar(
                "SELECT COUNT(*) FROM devices_data"
                " WHERE valid_to IS NOT NULL AND valid_to >= ? AND "
                + condition + scope_sql,
                (cutoff, *params), default=0,
            ))
            return entered - left

        if kind == "active":
            return change("status = ?", ("active",))
        if kind == "repair":
            return change("status = ?", ("repair",))
        return change("is_draft = 1", ())

    def _render_cards(self) -> None:
        total = len(self._rows)
        active = sum(1 for row in self._rows if row.get("status") == "active")
        repair = sum(1 for row in self._rows if row.get("status") == "repair")
        drafts = self._draft_count
        values = {
            "total": total,
            "active": active,
            "repair": repair,
            "drafts": drafts,
        }
        for key, value in values.items():
            self._values[key].setText(str(value))
            delta = self._delta(key)
            label = self._notes[key]
            label.setText(_delta_text(delta))
            label.setObjectName(
                "card_note_ok" if delta > 0
                else "card_note_warn" if delta < 0
                else "card_note_muted"
            )
            label.style().unpolish(label)
            label.style().polish(label)

    # ------------------------------------------------------------------ #
    #  Таблица оборудования
    # ------------------------------------------------------------------ #
    def _set_filter(self, value: str) -> None:
        self._filter = value
        self._page = 1
        self._render_table()

    def _filtered_rows(self) -> list[dict]:
        rows = self._rows
        if self._filter == "draft":
            rows = [row for row in rows if int(row.get("is_draft") or 0)]
        elif self._filter:
            rows = [row for row in rows if str(row.get("status")) == self._filter]
        key = COLUMNS[self._sort_column][0]
        return sorted(
            rows,
            key=lambda row: str(row.get(key) or "").lower(),
            reverse=not self._sort_asc,
        )

    def _render_table(self) -> None:
        rows = self._filtered_rows()
        total = len(rows)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        self._page = min(max(1, self._page), pages)
        start = (self._page - 1) * PAGE_SIZE
        page_rows = rows[start:start + PAGE_SIZE]
        self._page_rows = page_rows

        self.table.setRowCount(len(page_rows))
        for row_index, row in enumerate(page_rows):
            self._fill_row(row_index, row)

        if total == 0:
            self.range_label.setText("Записей нет")
        else:
            self.range_label.setText(
                f"Показано {start + 1}–{start + len(page_rows)} из {total}"
            )
        self._render_pager(pages)

    def _fill_row(self, row_index: int, row: dict) -> None:
        values = (
            str(row.get("inventory_no") or ""),
            str(row.get("device") or "—"),
            str(row.get("owner") or "—"),
            str(row.get("workplace") or "—"),
            str(row.get("status_label") or ""),
            short_time(str(row.get("changed_at") or "")),
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 4:
                raw = str(row.get("status") or "")
                item.setData(Qt.UserRole, raw)
                item.setToolTip(value)
            elif column == 1:
                kind = str(row.get("device_type") or "")
                name = "computer" if kind in ("pc", "laptop", "monitor") else "device"
                item.setIcon(icons.icon(name))
            if column in (0, 5):
                item.setToolTip(value)
            self.table.setItem(row_index, column, item)

    def _render_pager(self, pages: int) -> None:
        while self.pager_box.count():
            item = self.pager_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        prev = QPushButton()
        prev.setObjectName("pager")
        prev.setIcon(icons.icon("chevron_left"))
        prev.setEnabled(self._page > 1)
        prev.setToolTip("Предыдущая страница")
        prev.clicked.connect(lambda: self._go_page(self._page - 1))
        self.pager_box.addWidget(prev)
        for number in self._page_numbers(self._page, pages):
            if number is None:
                dots = QLabel("…")
                dots.setObjectName("stat_note")
                self.pager_box.addWidget(dots)
                continue
            button = QPushButton(str(number))
            button.setObjectName(
                "pager_current" if number == self._page else "pager"
            )
            button.clicked.connect(
                lambda _checked=False, value=number: self._go_page(value)
            )
            self.pager_box.addWidget(button)
        nxt = QPushButton()
        nxt.setObjectName("pager")
        nxt.setIcon(icons.icon("chevron_right"))
        nxt.setEnabled(self._page < pages)
        nxt.setToolTip("Следующая страница")
        nxt.clicked.connect(lambda: self._go_page(self._page + 1))
        self.pager_box.addWidget(nxt)

    @staticmethod
    def _page_numbers(current: int, total: int) -> list[int | None]:
        """Номера страниц для пейджера: края, текущая и соседние."""
        if total <= 7:
            return list(range(1, total + 1))
        pages = sorted({1, total, current - 1, current, current + 1})
        pages = [page for page in pages if 1 <= page <= total]
        result: list[int | None] = []
        previous = 0
        for page in pages:
            if previous and page - previous > 1:
                result.append(None)
            result.append(page)
            previous = page
        return result

    def _go_page(self, page: int) -> None:
        self._page = page
        self._render_table()

    def _on_header_clicked(self, column: int) -> None:
        if column == self._sort_column:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_column = column
            self._sort_asc = True
        order = Qt.AscendingOrder if self._sort_asc else Qt.DescendingOrder
        self.table.horizontalHeader().setSortIndicator(column, order)
        self._page = 1
        self._render_table()

    def _on_row_double_clicked(self, index) -> None:
        row_index = index.row()
        if not (0 <= row_index < len(self._page_rows)):
            return
        row = self._page_rows[row_index]
        entity = ENTITY_BY_TYPE.get(str(row.get("device_type") or ""), "computers")
        key = str(row.get("inventory_no") or "")
        if key:
            self.openRequested.emit(entity, key)

    def export_csv(self) -> None:
        """Выгружает список оборудования обзора в CSV (с учётом фильтра)."""
        rows = self._filtered_rows()
        config = self.config
        folder = Path(config.export_dir) if config is not None else app_dir() / "exports"
        path = folder / default_name("overview_devices", "csv")
        delimiter = config.csv_delimiter if config is not None else ";"
        encoding = config.csv_encoding if config is not None else "utf-8-sig"
        columns = [
            ("inventory_no", "Инв. номер"),
            ("device_type", "Вид техники"),
            ("device", "Устройство"),
            ("owner", "Ответственный"),
            ("workplace", "Рабочее место"),
            ("status", "Статус"),
            ("changed_at", "Последнее изменение"),
        ]
        prepared = []
        for row in rows:
            item = dict(row)
            item["device_type"] = TYPE_LABELS.get(
                str(row.get("device_type") or ""), str(row.get("device_type") or "")
            )
            item["status"] = str(row.get("status_label") or "")
            item["changed_at"] = short_time(str(row.get("changed_at") or ""))
            prepared.append(item)
        try:
            count = export_csv(path, columns, prepared, delimiter, encoding)
        except OSError as exc:
            QMessageBox.warning(self, "Экспорт", f"Не удалось записать файл:\n{exc}")
            return
        QMessageBox.information(
            self, "Экспорт", f"Сохранено строк: {count}\n{path}"
        )

    # ------------------------------------------------------------------ #
    #  Диаграмма
    # ------------------------------------------------------------------ #
    def _render_distribution(self) -> None:
        total = len(self._rows)
        counts: dict[str, int] = {}
        for row in self._rows:
            kind = str(row.get("device_type") or "")
            counts[kind] = counts.get(kind, 0) + 1
        accent = style.color("accent").name()
        palette = (
            accent,
            "#3B82F6",
            style.color("warn").name(),
            style.tokens()["violet"],
            "#64748B",
        )
        groups: list[tuple[str, int]] = [
            (label, counts.get(code, 0)) for code, label in CHART_GROUPS
        ]
        others = total - sum(count for _label, count in groups)
        groups.append(("Прочее", max(0, others)))
        items = [
            (label, count, QColor(palette[index]))
            for index, (label, count) in enumerate(groups)
        ]
        self.donut.set_data(items, total)

        while self.legend_box.count():
            item = self.legend_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                while item.layout().count():
                    child = item.layout().takeAt(0)
                    if child.widget() is not None:
                        child.widget().deleteLater()
        if total == 0:
            empty = QLabel("Данных пока нет.")
            empty.setObjectName("stat_note")
            self.legend_box.addWidget(empty)
            return
        for label, count, color in items:
            row_layout = QHBoxLayout()
            row_layout.setSpacing(8)
            row_layout.addWidget(CircleDot(color))
            name = QLabel(label)
            row_layout.addWidget(name)
            row_layout.addStretch(1)
            share = round(count * 100 / total) if total else 0
            value = QLabel(f"{count} ({share}%)")
            value.setObjectName("stat_note")
            row_layout.addWidget(value)
            holder = QWidget()
            holder.setLayout(row_layout)
            row_layout.setContentsMargins(0, 0, 0, 0)
            self.legend_box.addWidget(holder)

    # ------------------------------------------------------------------ #
    #  Последние изменения
    # ------------------------------------------------------------------ #
    def _change_title(self, row: dict, details: dict) -> tuple[str, str, str]:
        """Текст, значок и тон для строки журнала."""
        table = str(row.get("table_name") or "")
        action = str(row.get("action") or "")
        fields = list(details.keys()) if isinstance(details, dict) else []
        # Черновик мог быть создан или обновлён: подпись важнее действия.
        if "is_draft" in fields:
            value = details.get("is_draft")
            new = (
                value[1]
                if isinstance(value, (list, tuple)) and len(value) > 1
                else value
            )
            if str(new) in ("1", "True", "true"):
                return "Сохранён черновик", "note", "blue"
            if action != "CREATE":
                return "Запись сохранена", "note", "green"
        if action == "CREATE":
            if table in ("devices", "devices_data"):
                return "Добавлено устройство", "computer", "green"
            if table in ("workplaces", "workplaces_data"):
                return "Добавлено рабочее место", "workplace", "green"
            if table in ("users", "users_data"):
                return "Добавлен пользователь", "user", "green"
            return "Создано", "plus", "blue"
        if action == "DELETE":
            return "Удалено", "edit", "orange"
        for field in fields:
            if field == "status":
                return "Изменён статус", "edit", "orange"
            if field in FIELD_ACTIONS:
                title = FIELD_ACTIONS[field]
                icon_name = "user" if "ответствен" in title else "edit"
                return title, icon_name, "green"
        if fields:
            return "Изменено", "edit", "orange"
        return "Изменено", "edit", "blue"

    def _render_changes(self) -> None:
        while self.changes_box.count():
            item = self.changes_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        rows = self.services.database.query(
            "SELECT changed_at, changed_by, table_name, business_key, action,"
            " details FROM audit_log ORDER BY id DESC LIMIT 5"
        )
        if not rows:
            empty = QLabel("Изменений пока нет.")
            empty.setObjectName("stat_note")
            self.changes_box.addWidget(empty)
            return
        tone_colors = {
            "blue": style.color("accent").name(),
            "green": style.color("ok").name(),
            "orange": style.color("warn").name(),
            "violet": style.tokens()["violet"],
        }
        kind_by_inv = {
            str(r.get("inventory_no") or ""): str(r.get("device_type") or "")
            for r in self._rows
        }
        for row in rows:
            item = dict(row)
            details: dict = {}
            if item.get("details"):
                try:
                    parsed = json.loads(str(item["details"]))
                    if isinstance(parsed, dict):
                        details = parsed
                except ValueError:
                    details = {}
            title_text, icon_name, tone = self._change_title(item, details)
            key = str(item.get("business_key") or "")
            table = str(item.get("table_name") or "")
            obj_label = TABLE_LABELS.get(table, table)
            if table in ("devices", "devices_data"):
                obj_label = CHANGE_SECTIONS.get(
                    kind_by_inv.get(key, ""), "Оборудование"
                )
                if title_text == "Сохранён черновик":
                    obj_label = "Черновики"

            frame = ClickableFrame()
            frame.setCursor(Qt.PointingHandCursor)
            frame.setToolTip("Открыть журнал изменений")
            frame.clicked.connect(lambda: self.sectionRequested.emit("audit"))
            row_layout = QHBoxLayout(frame)
            row_layout.setContentsMargins(0, 2, 0, 2)
            row_layout.setSpacing(8)

            badge = QFrame()
            badge.setObjectName(f"change_icon_{tone}")
            badge.setFixedSize(30, 30)
            badge_layout = QHBoxLayout(badge)
            badge_layout.setContentsMargins(0, 0, 0, 0)
            badge_label = QLabel()
            badge_label.setAlignment(Qt.AlignCenter)
            badge_label.setPixmap(
                icons.icon(icon_name, color=tone_colors[tone]).pixmap(16, 16)
            )
            badge_layout.addWidget(badge_label)
            row_layout.addWidget(badge)

            texts = QVBoxLayout()
            texts.setSpacing(0)
            title = QLabel(f"{title_text} — {key}" if key else title_text)
            title.setToolTip(f"{item.get('changed_by') or ''}")
            subtitle = QLabel(obj_label)
            subtitle.setObjectName("stat_note")
            texts.addWidget(title)
            texts.addWidget(subtitle)
            row_layout.addLayout(texts, 1)

            when = QLabel(short_time(str(item.get("changed_at") or "")))
            when.setObjectName("stat_note")
            row_layout.addWidget(when)
            self.changes_box.addWidget(frame)

    def showEvent(self, event) -> None:  # noqa: N802 - имя из Qt
        super().showEvent(event)
        self.refresh()
