"""
Карточка объекта: пользователь, рабочее место, история.

Карточка одна для всех сущностей: рабочие места, пользователи и любая
единица техники. Сверху всегда видны реквизиты записи, ниже — три вкладки:

  * «Реквизиты» — поля самой записи и служебные даты;
  * «Пользователь» — кто отвечает за объект и кому выдана техника;
  * «Рабочее место» — где размещена техника или какие РМ у пользователя;
  * «История» — все версии записи и история принадлежности.

Каждая вкладка содержит только свои данные: на главной области карточки
(над вкладками) нет таблиц с информацией.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QMenu,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import AppServices
from ui.dialogs.assignment_dialog import AssignmentDialog
from ui.dialogs.attachments_dialog import AttachmentsDialog
from ui.dialogs.link_dialog import LinkDialog
from ui.dialogs.maintenance_dialog import MaintenanceDialog
from ui.dialogs.ticket_dialog import TicketDialog
from ui.dialogs.transfer_dialog import TransferDialog
from ui.design.theme import repolish
from ui.widgets.tabs import ProjectTabWidget
from utils.documents import (
    build_record_document,
    create_act_document,
    write_document,
)
from utils.errors import CmdbError
from utils.fields import ENTITY_LABELS, FIELDS
from utils.timeutil import to_local_text
from utils.validators import EQUIPMENT_LABELS, RELATION_LABELS, STATUS_LABELS
from ui.tablefit import fit_columns

# Сущность техники → тип оборудования.
EQUIPMENT_ENTITY: dict[str, str] = {
    "computers": "pc",
    "laptops": "laptop",
    "printers": "printer",
    "monitors": "monitor",
    "phones": "phone",
}


def _value_text(field_kind: str, value) -> str:
    """Человекочитаемое значение реквизита."""
    if value is None or value == "":
        return "—"
    if field_kind == "status":
        return STATUS_LABELS.get(str(value), str(value))
    return str(value)


def _table(headers: tuple[str, ...], parent=None) -> QTableWidget:
    """Таблица карточки только для чтения."""
    view = QTableWidget(0, len(headers), parent)
    view.setHorizontalHeaderLabels(list(headers))
    view.setEditTriggers(QAbstractItemView.NoEditTriggers)
    view.setSelectionBehavior(QAbstractItemView.SelectRows)
    view.setSelectionMode(QAbstractItemView.SingleSelection)
    view.verticalHeader().setVisible(False)
    view.horizontalHeader().setStretchLastSection(True)
    view.setAlternatingRowColors(True)
    return view


def _clear(layout: QVBoxLayout) -> None:
    """Удаляет все виджеты вкладки перед повторным заполнением."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            # deleteLater не скрывает виджет сразу: старая таблица оставалась
            # поверх новой, и свежие данные не были видны. Убираем со страницы
            # сразу, затем освобождаем память.
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        child = item.layout()
        if child is not None:
            _clear(child)  # type: ignore[arg-type]


class CardDialog(QDialog):
    """Карточка с вкладками «Пользователь», «Рабочее место», «История»."""

    def __init__(self, services: AppServices, entity: str, key: str, parent=None):
        super().__init__(parent)
        # Убираем кнопку «?» в заголовке окна: она ничего не делает.
        self.setWindowFlags(
            self.windowFlags() & ~Qt.WindowContextHelpButtonHint
        )
        self.services = services
        self.entity = entity
        self.key = str(key or "").strip()
        self.equipment_type = EQUIPMENT_ENTITY.get(entity, "")
        self.service = services.entity_service(entity)

        label = ENTITY_LABELS.get(entity, entity)
        self.setWindowTitle(f"{label}: {self.key}")
        self.resize(900, 700)
        self.setMinimumSize(760, 560)

        self.details_view = _table(("Поле", "Значение"), self)
        self.versions_view = _table(
            ("Действует с", "Действует по", "Статус", "Автор"), self
        )
        self.history_links_view = _table(
            ("Действует с", "Действует по", "Пользователь / РМ", "Техника и роль"),
            self,
        )

        self._build_ui()
        self.missing = not self._load()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.title_label = QLabel("")
        self.title_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.title_label)

        self.tabs = ProjectTabWidget(self)

        # Реквизиты — отдельная вкладка: на главной области карточки
        # показывается только заголовок, ничего лишнего.
        self.details_page = QWidget(self)
        details_layout = QVBoxLayout(self.details_page)
        details_layout.setContentsMargins(0, 8, 0, 0)
        details_layout.addWidget(self.details_view, 1)

        self.user_page = QWidget(self)
        self.user_layout = QVBoxLayout(self.user_page)
        self.user_layout.setContentsMargins(0, 8, 0, 0)
        self.user_layout.setSpacing(8)

        self.place_page = QWidget(self)
        self.place_layout = QVBoxLayout(self.place_page)
        self.place_layout.setContentsMargins(0, 8, 0, 0)
        self.place_layout.setSpacing(8)

        history_page = QWidget(self)
        history_layout = QVBoxLayout(history_page)
        history_layout.setContentsMargins(0, 8, 0, 0)
        history_layout.addWidget(QLabel("Версии записи (статус и реквизиты):"))
        history_layout.addWidget(self.versions_view, 1)
        history_layout.addWidget(QLabel("История принадлежности (РМ и пользователи):"))
        history_layout.addWidget(self.history_links_view, 1)

        self.tabs.addTab(self.details_page, "Реквизиты")
        self.tabs.addTab(self.user_page, "Пользователь")
        self.tabs.addTab(self.place_page, "Рабочее место")

        # Обслуживание есть только у техники: у РМ и пользователя нет работ.
        self.maintenance_page = None
        self.maintenance_layout = None
        if self.equipment_type:
            self.maintenance_page = QWidget(self)
            self.maintenance_layout = QVBoxLayout(self.maintenance_page)
            self.maintenance_layout.setContentsMargins(0, 8, 0, 0)
            self.maintenance_layout.setSpacing(8)
            self.tabs.addTab(self.maintenance_page, "Обслуживание")

            # Граф связей КЕ: входящие и исходящие связи.
            self.relations_page = QWidget(self)
            rel_layout = QVBoxLayout(self.relations_page)
            rel_layout.setContentsMargins(0, 8, 0, 0)
            self.relations_view = _table(
                ("Направление", "Связь", "Устройство", "Инв. №", "Комментарий"),
                self,
            )
            self.relations_view.doubleClicked.connect(
                lambda _index: self._open_related_device()
            )
            rel_layout.addWidget(self.relations_view, 1)
            rel_buttons = QHBoxLayout()
            self.add_relation_button = QPushButton("Добавить связь")
            self.add_relation_button.clicked.connect(self._add_relation)
            self.close_relation_button = QPushButton("Закрыть связь")
            self.close_relation_button.clicked.connect(self._close_relation)
            rel_buttons.addWidget(self.add_relation_button)
            rel_buttons.addWidget(self.close_relation_button)
            rel_buttons.addStretch(1)
            rel_layout.addLayout(rel_buttons)
            self.tabs.addTab(self.relations_page, "Связанные КЕ")

            # Обращения и изменения по этому устройству.
            self.tickets_page = QWidget(self)
            tickets_layout = QVBoxLayout(self.tickets_page)
            tickets_layout.setContentsMargins(0, 8, 0, 0)
            self.tickets_view = _table(
                ("Номер", "Тип", "Название", "Статус", "Приоритет", "SLA до"),
                self,
            )
            self.tickets_view.doubleClicked.connect(
                lambda _index: self._open_ticket()
            )
            tickets_layout.addWidget(self.tickets_view, 1)
            ticket_buttons = QHBoxLayout()
            open_ticket_button = QPushButton("Открыть тикет")
            open_ticket_button.clicked.connect(self._open_ticket)
            ticket_buttons.addWidget(open_ticket_button)
            ticket_buttons.addStretch(1)
            tickets_layout.addLayout(ticket_buttons)
            self.tabs.addTab(self.tickets_page, "Обращения и изменения")

        self.tabs.addTab(history_page, "История")
        root.addWidget(self.tabs, 1)

        buttons = QHBoxLayout()
        self.edit_button = QPushButton("Изменить")
        self.edit_button.setObjectName("primary")
        self.edit_button.clicked.connect(self._edit)
        self.document_button = QPushButton("Документ")
        self.document_button.setObjectName("secondary")
        self.document_button.setToolTip(
            "Акт приёма-передачи, лист рабочего места или паспорт техники"
        )
        self.document_menu = QMenu(self.document_button)
        passport_action = self.document_menu.addAction("Карточка устройства")
        passport_action.triggered.connect(self._print_document)
        if self.equipment_type:
            issue_action = self.document_menu.addAction("Акт выдачи")
            issue_action.triggered.connect(lambda: self._print_act("issue"))
            return_action = self.document_menu.addAction("Акт возврата")
            return_action.triggered.connect(lambda: self._print_act("return"))
        self.document_button.setMenu(self.document_menu)
        self.transfer_button = QPushButton("Передать дела")
        self.transfer_button.setObjectName("secondary")
        self.transfer_button.setToolTip("Вернуть технику или передать её другому сотруднику")
        self.transfer_button.clicked.connect(self._open_transfer)
        self.transfer_button.setVisible(self.entity == "users")
        self.attachments_button = QPushButton("Вложения…")
        self.attachments_button.setObjectName("secondary")
        self.attachments_button.setToolTip(
            "Скан акта, фото, паспорт техники: файлы рядом с базой"
        )
        self.attachments_button.clicked.connect(
            lambda: AttachmentsDialog(
                self.services, self.entity, self.key, self
            ).exec_()
        )
        self.cartridges_button = QPushButton("Картриджи…")
        self.cartridges_button.setObjectName("secondary")
        self.cartridges_button.setToolTip(
            "Совместимые модели картриджей для этого принтера"
        )
        self.cartridges_button.clicked.connect(self._open_printer_cartridges)
        self.cartridges_button.setVisible(self.entity == "printers")
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(self.edit_button)
        buttons.addWidget(self.cartridges_button)
        buttons.addWidget(self.document_button)
        buttons.addWidget(self.attachments_button)
        buttons.addWidget(self.transfer_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def _current(self) -> dict | None:
        if self.entity == "workplaces":
            # Карточка РМ дополнительно содержит ответственного и технику.
            return self.services.workplaces.card(self.key)
        if self.entity == "users":
            # Карточка пользователя содержит технику и его рабочие места.
            return self.services.users.card(self.key)
        return self.service.get_current(self.key)

    def _load(self) -> bool:
        """Заполняет все вкладки. False — запись не найдена."""
        current = self._current()
        if current is None:
            QMessageBox.warning(
                self,
                "Запись не найдена",
                f"{ENTITY_LABELS.get(self.entity, self.entity)} «{self.key}» "
                "отсутствует в актуальных данных.",
            )
            return False
        self.title_label.setText(
            f"<h2 style='margin:0'>{ENTITY_LABELS.get(self.entity, self.entity)} "
            f"{self.key}</h2>"
        )
        self._fill_details(current)
        self._fill_user_tab(current)
        self._fill_place_tab(current)
        if self.maintenance_layout is not None:
            self._fill_maintenance()
        if self.equipment_type:
            self._fill_relations()
            self._fill_tickets()
        self._fill_history()
        return True

    def reload(self) -> None:
        """Перечитывает карточку после изменений."""
        self._load()

    def _fill_details(self, current: dict) -> None:
        """Реквизиты: подпись поля и значение."""
        rows: list[tuple[str, str]] = []
        for field in FIELDS[self.entity]:
            kind = "status" if field.name == "status" else field.kind
            value = current.get(field.name)
            text = _value_text(kind, value)
            if field.kind == "reference" and value:
                user = current.get("user") or {}
                if user.get("login") == value:
                    text = f"{user.get('fio') or value} ({value})"
            rows.append((field.label, text))
        rows.append(("Действует с", to_local_text(str(current.get("valid_from", "")))))
        rows.append((
            "Действует по",
            to_local_text(str(current.get("valid_to", "") or "")) or "по настоящее время",
        ))
        rows.append(("Автор версии", str(current.get("created_by") or "—")))

        if self.equipment_type:
            device_id = current.get("device_id")
            issue = (
                self.services.acts.last_act(int(device_id), "issue")
                if device_id is not None else None
            )
            ret = (
                self.services.acts.last_act(int(device_id), "return")
                if device_id is not None else None
            )
            issue_text = (
                f"{issue['act_no']} от {issue['act_date']}"
                if issue else "—"
            )
            return_text = (
                f"{ret['act_no']} от {ret['act_date']}"
                if ret else "—"
            )
            rows.append(("Последний акт выдачи", issue_text))
            rows.append(("Последний акт возврата", return_text))

        self.details_view.setRowCount(len(rows))
        for row, (caption, value) in enumerate(rows):
            self.details_view.setItem(row, 0, QTableWidgetItem(caption))
            self.details_view.setItem(row, 1, QTableWidgetItem(value))
        fit_columns(self.details_view)
        self.details_view.setColumnWidth(0, 240)

    # ------------------------------------------------------------------ #
    #  Вкладка «Пользователь»
    # ------------------------------------------------------------------ #
    def _fill_user_tab(self, current: dict) -> None:
        _clear(self.user_layout)

        if self.entity == "workplaces":
            responsible = current.get("user") or {}
            if responsible:
                text = (
                    f"Ответственный: <b>{responsible.get('fio') or responsible['login']}</b>"
                    f" ({responsible['login']})"
                )
            else:
                text = "Ответственный не назначен"
            label = QLabel(text)
            self.user_layout.addWidget(label)

            self.user_layout.addWidget(QLabel("Пользователи техники этого РМ:"))
            view = _table(("Логин", "ФИО", "Техника", "Роль"), self)
            rows = self.services.assignments.users_of_workplace(self.key)
            view.setRowCount(len(rows))
            for row, link in enumerate(rows):
                values = (
                    str(link["user_login"]),
                    str(link.get("fio") or ""),
                    f"{EQUIPMENT_LABELS.get(str(link['equipment_type']), '')} "
                    f"{link['equipment_no']}",
                    RELATION_LABELS.get(str(link.get("relation") or ""), ""),
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if column == 0:
                        item.setData(Qt.UserRole, int(link["row_id"]))
                    view.setItem(row, column, item)
            fit_columns(view)
            self.user_layout.addWidget(view, 1)
            self._user_buttons(view, workplace=True)
            return

        if self.entity == "users":
            itsm = getattr(self.services, "itsm", None)
            portal_enabled = True
            try:
                if getattr(self.services, "config", None) is not None:
                    portal_enabled = bool(
                        self.services.config.section("portal").get("enabled", True)
                    )
            except Exception:
                portal_enabled = True
            if itsm is not None and portal_enabled and getattr(self.services, "can_admin", False):
                uid = current.get("user_id")
                if uid is not None:
                    try:
                        st = itsm.user_stats_detail(int(uid))
                        info = QLabel(
                            "Заявки: активные %s, всего %s, прошлых %s, последняя %s (%s)"
                            % (st.get("active_tickets", 0), st.get("total_tickets", 0),
                               st.get("past_tickets", 0), st.get("last_ticket_number") or "—",
                               to_local_text(str(st.get("last_ticket_at") or "")))
                        )
                        self.user_layout.addWidget(info)
                        view = _table(("Номер", "Тип", "Название", "Статус", "Дата"), self)
                        tickets = st.get("tickets") or []
                        view.setRowCount(len(tickets))
                        for row, t in enumerate(tickets):
                            values = (
                                str(t.get("ticket_number") or ""),
                                str(t.get("ticket_type") or ""),
                                str(t.get("title") or ""),
                                STATUS_LABELS.get(str(t.get("status") or ""), str(t.get("status") or "")),
                                to_local_text(str(t.get("valid_from") or "")),
                            )
                            for column, value in enumerate(values):
                                view.setItem(row, column, QTableWidgetItem(value))
                        fit_columns(view)
                        self.user_layout.addWidget(view, 1)
                    except Exception:
                        pass
            self.user_layout.addWidget(QLabel("Техника пользователя:"))
            view = _table(("Тип", "Инвентарный №", "Роль", "Комментарий", "Выдано с"), self)
            devices = current.get("devices") or []
            view.setRowCount(len(devices))
            for row, link in enumerate(devices):
                values = (
                    EQUIPMENT_LABELS.get(str(link["equipment_type"]), ""),
                    str(link["equipment_no"]),
                    RELATION_LABELS.get(str(link.get("relation") or ""), ""),
                    str(link.get("comment") or ""),
                    to_local_text(str(link.get("valid_from") or "")),
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if column == 0:
                        item.setData(Qt.UserRole, int(link["row_id"]))
                    view.setItem(row, column, item)
            fit_columns(view)
            self.user_layout.addWidget(view, 1)
            self._user_buttons(view, workplace=False)
            return

        # Техника: кому выдана.
        self.user_layout.addWidget(QLabel("Выдана пользователям:"))
        view = _table(("Логин", "ФИО", "Роль", "Выдано с"), self)
        users = current.get("users") or []
        view.setRowCount(len(users))
        for row, link in enumerate(users):
            values = (
                str(link["user_login"]),
                str(link.get("fio") or ""),
                RELATION_LABELS.get(str(link.get("relation") or ""), ""),
                to_local_text(str(link.get("valid_from") or "")),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.UserRole, int(link["row_id"]))
                view.setItem(row, column, item)
        fit_columns(view)
        self.user_layout.addWidget(view, 1)
        self._user_buttons(view, workplace=False)

    def _user_buttons(self, view: QTableWidget, workplace: bool) -> None:
        """Кнопки выдачи и отзыва на вкладке «Пользователь»."""
        row = QHBoxLayout()
        assign_button = QPushButton("Выдать технику")
        assign_button.setObjectName("primary")
        assign_button.clicked.connect(self._open_assignment_dialog)
        return_button = QPushButton("Отозвать")
        return_button.setObjectName("danger")
        return_button.clicked.connect(lambda: self._detach_assignment(view))
        row.addWidget(assign_button)
        row.addWidget(return_button)
        if workplace:
            edit_button = QPushButton("Сменить ответственного")
            edit_button.setObjectName("secondary")
            edit_button.clicked.connect(self._edit)
            row.addWidget(edit_button)
        row.addStretch(1)
        self.user_layout.addLayout(row)

    # ------------------------------------------------------------------ #
    #  Вкладка «Рабочее место»
    # ------------------------------------------------------------------ #
    def _fill_place_tab(self, current: dict) -> None:
        _clear(self.place_layout)

        if self.entity == "workplaces":
            self.place_layout.addWidget(QLabel("Размещённая техника:"))
            view = _table(
                ("Тип", "Инвентарный №", "Модель", "Комментарий", "Размещено с"),
                self,
            )
            devices = current.get("devices") or []
            view.setRowCount(len(devices))
            for row, link in enumerate(devices):
                values = (
                    EQUIPMENT_LABELS.get(str(link["equipment_type"]), ""),
                    str(link["equipment_no"]),
                    str(link.get("model") or ""),
                    str(link.get("comment") or ""),
                    to_local_text(str(link.get("valid_from") or "")),
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if column == 0:
                        item.setData(Qt.UserRole, int(link["row_id"]))
                    view.setItem(row, column, item)
            fit_columns(view)
            self.place_layout.addWidget(view, 1)

            row = QHBoxLayout()
            place_button = QPushButton("Разместить технику")
            place_button.setObjectName("primary")
            place_button.clicked.connect(self._open_link_dialog)
            detach_button = QPushButton("Снять с РМ")
            detach_button.setObjectName("danger")
            detach_button.clicked.connect(lambda: self._detach_workplace_device(view))
            row.addWidget(place_button)
            row.addWidget(detach_button)
            row.addStretch(1)
            self.place_layout.addLayout(row)
            return

        if self.entity == "users":
            self.place_layout.addWidget(QLabel("Рабочие места, где он ответственный:"))
            view = _table(("Код РМ", "Расположение", "Статус"), self)
            workplaces = current.get("workplaces") or []
            view.setRowCount(len(workplaces))
            for row, workplace in enumerate(workplaces):
                values = (
                    str(workplace["code"]),
                    str(workplace.get("location") or ""),
                    STATUS_LABELS.get(str(workplace.get("status") or ""), ""),
                )
                for column, value in enumerate(values):
                    view.setItem(row, column, QTableWidgetItem(value))
            fit_columns(view)
            self.place_layout.addWidget(view, 1)
            self.place_layout.addWidget(
                QLabel("Новое рабочее место назначается в его карточке.")
            )
            return

        # Техника: где стоит.
        placement = current.get("placement")
        if placement:
            text = (
                f"Размещена на РМ <b>{placement['workplace_code']}</b> с "
                f"{to_local_text(str(placement.get('valid_from') or ''))}"
            )
        else:
            text = "Не размещена на рабочем месте"
        self.place_layout.addWidget(QLabel(text))

        row = QHBoxLayout()
        place_button = QPushButton("Разместить на РМ")
        place_button.setObjectName("primary")
        place_button.setMinimumHeight(42)
        place_button.setMinimumWidth(180)
        place_button.setProperty("size", "large")
        repolish(place_button)
        place_button.clicked.connect(self._open_link_dialog)
        detach_button = QPushButton("Снять с РМ")
        detach_button.setObjectName("danger")
        detach_button.setMinimumHeight(42)
        detach_button.clicked.connect(self._detach_placement)
        row.addWidget(place_button)
        row.addWidget(detach_button)
        row.addStretch(1)
        self.place_layout.addLayout(row)
        self._fill_place_devices(current)

    # ------------------------------------------------------------------ #
    #  История
    # ------------------------------------------------------------------ #
    def _fill_relations(self) -> None:
        """Заполняет вкладку «Связанные КЕ» входящими и исходящими связями."""
        if not hasattr(self, "relations_view"):
            return
        try:
            items = self.services.ci_relationships.list_for_device(self.key)
        except CmdbError:
            items = []
        self.relation_items = items
        self.relations_view.setRowCount(len(items))
        for row, item in enumerate(items):
            values = [
                "Исходящая" if item.get("direction") == "outgoing" else "Входящая",
                item.get("link_label") or "",
                item.get("linked_name") or "",
                item.get("linked_inventory_no") or "",
                item.get("comment") or "",
            ]
            for col, value in enumerate(values):
                self.relations_view.setItem(row, col, QTableWidgetItem(str(value)))
        editable = bool(getattr(self.services, "can_edit", True))
        self.add_relation_button.setEnabled(editable)
        self.close_relation_button.setEnabled(editable and bool(items))

    def _fill_tickets(self) -> None:
        """Заполняет вкладку «Обращения и изменения» по устройству."""
        if not hasattr(self, "tickets_view"):
            return
        try:
            items = self.services.itsm.tickets_for_device(self.key)
        except CmdbError:
            items = []
        from services.itsm_service import PRIORITY_LABELS, STATUS_LABELS, TICKET_TYPES
        self.ticket_items = items
        self.tickets_view.setRowCount(len(items))
        for row, item in enumerate(items):
            values = [
                item.get("ticket_number") or "",
                TICKET_TYPES.get(str(item.get("ticket_type")), ("", "", ""))[0],
                item.get("title") or "",
                STATUS_LABELS.get(str(item.get("status")),
                                  str(item.get("status") or "")),
                PRIORITY_LABELS.get(str(item.get("priority")),
                                    str(item.get("priority") or "")),
                to_local_text(item.get("sla_due_at") or ""),
            ]
            for col, value in enumerate(values):
                self.tickets_view.setItem(row, col, QTableWidgetItem(str(value)))

    def _open_related_device(self) -> None:
        """Двойной клик по связи: переход в карточку связанного устройства."""
        row = self.relations_view.currentRow()
        if row < 0 or row >= len(getattr(self, "relation_items", [])):
            return
        item = self.relation_items[row]
        inventory = str(item.get("linked_inventory_no") or "").strip()
        device_type = str(item.get("child_device_type") or "") \
            if item.get("direction") == "outgoing" else \
            str(item.get("parent_device_type") or "")
        entity = {
            "pc": "computers", "laptop": "laptops", "printer": "printers",
            "monitor": "monitors", "phone": "phones",
        }.get(device_type)
        if not inventory or not entity:
            return
        CardDialog(self.services, entity, inventory, self).exec_()
        self._fill_relations()

    def _add_relation(self) -> None:
        """Добавляет связь с проверкой цикла на стороне сервиса."""
        from PyQt5.QtWidgets import QInputDialog
        types = self.services.ci_relationships.relation_types()
        if not types:
            return
        labels = [f"{item['name']} ({item['code']})" for item in types]
        choice, ok = QInputDialog.getItem(
            self, "Добавить связь", "Тип связи:", labels, 0, False
        )
        if not ok:
            return
        relation_type = str(types[labels.index(choice)]["code"])
        target, ok = QInputDialog.getText(
            self, "Добавить связь",
            "Инвентарный номер связанного устройства:",
        )
        if not ok or not str(target).strip():
            return
        try:
            self.services.ci_relationships.add(
                self.key, str(target).strip(), relation_type
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Связанные КЕ", str(exc))
            return
        self._fill_relations()

    def _close_relation(self) -> None:
        """Закрывает выбранную активную связь."""
        row = self.relations_view.currentRow()
        if row < 0 or row >= len(getattr(self, "relation_items", [])):
            return
        item = self.relation_items[row]
        try:
            self.services.ci_relationships.close(int(item["relation_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Связанные КЕ", str(exc))
            return
        self._fill_relations()

    def _open_ticket(self) -> None:
        """Открывает карточку выбранного обращения или изменения."""
        row = self.tickets_view.currentRow()
        items = getattr(self, "ticket_items", [])
        if row < 0 or row >= len(items):
            return
        number = str(items[row].get("ticket_number") or "")
        if number:
            TicketDialog(self.services, number, self).exec_()
            self._fill_tickets()

    def _fill_history(self) -> None:
        versions = self.service.get_history(self.key)
        self.versions_view.setRowCount(len(versions))
        for row, version in enumerate(versions):
            values = (
                to_local_text(str(version.get("valid_from") or "")),
                to_local_text(str(version.get("valid_to") or "")) or "по настоящее время",
                STATUS_LABELS.get(str(version.get("status") or ""), ""),
                str(version.get("created_by") or ""),
            )
            for column, value in enumerate(values):
                self.versions_view.setItem(row, column, QTableWidgetItem(value))
        fit_columns(self.versions_view)

        links = self._link_history()
        self.history_links_view.setRowCount(len(links))
        for row, link in enumerate(links):
            values = (
                to_local_text(str(link.get("valid_from") or "")),
                to_local_text(str(link.get("valid_to") or "")) or "действует",
                str(link.get("_who") or ""),
                str(link.get("_what") or ""),
            )
            for column, value in enumerate(values):
                self.history_links_view.setItem(row, column, QTableWidgetItem(value))
        fit_columns(self.history_links_view)

    def _link_history(self) -> list[dict]:
        """История размещений и выдач, относящаяся к объекту."""
        if self.entity == "workplaces":
            rows = self.services.links.list_history(workplace_code=self.key)
            for row in rows:
                row["_who"] = f"РМ {row['workplace_code']}"
                row["_what"] = (
                    f"{EQUIPMENT_LABELS.get(str(row['equipment_type']), '')} "
                    f"{row['equipment_no']}"
                )
            return rows

        if self.entity == "users":
            rows = self.services.assignments.list_history(user_login=self.key)
            for row in rows:
                row["_who"] = str(row["user_login"])
                row["_what"] = (
                    f"{EQUIPMENT_LABELS.get(str(row['equipment_type']), '')} "
                    f"{row['equipment_no']} · "
                    f"{RELATION_LABELS.get(str(row.get('relation') or ''), '')}"
                )
            return rows

        if not self.equipment_type:
            return []
        rows = self.services.links.list_history(
            equipment_type=self.equipment_type, equipment_no=self.key
        )
        for row in rows:
            row["_who"] = f"РМ {row['workplace_code']}"
            row["_what"] = (
                f"{EQUIPMENT_LABELS.get(str(row['equipment_type']), '')} "
                f"{row['equipment_no']} · размещение"
            )
        assignments = self.services.assignments.list_history(
            equipment_type=self.equipment_type, equipment_no=self.key
        )
        for row in assignments:
            row["_who"] = str(row["user_login"])
            row["_what"] = (
                f"{EQUIPMENT_LABELS.get(str(row['equipment_type']), '')} "
                f"{row['equipment_no']} · "
                f"{RELATION_LABELS.get(str(row.get('relation') or ''), '')}"
            )
        rows.extend(assignments)
        rows.sort(key=lambda item: str(item.get("valid_from") or ""), reverse=True)
        return rows

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def _edit(self) -> None:
        """Открывает форму изменения и перечитывает карточку."""
        from ui.dialogs.computer_dialog import ComputerDialog
        from ui.dialogs.laptop_dialog import LaptopDialog
        from ui.dialogs.monitor_dialog import MonitorDialog
        from ui.dialogs.phone_dialog import PhoneDialog
        from ui.dialogs.printer_dialog import PrinterDialog
        from ui.dialogs.user_dialog import UserDialog
        from ui.dialogs.workplace_dialog import WorkplaceDialog

        mapping = {
            "workplaces": WorkplaceDialog,
            "users": UserDialog,
            "computers": ComputerDialog,
            "laptops": LaptopDialog,
            "printers": PrinterDialog,
            "monitors": MonitorDialog,
            "phones": PhoneDialog,
        }
        dialog_class = mapping.get(self.entity)
        if dialog_class is None:
            return
        dialog = dialog_class(self.services, self.key, self)
        if dialog.exec_() == QDialog.Accepted:
            self.reload()

    def _open_printer_cartridges(self) -> None:
        """Совместимые картриджи выбранного принтера."""
        if self.entity != "printers":
            return
        from ui.dialogs.printer_cartridges_dialog import PrinterCartridgesDialog

        dialog = PrinterCartridgesDialog(self.services, self.key, self)
        dialog.exec_()

    def _open_link_dialog(self) -> None:
        """Размещение техники на РМ."""
        if self.entity == "workplaces":
            dialog = LinkDialog(self.services, self.key, self)
        else:
            dialog = LinkDialog(
                self.services, "", self,
                equipment_type=self.equipment_type, equipment_no=self.key,
            )
        if dialog.exec_() == QDialog.Accepted:
            self.reload()

    def _open_assignment_dialog(self) -> None:
        """Выдача техники пользователю."""
        if self.entity == "users":
            dialog = AssignmentDialog(self.services, user_login=self.key, parent=self)
        elif self.entity == "workplaces":
            dialog = AssignmentDialog(self.services, parent=self)
        else:
            dialog = AssignmentDialog(
                self.services,
                equipment_type=self.equipment_type,
                equipment_no=self.key,
                parent=self,
            )
        if dialog.exec_() == QDialog.Accepted:
            self.reload()

    def _detach_assignment(self, view: QTableWidget) -> None:
        """Отзывает выбранную выдачу пользователю."""
        selected = view.selectionModel().selectedRows()
        if not selected:
            QMessageBox.information(self, "Отзыв", "Выберите строку в таблице.")
            return
        item = view.item(selected[0].row(), 0)
        row_id = item.data(Qt.UserRole) if item is not None else None
        if row_id is None:
            return
        login = item.text()
        question = f"Отозвать технику у пользователя {login}?"
        if QMessageBox.question(self, "Отзыв техники", question) != QMessageBox.Yes:
            return
        try:
            self.services.assignments.detach_by_row(int(row_id), self.services.user)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось отозвать", str(exc))
            return
        self.reload()

    # ------------------------------------------------------------------ #
    #  Техника на рабочем месте
    # ------------------------------------------------------------------ #
    def _fill_place_devices(self, current: dict) -> None:
        """Вся техника, установленная на рабочем месте устройства."""
        if not self.equipment_type:
            return
        self.place_layout.addWidget(QLabel("Установленная техника на рабочем месте:"))
        placement = current.get("placement")
        if not placement:
            note = QLabel(
                "Устройство не размещено на РМ. Нажмите «Разместить на РМ», "
                "чтобы увидеть установленную технику."
            )
            note.setObjectName("hint")
            note.setWordWrap(True)
            self.place_layout.addWidget(note)
            return
        workplace_code = str(placement.get("workplace_code") or "")
        card = self.services.workplaces.card(workplace_code) if workplace_code else None
        devices = (card or {}).get("devices") or []
        view = _table(
            ("Тип", "Инвентарный №", "Модель", "Комментарий", "Размещено с"),
            self,
        )
        view.setRowCount(len(devices))
        for row, link in enumerate(devices):
            values = (
                EQUIPMENT_LABELS.get(str(link["equipment_type"]), ""),
                str(link["equipment_no"]),
                str(link.get("model") or ""),
                str(link.get("comment") or ""),
                to_local_text(str(link.get("valid_from") or "")),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.UserRole, int(link["row_id"]))
                view.setItem(row, column, item)
        fit_columns(view)
        self.place_layout.addWidget(view, 1)

        buttons = QHBoxLayout()
        add_button = QPushButton("Добавить устройство")
        add_button.setObjectName("primary")
        add_button.clicked.connect(
            lambda: self._open_place_device_dialog(workplace_code)
        )
        remove_button = QPushButton("Удалить устройство из РМ")
        remove_button.setObjectName("danger")
        remove_button.clicked.connect(lambda: self._detach_workplace_device(view))
        buttons.addWidget(add_button)
        buttons.addWidget(remove_button)
        buttons.addStretch(1)
        self.place_layout.addLayout(buttons)

    def _open_place_device_dialog(self, workplace_code: str) -> None:
        """Добавляет ещё одно устройство на то же рабочее место."""
        dialog = LinkDialog(self.services, workplace_code, self)
        if dialog.exec_() == QDialog.Accepted:
            self.reload()

    # ------------------------------------------------------------------ #
    #  Обслуживание
    # ------------------------------------------------------------------ #
    def _fill_maintenance(self) -> None:
        """Журнал работ по устройству и кнопки управления."""
        if self.maintenance_layout is None:
            return
        _clear(self.maintenance_layout)
        jobs = self.services.maintenance.jobs(self.equipment_type, self.key)
        self.maintenance_layout.addWidget(
            QLabel(f"Записей об обслуживании: {len(jobs)}")
        )
        view = _table(
            ("Дата", "Работы", "Картридж", "Описание", "Исполнитель", "Стоимость"),
            self,
        )
        view.setRowCount(len(jobs))
        for row, job in enumerate(jobs):
            values = (
                str(job.get("job_date") or ""),
                str(job.get("kind_label") or ""),
                str(job.get("cartridge_model") or ""),
                str(job.get("description") or ""),
                str(job.get("performed_by") or ""),
                "" if job.get("cost") is None else f"{job['cost']:.2f}",
            )
            for column, value in enumerate(values):
                view.setItem(row, column, QTableWidgetItem(value))
        fit_columns(view)
        self.maintenance_layout.addWidget(view, 1)

        row = QHBoxLayout()
        add_button = QPushButton("Добавить работу")
        add_button.setObjectName("primary")
        add_button.clicked.connect(self._open_maintenance)
        row.addWidget(add_button)
        row.addStretch(1)
        self.maintenance_layout.addLayout(row)

    def _open_maintenance(self) -> None:
        """Открывает журнал работ для этого устройства."""
        if not self.equipment_type:
            return
        dialog = MaintenanceDialog(
            self.services,
            self.equipment_type,
            self.key,
            title=f"{ENTITY_LABELS.get(self.entity, '')} {self.key}",
            parent=self,
        )
        dialog.exec_()
        self.reload()

    def _open_transfer(self) -> None:
        """Увольнение или перевод сотрудника."""
        if self.entity != "users":
            return
        dialog = TransferDialog(self.services, self.key, self)
        dialog.exec_()
        self.reload()

    # ------------------------------------------------------------------ #
    #  Печатные документы
    # ------------------------------------------------------------------ #
    def _document_folder(self):
        """Каталог для печатных документов."""
        config = getattr(self.services, "config", None)
        return getattr(config, "export_dir", None)

    def _device_row(self, equipment_type: str, number: str) -> dict:
        """Данные устройства для документа: модель, серийный и РМ."""
        device = self.services.equipment_service(equipment_type).get_current(number) or {}
        placement = device.get("placement") or {}
        return {
            "type_label": EQUIPMENT_LABELS.get(equipment_type, equipment_type),
            "equipment_no": number,
            "model": device.get("model"),
            "serial_no": device.get("serial_no"),
            "workplace_code": placement.get("workplace_code"),
        }

    def _print_document(self) -> None:
        """Собирает и открывает печатный документ карточки."""
        folder = self._document_folder()
        if folder is None:
            QMessageBox.warning(self, "Документ", "Каталог выгрузки не задан.")
            return
        try:
            name, page = build_record_document(self.services, self.entity, self.key)
            path = write_document(folder / name, page)
        except (OSError, ValueError, CmdbError) as exc:
            QMessageBox.warning(self, "Документ", f"Не удалось подготовить документ:\n{exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _print_act(self, act_type: str) -> None:
        """Формирует акт приёма-передачи и открывает его в браузере."""
        folder = self._document_folder()
        if folder is None:
            QMessageBox.warning(self, "Акт", "Каталог выгрузки не задан.")
            return
        try:
            path = create_act_document(
                self.services, self.entity, self.key, act_type, folder
            )
        except (OSError, ValueError, RuntimeError, Exception) as exc:
            QMessageBox.warning(
                self, "Акт", f"Не удалось подготовить акт:\n{exc}"
            )
            return
        self.reload()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _detach_placement(self) -> None:
        """Снимает технику с рабочего места."""
        current = self._current() or {}
        placement = current.get("placement")
        if not placement:
            QMessageBox.information(self, "Снятие", "Техника не размещена на РМ.")
            return
        question = (
            f"Снять {self.key} с РМ {placement['workplace_code']}?\n"
            "История размещения сохранится."
        )
        if QMessageBox.question(self, "Снять размещение", question) != QMessageBox.Yes:
            return
        try:
            self.services.links.detach_by_row(
                int(placement["row_id"]), self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось снять", str(exc))
            return
        self.reload()

    def _detach_workplace_device(self, view: QTableWidget) -> None:
        """Снимает выбранное устройство с рабочего места."""
        selected = view.selectionModel().selectedRows()
        if not selected:
            QMessageBox.information(self, "Снятие", "Выберите технику в таблице.")
            return
        row = selected[0].row()
        type_item = view.item(row, 0)
        row_id = type_item.data(Qt.UserRole) if type_item is not None else None
        if row_id is None:
            return
        number = view.item(row, 1).text() if view.item(row, 1) else ""
        question = f"Снять {number} с РМ {self.key}?\nИстория сохранится."
        if QMessageBox.question(self, "Снять оборудование", question) != QMessageBox.Yes:
            return
        try:
            self.services.links.detach_by_row(int(row_id), self.services.user)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось снять", str(exc))
            return
        self.reload()
