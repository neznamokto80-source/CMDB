"""
Стартовая страница «Обзор».

Показывает только реальные данные из существующих сервисов и репозиториев:
карточки статистики, распределение оборудования по типам и статусам,
последние изменения журнала, последние действия пользователей и быстрые
действия (вызывают существующие формы добавления записей).
"""
from __future__ import annotations

import logging
from collections import Counter

from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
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
    EmptyState,
    IconButton,
    KpiCard,
    PageHeader,
    SectionHeader,
)
from utils.diff import describe_action
from utils.fields import ENTITY_LABELS
from utils.timeutil import to_local_text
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

    def __init__(self, services, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.kpi_cards: dict[str, KpiCard] = {}
        self.type_rows: dict[str, DistributionRow] = {}
        self.status_rows: dict[str, DistributionRow] = {}
        self.quick_buttons: dict[str, QPushButton] = {}
        self._kpi_columns = 0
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
        """Перечитывает сводку из существующих сервисов и журналов."""
        stats: dict = {}
        try:
            stats = self.services.database.stats()
        except Exception as exc:  # noqa: BLE001 - сводка не должна падать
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

        workplaces = int(stats.get("workplaces", 0) or 0)
        users = int(stats.get("users", 0) or 0)

        self.kpi_cards["equipment_total"].set_value(equipment_total)
        self.kpi_cards["active"].set_value(status_counts.get("active", 0))
        # В базе склад — код storage; stock оставлен для совместимости.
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

    def _fill_statuses(self, counts: Counter, total: int) -> None:
        """Создаёт или обновляет строки распределения по статусам."""
        codes = [code for code in STATUS_ORDER if code in STATUS_LABELS or code in counts]
        for code in sorted(counts):
            if code not in codes and code != "deleted":
                codes.append(code)
        # Убираем прежние строки, если справочник статусов изменился.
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

    def apply_role(self) -> None:
        """Быстрые действия доступны только тем, кто может менять записи."""
        editable = bool(getattr(self.services, "can_edit", True))
        for button in self.quick_buttons.values():
            button.setEnabled(editable)


__all__ = ["OverviewTab", "DistributionRow", "EQUIPMENT_TYPES", "STATUS_ORDER"]
