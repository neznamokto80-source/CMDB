"""Стартовая страница «Обзор».

Показывает реальные данные из существующих сервисов и репозиториев:
карточки статистики, распределение оборудования по типам и статусам,
таблицу учёта оборудования с фильтрами, пейджером, сортировкой и
экспортом, кольцевую диаграмму по типам техники, последние изменения,
последние действия пользователей и быстрые действия.
"""
from __future__ import annotations

import logging
from collections import Counter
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
from ui.design import icons, theme
from ui.design.widgets import (
    ActionButton,
    Badge,
    Card,
    ElidedLabel,
    EmptyState,
    KpiCard,
    PageHeader,
    SectionHeader,
)
from ui.widgets.status_delegate import StatusChipDelegate
from utils.diff import describe_action
from utils.export import default_name, export_csv
from utils.fields import ENTITY_LABELS
from utils.paths import app_dir
from utils.timeutil import parse_iso
from utils.validators import STATUS_LABELS

logger = logging.getLogger(__name__)

#: Порядок статусов техники в сводке.
STATUS_ORDER = ("active", "storage", "repair", "written_off")

#: Типы техники: сущность, подпись, иконка, сервис.
EQUIPMENT_TYPES = (
    ("computers", "ПК", "monitor"),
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
#: Вид техники → подпись и иконка для полного списка категорий.
CATEGORY_META = {
    "pc": ("ПК", "monitor"),
    "laptop": ("Ноутбуки", "laptop"),
    "monitor": ("Мониторы", "monitor"),
    "printer": ("Принтеры", "printer"),
    "phone": ("Телефоны", "phone"),
    "scanner": ("Сканеры", "search"),
    "сканер": ("Сканеры", "search"),
    "ups": ("ИБП", "package"),
    "ибп": ("ИБП", "package"),
    "server": ("Серверы", "boxes"),
    "сервер": ("Серверы", "boxes"),
    "network": ("Сетевое оборудование", "globe"),
    "net": ("Сетевое оборудование", "globe"),
    "сетевое": ("Сетевое оборудование", "globe"),
}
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
    ("inventory_no", "Инв. №"),
    ("device", "Устройство"),
    ("owner", "Сотрудник"),
    ("workplace", "Место"),
    ("status_label", "Статус"),
)


def short_time(text: str) -> str:
    """Дата изменения для обзора: 15.05.2026, 15:42."""
    try:
        return parse_iso(str(text or "")).astimezone().strftime("%d.%m.%Y, %H:%M")
    except ValueError:
        return str(text or "")


def short_fio(text: str) -> str:
    """ФИО для узкой колонки: «Фёдоров Д.А.»."""
    parts = str(text or "").split()
    if len(parts) < 2:
        return str(text or "")
    initials = "".join(part[0].upper() + "." for part in parts[1:] if part)
    return f"{parts[0]} {initials}"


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
            # Ширина подписи по метрикам шрифта, а не фиксированное число.
            metrics = self._title_label.fontMetrics()
            self._title_label.setMinimumWidth(
                metrics.horizontalAdvance(title) + 8
            )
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
        # Раскрыт ли полный список категорий техники.
        self._categories_expanded = False
        self._category_icons: list[tuple[QLabel, str]] = []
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

        # Заголовок страницы и быстрые действия в одной строке с ним.
        self.header = PageHeader(
            "Обзор", "Сводка по оборудованию, рабочим местам и пользователям",
            self.page, actions_in_title_row=True,
        )
        self.header.actions_layout.setSpacing(6)
        root.addWidget(self.header)

        quick_specs = (
            ("add_computer", "Компьютер", "Добавить компьютер"),
            ("add_laptop", "Ноутбук", "Добавить ноутбук"),
            ("add_equipment", "Оборудование", "Добавить оборудование"),
            ("add_user", "Пользователь", "Добавить пользователя"),
            ("add_workplace", "Рабочее место", "Добавить рабочее место"),
        )
        for code, title, tooltip in quick_specs:
            button = ActionButton(title, "quick_action", "plus", self.header)
            button.setObjectName("quick_action")
            button.setToolTip(tooltip)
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
            self.header.add_action(button)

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

        # Кольцевая диаграмма стоит на месте прежнего списка по типам.
        self.distribution_grid.addWidget(self._build_donut_panel(), 0, 0)

        statuses_card = Card(self.page)
        statuses_layout = QVBoxLayout(statuses_card)
        statuses_layout.setContentsMargins(16, 14, 16, 16)
        statuses_layout.setSpacing(10)
        statuses_header = SectionHeader(
            "Распределение оборудования по статусам", statuses_card
        )
        statuses_header.setWordWrap(True)
        statuses_layout.addWidget(statuses_header)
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

        # Учёт оборудования, последние изменения и действия — один блок из трёх колонок.
        root.addWidget(self._build_activity_panel())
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
        table.setWordWrap(False)
        table.setTextElideMode(Qt.ElideRight)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table.horizontalHeader().setMinimumSectionSize(24)
        # Колонки могут сжиматься: при тесной ширине появляется своя прокрутка.
        table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        table.setMinimumHeight(36 + PAGE_SIZE * ROW_HEIGHT + 6)
        return table

    def _build_activity_panel(self) -> Card:
        """Один блок из трёх колонок: учёт, последние изменения и действия."""
        panel = Card(self.page)
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(12)

        # Пропорции 55% / 25% / 20%: таблице учёта нужно больше всего места.
        layout.addLayout(self._build_equipment_column(panel), 11)

        changes_column = QVBoxLayout()
        changes_column.setSpacing(10)
        changes_header = ElidedLabel("Последние изменения", panel)
        changes_header.setObjectName("section_header")
        changes_column.addWidget(changes_header)
        self.changes_table = self._make_table(
            ["Время", "Объект", "Ключ", "Действ.", "Кто"], panel
        )
        self.changes_table.doubleClicked.connect(self._open_change_row)
        changes_head = self.changes_table.horizontalHeader()
        changes_head.setStretchLastSection(False)
        changes_head.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        changes_head.setSectionResizeMode(1, QHeaderView.Stretch)
        changes_head.setSectionResizeMode(2, QHeaderView.Interactive)
        changes_head.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        changes_head.setSectionResizeMode(4, QHeaderView.Stretch)
        self.changes_table.setColumnWidth(2, 64)
        changes_column.addWidget(self.changes_table)
        self.changes_empty = EmptyState("Изменений пока нет", panel)
        self.changes_empty.setVisible(False)
        changes_column.addWidget(self.changes_empty)
        layout.addLayout(changes_column, 5)

        actions_column = QVBoxLayout()
        actions_column.setSpacing(10)
        actions_header = ElidedLabel("Последние действия пользователей", panel)
        actions_header.setObjectName("section_header")
        actions_column.addWidget(actions_header)
        self.actions_table = self._make_table(
            ["Время", "Кто", "Действие", "Объект"], panel
        )
        actions_head = self.actions_table.horizontalHeader()
        actions_head.setStretchLastSection(False)
        actions_head.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        actions_head.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        actions_head.setSectionResizeMode(2, QHeaderView.Stretch)
        actions_head.setSectionResizeMode(3, QHeaderView.Interactive)
        self.actions_table.setColumnWidth(3, 60)
        actions_column.addWidget(self.actions_table)
        self.actions_empty = EmptyState("Действий пользователей пока нет", panel)
        self.actions_empty.setVisible(False)
        actions_column.addWidget(self.actions_empty)
        layout.addLayout(actions_column, 4)
        return panel

    # ------------------------------------------------------------------ #
    #  Расширенный обзор: таблица устройств
    # ------------------------------------------------------------------ #
    def _build_equipment_column(self, parent: QWidget) -> QVBoxLayout:
        """Колонка «Учёт оборудования»: кнопки, таблица и пейджер."""
        column = QVBoxLayout()
        column.setSpacing(0)
        panel = QWidget(parent)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # Заголовок и кнопки — в одной строке и одной высоты, чтобы шапки таблиц
        # были на одном уровне по вертикали.
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(SectionHeader("Учёт оборудования", panel), 0, Qt.AlignVCenter)
        head.addStretch(1)
        self.filters_button = QPushButton("Фильтры")
        self.filters_button.setObjectName("overview_action")
        self.filters_button.setToolTip("Фильтр по статусу")
        self.filters_button.setMenu(self._build_filters_menu())
        self.export_button = QPushButton("Экспорт")
        self.export_button.setObjectName("overview_action")
        self.export_button.setToolTip("Выгрузить список в CSV")
        self.export_button.clicked.connect(self.export_csv)
        self.more_button = QPushButton("Ещё")
        self.more_button.setObjectName("overview_action")
        self.more_button.setToolTip("Другие действия")
        self.more_button.setMenu(self._build_more_menu())
        for button in (self.filters_button, self.export_button, self.more_button):
            # Кнопки компактные и сжимаются, если колонка узкая.
            button.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            button.setCursor(Qt.PointingHandCursor)
            head.addWidget(button, 0, Qt.AlignVCenter)
        head.addStretch(1)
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
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideRight)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.table.setFocusPolicy(Qt.NoFocus)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(36)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(0, Qt.AscendingOrder)
        header.sectionClicked.connect(self._on_header_clicked)
        self.table.setItemDelegateForColumn(4, StatusChipDelegate(self.table))
        self.table.doubleClicked.connect(self._on_row_double_clicked)
        self.table.setFixedHeight(36 + PAGE_SIZE * ROW_HEIGHT + 6)
        layout.addWidget(self.table)

        self.range_label = QLabel("Показано 0 из 0")
        self.range_label.setObjectName("stat_note")
        layout.addWidget(self.range_label)
        pager_row = QHBoxLayout()
        pager_row.setSpacing(4)
        self.pager_box = QHBoxLayout()
        self.pager_box.setSpacing(4)
        pager_row.addLayout(self.pager_box)
        pager_row.addStretch(1)
        layout.addLayout(pager_row)
        column.addWidget(panel)
        return column

    def _build_donut_panel(self) -> Card:
        panel = Card(self.page)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(SectionHeader("Распределение техники", panel))
        body = QHBoxLayout()
        body.setSpacing(16)
        self.donut = DonutChart()
        body.addWidget(self.donut, 0, Qt.AlignVCenter)
        self.legend_box = QVBoxLayout()
        self.legend_box.setSpacing(6)
        body.addLayout(self.legend_box, 1)
        layout.addLayout(body)
        layout.addStretch(1)
        self.all_categories_button = QPushButton("Все категории")
        self.all_categories_button.setObjectName("secondary")
        self.all_categories_button.setCursor(Qt.PointingHandCursor)
        self.all_categories_button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.all_categories_button.clicked.connect(self._toggle_categories)
        layout.addWidget(self.all_categories_button)

        # Полный список категорий техники: раскрывается вниз по кнопке.
        self.categories_scroll = QScrollArea(panel)
        self.categories_scroll.setObjectName("categories_scroll")
        self.categories_scroll.setWidgetResizable(True)
        self.categories_scroll.setFrameShape(QFrame.NoFrame)
        self.categories_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.categories_scroll.setFixedHeight(180)
        self.categories_scroll.setVisible(False)
        self.categories_container = QWidget()
        self.categories_container.setObjectName("categories_box")
        self.categories_layout = QVBoxLayout(self.categories_container)
        self.categories_layout.setContentsMargins(0, 0, 4, 0)
        self.categories_layout.setSpacing(6)
        self.categories_scroll.setWidget(self.categories_container)
        layout.addWidget(self.categories_scroll)
        self._update_categories_button()
        return panel

    def _toggle_categories(self) -> None:
        """Разворачивает или сворачивает полный список категорий техники."""
        self._categories_expanded = not self._categories_expanded
        self.categories_scroll.setVisible(self._categories_expanded)
        self._update_categories_button()

    def _update_categories_button(self) -> None:
        """Меняет стрелку кнопки «Все категории» по состоянию списка."""
        name = "chevron-down" if self._categories_expanded else "chevron-right"
        self.all_categories_button.setIcon(icons.get_icon(name))
        self.all_categories_button.setToolTip(
            "Свернуть список категорий" if self._categories_expanded
            else "Показать все категории техники"
        )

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
        open_list = menu.addAction("Открыть раздел «ПК»")
        open_list.triggered.connect(lambda: self.sectionRequested.emit("computers"))
        return menu

    def _build_more_menu(self) -> QMenu:
        menu = QMenu(self)
        open_computers = menu.addAction("Открыть список «ПК»")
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
                short_time(str(row.get("changed_at") or "")),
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
                short_time(str(row.get("occurred_at") or "")),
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
        changed = short_time(str(row.get("changed_at") or ""))
        values = (
            str(row.get("inventory_no") or ""),
            str(row.get("device") or "—"),
            short_fio(str(row.get("owner") or "")) or "—",
            str(row.get("workplace") or "—"),
            str(row.get("status_label") or ""),
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 4:
                raw = str(row.get("status") or "")
                item.setData(Qt.UserRole, raw)
                item.setToolTip(value)
            elif column == 0:
                item.setToolTip(
                    f"{value}\nИзменено: {changed}" if changed else value
                )
            elif column == 1:
                item.setToolTip(value)
            elif column == 2:
                item.setToolTip(str(row.get("owner") or value))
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
        self._fill_categories(counts, total)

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

    def _fill_categories(self, counts: dict[str, int], total: int) -> None:
        """Полный список категорий техники: иконка, название, число и доля."""
        while self.categories_layout.count():
            item = self.categories_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._category_icons = []
        items = sorted(
            ((kind, int(count)) for kind, count in counts.items() if int(count) > 0),
            key=lambda pair: (
                -pair[1], CATEGORY_META.get(pair[0], (pair[0] or "Прочее", ""))[0]
            ),
        )
        if not items:
            empty = QLabel("Данных пока нет.")
            empty.setObjectName("stat_note")
            self.categories_layout.addWidget(empty)
            self.categories_scroll.setFixedHeight(48)
            return
        for kind, count in items:
            title, icon_name = CATEGORY_META.get(kind, (kind or "Прочее", "boxes"))
            holder = QWidget(self.categories_container)
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            icon_label = QLabel(holder)
            icon_label.setObjectName("stat_icon")
            icon_label.setFixedWidth(22)
            icon_label.setPixmap(icons.icon_pixmap(icon_name, 18))
            row.addWidget(icon_label)
            self._category_icons.append((icon_label, icon_name))
            name = QLabel(title, holder)
            name.setObjectName("stat_label")
            row.addWidget(name)
            row.addStretch(1)
            share = round(count * 100 / total) if total else 0
            value = QLabel(f"{count} ({share}%)", holder)
            value.setObjectName("stat_note")
            row.addWidget(value)
            self.categories_layout.addWidget(holder)
        self.categories_layout.addStretch(1)
        self.categories_scroll.setFixedHeight(min(len(items) * 26 + 6, 180))

    # ------------------------------------------------------------------ #
    #  Тема и роль
    # ------------------------------------------------------------------ #
    def refresh_theme(self) -> None:
        """Обновляет иконки сводки после смены темы."""
        for card in self.kpi_cards.values():
            card.refresh_theme()
        for row in list(self.status_rows.values()):
            row.refresh_theme()
        for button in self.quick_buttons.values():
            button.refresh_theme()
        for label, icon_name in self._category_icons:
            label.setPixmap(icons.icon_pixmap(icon_name, 18))
        if hasattr(self, "all_categories_button"):
            self._update_categories_button()

    def apply_role(self) -> None:
        """Быстрые действия доступны только тем, кто может менять записи."""
        editable = bool(getattr(self.services, "can_edit", True))
        for button in self.quick_buttons.values():
            button.setEnabled(editable)


__all__ = [
    "OverviewTab",
    "DistributionRow",
    "STATUS_ORDER",
    "DonutChart",
    "CircleDot",
    "ClickableFrame",
]
