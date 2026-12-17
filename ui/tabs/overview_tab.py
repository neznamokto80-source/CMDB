"""Стартовая страница «Обзор».

Показывает реальные данные из существующих сервисов и репозиториев:
карточки статистики, распределение оборудования по типам и статусам,
таблицу учёта оборудования с фильтрами, пейджером, сортировкой и
экспортом, кольцевую диаграмму по типам техники, последние изменения,
последние действия пользователей и быстрые действия.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PyQt5.QtCore import QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from repositories.auth_events import EVENT_LABELS
from ui import style
from ui.design import icons, theme, tokens
from ui.design.widgets import (
    ActionButton,
    Badge,
    Card,
    EmptyState,
    IconButton,
    KpiCard,
    PageHeader,
    SectionHeader,
)
from ui.widgets.status_delegate import StatusChipDelegate
from utils.diff import describe_action
from utils.export import default_name, export_csv
from utils.fields import ENTITY_LABELS
from utils.paths import app_dir
from utils.timeutil import ISO_FORMAT, parse_iso, to_local_text
from utils.validators import STATUS_LABELS

logger = logging.getLogger(__name__)

#: Порядок статусов техники в сводке.
STATUS_ORDER = ("active", "storage", "repair", "written_off")

#: Типы техники: сущность, подпись, иконка, сервис.
EQUIPMENT_TYPES = (
    ("computers", "Компьютеры", "monitor"),
    ("laptops", "Ноутбуки", "laptop"),
    ("printers", "Принтеры", "printer"),
    ("monitors", "Мониторы", "monitor"),
    ("phones", "Телефоны", "phone"),
)

#: Таблицы журнала, которые открываются в карточку записи.
OPENABLE_TABLES = {
    "workplaces",
    "users",
    "computers",
    "laptops",
    "printers",
    "monitors",
    "phones",
    "links",
    "placements",
    "assignments",
    "workplace_equipment",
    "user_equipment",
}

# ------------------------------------------------------------------ #
#  Константы расширенного обзора (таблица устройств, фильтры, пончик)
# ------------------------------------------------------------------ #
PAGE_SIZE = 6
ROW_HEIGHT = 34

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
CHART_GROUPS = (
    ("pc", "ПК"),
    ("laptop", "Ноутбуки"),
    ("monitor", "Мониторы"),
    ("printer", "Принтеры"),
)
STATUS_OVERVIEW = {"active": "В эксплуатации"}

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
}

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
            pen.setColor(theme.color("surface2"))
            painter.setPen(pen)
            painter.drawArc(rect, 0, 360 * 16)
        center = rect.center()
        painter.setPen(theme.color("text"))
        font = painter.font()
        font.setPointSize(20)
        font.setBold(True)
        painter.setFont(font)
        value_rect = QRectF(center.x() - 62, center.y() - 30, 124, 34)
        painter.drawText(value_rect, Qt.AlignCenter, str(self._total))
        painter.setPen(theme.color("text_muted"))
        font.setPointSize(9)
        font.setBold(False)
        painter.setFont(font)
        painter.drawText(
            QRectF(center.x() - 62, center.y() + 4, 124, 20),
            Qt.AlignCenter,
            "ед. техники",
        )
        painter.end()


class DistributionRow(QWidget):
    """Строка распределения: иконка/бейдж, подпись, число и полоса доли."""

    def __init__(self, title: str, icon_name: str = "", status: str = "",
                 badge: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("stat_row")
        self.icon_name = icon_name
        self._icon_label: QLabel | None = None
        self._badge: Badge | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        if badge:
            self._badge = Badge(title, status=status, parent=self)
            layout.addWidget(self._badge)
        else:
            self._icon_label = QLabel(self)
            self._icon_label.setObjectName("stat_icon")
            self._icon_label.setFixedWidth(22)
            layout.addWidget(self._icon_label)
            self._title_label = QLabel(title, self)
            self._title_label.setObjectName("stat_label")
            self._title_label.setMinimumWidth(110)
            layout.addWidget(self._title_label)

        self.count_label = QLabel("0", self)
        self.count_label.setObjectName("stat_count")
        self.count_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.count_label.setMinimumWidth(36)
        layout.addWidget(self.count_label)

        self.bar = QProgressBar(self)
        self.bar.setObjectName("stat_bar")
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setProperty("status", status)
        self.bar.setFixedHeight(8)
        self.bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout.addWidget(self.bar, 1)
        self.refresh_theme()

    def set_count(self, count: int, total: int) -> None:
        """Показывает число и долю от общего количества."""
        self.count_label.setText(str(int(count)))
        maximum = max(1, int(total))
        self.bar.setRange(0, maximum)
        self.bar.setValue(max(0, min(int(count), maximum)))
        theme.repolish(self.bar)

    def refresh_theme(self) -> None:
        """Обновляет иконку строки при смене темы."""
        if self._icon_label is not None and self.icon_name:
            self._icon_label.setPixmap(icons.icon_pixmap(self.icon_name, 18))


class OverviewTab(QWidget):
    """Информационная панель «Обзор»."""

    #: Открыть карточку объекта: (сущность, ключ).
    openRequested = pyqtSignal(str, str)
    #: Быстрое действие: код действия (add_computer, add_workplace…).
    quickActionRequested = pyqtSignal(str)
    #: Открыть раздел по имени (совместимость с обзором 3.12).
    sectionRequested = pyqtSignal(str)

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.kpi_cards: dict[str, KpiCard] = {}
        self.type_rows: dict[str, DistributionRow] = {}
        self.status_rows: dict[str, DistributionRow] = {}
        self.quick_buttons: dict[str, QPushButton] = {}
        self._kpi_columns = 0
        # Состояние расширенного обзора (таблица устройств).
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
        outer.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setObjectName("overview_scroll")
        outer.addWidget(self.scroll)

        self.page = QWidget()
        self.page.setObjectName("overview_page")
        self.scroll.setWidget(self.page)
        root = QVBoxLayout(self.page)
        root.setContentsMargins(20, 18, 20, 20)
        root.setSpacing(16)

        # Заголовок страницы.
        self.header = PageHeader(
            "Обзор", "Сводка по оборудованию, рабочим местам и пользователям"
        )
        self.refresh_button = IconButton(
            "refresh-cw", "Обновить сводку", self.header
        )
        self.refresh_button.clicked.connect(self.refresh)
        self.header.add_action(self.refresh_button)
        root.addWidget(self.header)

        # Карточки статистики (сетка перестраивается по ширине окна).
        self.kpi_grid = QGridLayout()
        self.kpi_grid.setContentsMargins(0, 0, 0, 0)
        self.kpi_grid.setHorizontalSpacing(12)
        self.kpi_grid.setVerticalSpacing(12)
        kpi_specs = (
            ("equipment_total", "Всего оборудования", "boxes",
             "ПК, ноутбуки, принтеры, мониторы, телефоны"),
            ("active", "В эксплуатации", "check", "Статус «В эксплуатации»"),
            ("stock", "На складе", "archive", "Статус «На складе»"),
            ("repair", "В ремонте", "wrench", "Статус «В ремонте»"),
            ("workplaces", "Рабочие места", "armchair", ""),
            ("users", "Пользователи", "users", ""),
        )
        for key, title, icon_name, hint in kpi_specs:
            card = KpiCard(title, "0", icon_name, hint, self.page)
            self.kpi_cards[key] = card
        root.addLayout(self.kpi_grid)

        # Распределение по типам и статусам.
        self.distribution_grid = QGridLayout()
        self.distribution_grid.setContentsMargins(0, 0, 0, 0)
        self.distribution_grid.setHorizontalSpacing(12)
        self.distribution_grid.setVerticalSpacing(12)
        root.addLayout(self.distribution_grid)

        types_card = Card(self.page)
        types_layout = QVBoxLayout(types_card)
        types_layout.setContentsMargins(16, 14, 16, 16)
        types_layout.setSpacing(10)
        types_layout.addWidget(SectionHeader("Распределение оборудования по типам", types_card))
        self.types_empty = EmptyState("Оборудования пока нет", types_card)
        types_layout.addWidget(self.types_empty)
        for entity, title, icon_name in EQUIPMENT_TYPES:
            row = DistributionRow(title, icon_name=icon_name, parent=types_card)
            self.type_rows[entity] = row
            types_layout.addWidget(row)
        types_layout.addStretch(1)
        self.distribution_grid.addWidget(types_card, 0, 0)

        statuses_card = Card(self.page)
        statuses_layout = QVBoxLayout(statuses_card)
        statuses_layout.setContentsMargins(16, 14, 16, 16)
        statuses_layout.setSpacing(10)
        statuses_layout.addWidget(SectionHeader("Распределение оборудования по статусам", statuses_card))
        self.status_rows_layout = QVBoxLayout()
        self.status_rows_layout.setContentsMargins(0, 0, 0, 0)
        self.status_rows_layout.setSpacing(10)
        statuses_layout.addLayout(self.status_rows_layout)
        self.statuses_empty = EmptyState("Нет данных о статусах", statuses_card)
        statuses_layout.addWidget(self.statuses_empty)
        statuses_layout.addStretch(1)
        self.distribution_grid.addWidget(statuses_card, 0, 1)
        self.distribution_grid.setColumnStretch(0, 1)
        self.distribution_grid.setColumnStretch(1, 1)

        # Таблица учёта оборудования (расширенный обзор 3.12).
        root.addWidget(self._build_table_panel())

        # Кольцевая диаграмма по типам техники.
        root.addWidget(self._build_donut_panel())

        # Последние изменения и последние действия пользователей.
        activity_grid = QGridLayout()
        activity_grid.setContentsMargins(0, 0, 0, 0)
        activity_grid.setHorizontalSpacing(12)
        activity_grid.setVerticalSpacing(12)
        root.addLayout(activity_grid)

        changes_card = Card(self.page)
        changes_layout = QVBoxLayout(changes_card)
        changes_layout.setContentsMargins(16, 14, 16, 16)
        changes_layout.setSpacing(10)
        changes_layout.addWidget(SectionHeader("Последние изменения", changes_card))
        self.changes_table = self._make_table(
            ["Когда", "Объект", "Ключ", "Действие", "Кто"], changes_card
        )
        self.changes_table.doubleClicked.connect(self._open_change_row)
        changes_layout.addWidget(self.changes_table)
        self.changes_empty = EmptyState("Изменений пока нет", changes_card)
        self.changes_empty.setVisible(False)
        changes_layout.addWidget(self.changes_empty)
        activity_grid.addWidget(changes_card, 0, 0)

        actions_card = Card(self.page)
        actions_layout = QVBoxLayout(actions_card)
        actions_layout.setContentsMargins(16, 14, 16, 16)
        actions_layout.setSpacing(10)
        actions_layout.addWidget(SectionHeader("Последние действия пользователей", actions_card))
        self.actions_table = self._make_table(
            ["Когда", "Кто", "Действие", "Объект"], actions_card
        )
        actions_layout.addWidget(self.actions_table)
        self.actions_empty = EmptyState("Действий пользователей пока нет", actions_card)
        self.actions_empty.setVisible(False)
        actions_layout.addWidget(self.actions_empty)
        activity_grid.addWidget(actions_card, 0, 1)
        activity_grid.setColumnStretch(0, 1)
        activity_grid.setColumnStretch(1, 1)

        # Быстрые действия.
        quick_card = Card(self.page)
        quick_layout = QVBoxLayout(quick_card)
        quick_layout.setContentsMargins(16, 14, 16, 16)
        quick_layout.setSpacing(10)
        quick_layout.addWidget(SectionHeader("Быстрые действия", quick_card))
        self.quick_layout = QHBoxLayout()
        self.quick_layout.setContentsMargins(0, 0, 0, 0)
        self.quick_layout.setSpacing(8)
        quick_layout.addLayout(self.quick_layout)

        quick_specs = (
            ("add_computer", "Добавить компьютер", "monitor"),
            ("add_laptop", "Добавить ноутбук", "laptop"),
            ("add_equipment", "Добавить оборудование", "printer"),
            ("add_user", "Добавить пользователя", "users"),
            ("add_workplace", "Добавить рабочее место", "armchair"),
        )
        for code, title, icon_name in quick_specs:
            button = ActionButton(title, "quick_action", icon_name, quick_card)
            button.setObjectName("quick_action")
            button.setCursor(Qt.PointingHandCursor)
            if code == "add_equipment":
                menu = QMenu(button)
                for sub_code, sub_title in (
                    ("add_printer", "Принтер"),
                    ("add_monitor", "Монитор"),
                    ("add_phone", "Телефон"),
                ):
                    action = menu.addAction(sub_title)
                    action.setData(sub_code)
                    action.triggered.connect(
                        lambda _checked=False, value=sub_code: self.quickActionRequested.emit(value)
                    )
                button.setMenu(menu)
            else:
                button.clicked.connect(
                    lambda _checked=False, value=code: self.quickActionRequested.emit(value)
                )
            self.quick_buttons[code] = button
            self.quick_layout.addWidget(button)
        self.quick_layout.addStretch(1)
        root.addWidget(quick_card)
        root.addStretch(1)

        self._update_layout(self.width())

    def _make_table(self, headers: list[str], parent: QWidget) -> QTableWidget:
        table = QTableWidget(0, len(headers), parent)
        table.setObjectName("overview_table")
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table.setMinimumHeight(210)
        return table

    # ------------------------------------------------------------------ #
    #  Расширенный обзор: таблица устройств
    # ------------------------------------------------------------------ #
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
        self.more_button = QPushButton("Ещё")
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

    def _build_donut_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(8)
        title = QLabel("Распределение техники")
        title.setObjectName("section_title")
        layout.addWidget(title)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.donut = DonutChart()
        body.addWidget(self.donut, 0, Qt.AlignVCenter)
        self.legend_box = QVBoxLayout()
        self.legend_box.setSpacing(6)
        body.addLayout(self.legend_box, 1)
        layout.addLayout(body)
        self.all_categories_button = QPushButton("Все категории")
        self.all_categories_button.setObjectName("secondary")
        self.all_categories_button.setCursor(Qt.PointingHandCursor)
        self.all_categories_button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.all_categories_button.setIcon(icons.get_icon("chevron-right"))
        self.all_categories_button.clicked.connect(
            lambda: self.sectionRequested.emit("computers")
        )
        layout.addWidget(self.all_categories_button)
        return panel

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
    #  Адаптация под ширину окна
    # ------------------------------------------------------------------ #
    def _column_count(self, width: int) -> int:
        if width >= 1500:
            return 6
        if width >= 720:
            return 3
        return 2

    def _update_layout(self, width: int) -> None:
        columns = self._column_count(int(width))
        if columns == self._kpi_columns:
            return
        self._kpi_columns = columns
        cards = list(self.kpi_cards.values())
        for card in cards:
            self.kpi_grid.removeWidget(card)
        for index, card in enumerate(cards):
            self.kpi_grid.addWidget(card, index // columns, index % columns)
        for column in range(6):
            self.kpi_grid.setColumnStretch(column, 1 if column < columns else 0)

    def resizeEvent(self, event):  # noqa: N802 - имя из Qt
        super().resizeEvent(event)
        self._update_layout(event.size().width())

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает сводку, таблицу и диаграмму."""
        try:
            self._load_statuses()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Обзор: не удалось прочитать статусы: %s", exc)
        try:
            self._load_rows()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Обзор: не удалось прочитать устройства: %s", exc)

        stats: dict = {}
        try:
            stats = self.services.database.stats() if hasattr(self.services.database, "stats") else {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Обзор: не удалось прочитать статистику: %s", exc)

        type_counts: dict[str, int] = {}
        status_counts: Counter = Counter()
        equipment_total = 0
        for entity, _title, _icon in EQUIPMENT_TYPES:
            try:
                rows = self.services.entity_service(entity).list_current()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Обзор: не удалось прочитать %s: %s", entity, exc)
                rows = []
            type_counts[entity] = len(rows)
            equipment_total += len(rows)
            for row in rows:
                code = str(row.get("status") or "").strip()
                if code:
                    status_counts[code] += 1

        workplaces = int(stats.get("workplaces", 0) or 0) if isinstance(stats, dict) else 0
        users = int(stats.get("users", 0) or 0) if isinstance(stats, dict) else 0

        self.kpi_cards["equipment_total"].set_value(equipment_total)
        self.kpi_cards["active"].set_value(status_counts.get("active", 0))
        self.kpi_cards["stock"].set_value(
            status_counts.get("storage", 0) + status_counts.get("stock", 0)
        )
        self.kpi_cards["repair"].set_value(status_counts.get("repair", 0))
        self.kpi_cards["workplaces"].set_value(workplaces)
        self.kpi_cards["users"].set_value(users)

        for entity, row in self.type_rows.items():
            row.set_count(type_counts.get(entity, 0), equipment_total)
        self.types_empty.setVisible(equipment_total == 0)

        self._fill_statuses(status_counts, equipment_total)
        self._fill_changes()
        self._fill_user_actions()

        try:
            self._render_table()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Обзор: не удалось отрисовать таблицу: %s", exc)
        try:
            self._render_donut()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Обзор: не удалось отрисовать диаграмму: %s", exc)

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

    def _fill_statuses(self, counts: Counter, total: int) -> None:
        """Создаёт или обновляет строки распределения по статусам."""
        codes = [code for code in STATUS_ORDER if code in STATUS_LABELS or code in counts]
        for code in sorted(counts):
            if code not in codes and code != "deleted":
                codes.append(code)
        for code in list(self.status_rows):
            if code not in codes:
                row = self.status_rows.pop(code)
                self.status_rows_layout.removeWidget(row)
                row.deleteLater()
        for code in codes:
            row = self.status_rows.get(code)
            if row is None:
                label = STATUS_LABELS.get(code, code)
                row = DistributionRow(
                    label, status=code, badge=True, parent=self
                )
                self.status_rows[code] = row
                self.status_rows_layout.addWidget(row)
            row.set_count(int(counts.get(code, 0)), int(total))
        visible = any(int(counts.get(code, 0)) > 0 for code in codes)
        self.statuses_empty.setVisible(not visible)

    def _fill_changes(self) -> None:
        """Заполняет таблицу последних изменений журнала."""
        try:
            rows = self.services.audit.list_recent(8)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Обзор: не удалось прочитать журнал: %s", exc)
            rows = []
        self.changes_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            table_name = str(row.get("table_name") or "")
            values = (
                to_local_text(str(row.get("changed_at") or "")),
                ENTITY_LABELS.get(table_name, table_name),
                str(row.get("business_key") or ""),
                describe_action(str(row.get("action") or "")),
                str(row.get("changed_by") or ""),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.UserRole, (table_name, str(row.get("business_key") or "")))
                self.changes_table.setItem(row_index, column, item)
        self.changes_table.setVisible(bool(rows))
        self.changes_empty.setVisible(not rows)
        if rows:
            self.changes_table.resizeColumnsToContents()

    def _fill_user_actions(self) -> None:
        """Заполняет таблицу последних действий пользователей (auth_events)."""
        try:
            rows = self.services.auth.events.list(limit=8)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Обзор: не удалось прочитать действия пользователей: %s", exc)
            rows = []
        self.actions_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            event_type = str(row.get("event_type") or "")
            target = str(row.get("target") or "")
            details = str(row.get("details") or "")
            values = (
                to_local_text(str(row.get("occurred_at") or "")),
                str(row.get("actor") or target),
                EVENT_LABELS.get(event_type, event_type),
                target or details,
            )
            for column, value in enumerate(values):
                self.actions_table.setItem(
                    row_index, column, QTableWidgetItem(value)
                )
        self.actions_table.setVisible(bool(rows))
        self.actions_empty.setVisible(not rows)
        if rows:
            self.actions_table.resizeColumnsToContents()

    def _open_change_row(self, index) -> None:
        """Двойной клик по изменению открывает карточку объекта, если можно."""
        item = self.changes_table.item(index.row(), 0)
        if item is None:
            return
        target = item.data(Qt.UserRole)
        if not target:
            return
        table_name, key = target
        if not key or table_name not in OPENABLE_TABLES:
            return
        if table_name == "workplace_equipment":
            self.openRequested.emit("links", key)
        elif table_name == "user_equipment":
            self.openRequested.emit("assignments", key)
        else:
            self.openRequested.emit(table_name, key)

    # ------------------------------------------------------------------ #
    #  Таблица устройств: фильтры, сортировка, пейджер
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
                icon_name = {
                    "pc": "monitor",
                    "laptop": "laptop",
                    "monitor": "monitor",
                    "printer": "printer",
                    "phone": "phone",
                }.get(kind, "monitor")
                item.setIcon(icons.get_icon(icon_name))
            if column in (0, 5):
                item.setToolTip(value)
            self.table.setItem(row_index, column, item)

    def _render_pager(self, pages: int) -> None:
        while self.pager_box.count():
            item = self.pager_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        prev = QPushButton("<")
        prev.setObjectName("pager")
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
        nxt = QPushButton(">")
        nxt.setObjectName("pager")
        nxt.setIcon(icons.get_icon("chevron-right"))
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
        folder = Path(config.export_dir) if config is not None and hasattr(config, "export_dir") else app_dir() / "exports"
        path = folder / default_name("overview_devices", "csv")
        delimiter = config.csv_delimiter if config is not None and hasattr(config, "csv_delimiter") else ";"
        encoding = config.csv_encoding if config is not None and hasattr(config, "csv_encoding") else "utf-8-sig"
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
    #  Кольцевая диаграмма
    # ------------------------------------------------------------------ #
    def _render_donut(self) -> None:
        total = len(self._rows)
        counts: dict[str, int] = {}
        for row in self._rows:
            kind = str(row.get("device_type") or "")
            counts[kind] = counts.get(kind, 0) + 1
        accent = theme.color("accent").name()
        success = theme.color("success").name()
        warning = theme.color("warning").name()
        danger = theme.color("danger").name()
        muted = theme.color("text_muted").name()
        palette = (accent, success, warning, danger, muted)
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
    #  Тема и роль
    # ------------------------------------------------------------------ #
    def refresh_theme(self) -> None:
        """Обновляет иконки сводки после смены темы."""
        if hasattr(self, "header"):
            self.refresh_button.refresh_theme()
        for card in self.kpi_cards.values():
            card.refresh_theme()
        for row in list(self.type_rows.values()) + list(self.status_rows.values()):
            row.refresh_theme()
        for button in self.quick_buttons.values():
            button.refresh_theme()
        if hasattr(self, "all_categories_button"):
            self.all_categories_button.setIcon(icons.get_icon("chevron-right"))

    def apply_role(self) -> None:
        """Быстрые действия доступны только тем, кто может менять записи."""
        editable = bool(getattr(self.services, "can_edit", True))
        for button in self.quick_buttons.values():
            button.setEnabled(editable)


__all__ = [
    "OverviewTab",
    "DistributionRow",
    "EQUIPMENT_TYPES",
    "STATUS_ORDER",
    "DonutChart",
    "CircleDot",
    "ClickableFrame",
]
