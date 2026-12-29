"""Администрирование ITSM: рабочие группы, SLA, подразделения и локации."""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from services import AppServices
from services.itsm_service import PRIORITY_LABELS, TICKET_TYPES
from utils.errors import CmdbError
from ui.design.widgets import FlowLayout


class GroupsSlaTab(QWidget):
    """Рабочие группы с составом участников и правила SLA."""

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        self.tabs = QTabWidget(self)
        root.addWidget(self.tabs)
        self._build_groups()
        self._build_sla()
        self.refresh()

    def _build_groups(self) -> None:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        row_container = QWidget(page)
        row = FlowLayout(row_container, margin=0, spacing=6)
        self.group_combo = QComboBox()
        self.group_combo.currentIndexChanged.connect(self._fill_members)
        add_group = QPushButton("Новая группа")
        add_group.clicked.connect(self._add_group)
        remove_group = QPushButton("Удалить группу")
        remove_group.clicked.connect(self._delete_group)
        row.addWidget(QLabel("Группа:"))
        row.addWidget(self.group_combo, 1)
        row.addWidget(add_group)
        row.addWidget(remove_group)
        layout.addWidget(row_container)
        self.members = QTableWidget(0, 3, self)
        self.members.setHorizontalHeaderLabels(["Логин", "ФИО", "Руководитель"])
        self.members.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.members.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.members, 1)
        row2_container = QWidget(page)
        row2 = FlowLayout(row2_container, margin=0, spacing=6)
        self.user_combo = QComboBox()
        self.lead_check = QPushButton("Руководитель: нет")
        self.lead_check.setCheckable(True)
        add_member = QPushButton("Добавить участника")
        add_member.clicked.connect(self._add_member)
        remove_member = QPushButton("Убрать участника")
        remove_member.clicked.connect(self._remove_member)
        row2.addWidget(self.user_combo, 1)
        row2.addWidget(self.lead_check)
        row2.addWidget(add_member)
        row2.addWidget(remove_member)
        layout.addWidget(row2_container)
        self.tabs.addTab(page, "Рабочие группы")

    def _build_sla(self) -> None:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        self.sla = QTableWidget(0, 6, self)
        self.sla.setHorizontalHeaderLabels([
            "Тип", "Приоритет", "Реакция, мин", "Решение, мин",
            "Действует", "Описание",
        ])
        self.sla.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.sla.cellClicked.connect(self._pick_sla)
        layout.addWidget(self.sla, 1)
        row_container = QWidget(page)
        row = FlowLayout(row_container, margin=0, spacing=6)
        self.sla_type = QComboBox()
        for code in TICKET_TYPES:
            self.sla_type.addItem(code, code)
        self.sla_priority = QComboBox()
        for code, label in PRIORITY_LABELS.items():
            self.sla_priority.addItem(label, code)
        self.sla_response = QLineEditNumber(240)
        self.sla_resolution = QLineEditNumber(1440)
        self.sla_description = QLineEdit()
        self.sla_description.setPlaceholderText("Описание правила SLA")
        save = QPushButton("Сохранить правило")
        save.clicked.connect(self._save_sla)
        row.addWidget(self.sla_type)
        row.addWidget(self.sla_priority)
        row.addWidget(self.sla_response)
        row.addWidget(self.sla_resolution)
        row.addWidget(self.sla_description, 1)
        row.addWidget(save)
        layout.addWidget(row_container)
        self.tabs.addTab(page, "Правила SLA")

    def refresh(self) -> None:
        itsm = self.services.itsm
        current = self.group_combo.currentData()
        self.group_combo.blockSignals(True)
        self.group_combo.clear()
        for group in itsm.list_groups():
            self.group_combo.addItem(group["name"], int(group["group_id"]))
        index = self.group_combo.findData(current)
        if index >= 0:
            self.group_combo.setCurrentIndex(index)
        self.group_combo.blockSignals(False)
        self.user_combo.clear()
        for user in itsm.available_users():
            self.user_combo.addItem(
                user.get("full_name") or user["login"], int(user["app_user_id"])
            )
        self._fill_members()
        rules = itsm.list_sla_rules()
        self.sla.setRowCount(len(rules))
        for row, item in enumerate(rules):
            values = [
                item["ticket_type"], item["priority"],
                item["response_minutes"], item["resolution_minutes"],
                "да" if int(item.get("active") or 0) else "нет",
                item.get("description") or "",
            ]
            for col, value in enumerate(values):
                self.sla.setItem(row, col, QTableWidgetItem(str(value)))

    def _fill_members(self) -> None:
        group_id = self.group_combo.currentData()
        if not group_id:
            self.members.setRowCount(0)
            return
        members = self.services.itsm.group_members(int(group_id))
        self.members.setRowCount(len(members))
        for row, item in enumerate(members):
            values = [item["login"], item.get("full_name") or "",
                      "да" if int(item.get("is_lead") or 0) else "нет"]
            for col, value in enumerate(values):
                self.members.setItem(row, col, QTableWidgetItem(str(value)))

    def _run(self, action) -> None:
        try:
            action()
        except CmdbError as exc:
            QMessageBox.warning(self, "ITSM", str(exc))
            return
        self.refresh()

    def _add_group(self) -> None:
        name, ok = QInputDialog.getText(self, "Рабочая группа", "Название:")
        if not ok or not name.strip():
            return
        code, ok = QInputDialog.getText(self, "Рабочая группа", "Код:")
        if not ok or not code.strip():
            code = name.strip()[:10].upper()
        self._run(lambda: self.services.itsm.create_group(
            code.strip(), name.strip()
        ))

    def _delete_group(self) -> None:
        group_id = self.group_combo.currentData()
        if group_id:
            self._run(lambda: self.services.itsm.delete_group(int(group_id)))

    def _add_member(self) -> None:
        group_id = self.group_combo.currentData()
        user_id = self.user_combo.currentData()
        if not group_id or not user_id:
            return
        self._run(lambda: self.services.itsm.add_member(
            int(group_id), int(user_id), self.lead_check.isChecked()
        ))

    def _remove_member(self) -> None:
        group_id = self.group_combo.currentData()
        row = self.members.currentRow()
        if not group_id or row < 0:
            return
        login = self.members.item(row, 0).text()
        users = self.services.itsm.available_users()
        match = next((u for u in users if u["login"] == login), None)
        if match:
            self._run(lambda: self.services.itsm.remove_member(
                int(group_id), int(match["app_user_id"])
            ))

    def _pick_sla(self, row: int, _column: int) -> None:
        """Заполняет поля формы по выбранной строке правила SLA."""
        def cell(column: int) -> str:
            item = self.sla.item(row, column)
            return item.text() if item is not None else ""
        index = self.sla_type.findData(cell(0))
        if index >= 0:
            self.sla_type.setCurrentIndex(index)
        index = self.sla_priority.findData(cell(1))
        if index >= 0:
            self.sla_priority.setCurrentIndex(index)
        self.sla_response.setText(cell(2))
        self.sla_resolution.setText(cell(3))
        self.sla_description.setText(cell(5))

    def _save_sla(self) -> None:
        description = self.sla_description.text().strip()
        self._run(lambda: self.services.itsm.save_sla_rule(
            str(self.sla_type.currentData()), str(self.sla_priority.currentData()),
            self.sla_response.number(), self.sla_resolution.number(), True,
            description=description,
        ))


class QLineEditNumber(QLineEdit):
    """Поле для минут SLA."""

    def __init__(self, value: int, parent=None):
        super().__init__(str(value), parent)
        self.setMaximumWidth(80)

    def number(self) -> int:
        try:
            return int(self.text().strip())
        except ValueError:
            return 0



class DepartmentDialog(QDialog):
    """Добавление и изменение подразделения с выбором родителя."""

    def __init__(self, services, item: dict | None = None, parent_id=None,
                 parent=None):
        super().__init__(parent)
        self.services = services
        self.item = item
        self.setWindowTitle(
            "Изменение подразделения" if item else "Новое подразделение"
        )
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        from PyQt5.QtWidgets import QFormLayout

        form = QFormLayout()
        self.name_edit = QLineEdit(self)
        self.code_edit = QLineEdit(self)
        self.parent_combo = QComboBox(self)
        self.parent_combo.addItem("Без родителя", None)
        excluded = set()
        if item is not None:
            excluded.add(int(item["department_id"]))
            excluded.update(
                self.services.organization.descendants(
                    "departments", int(item["department_id"])
                )
            )
        self._fill_parents(self.services.organization.department_tree(),
                           excluded, 0)
        if item is not None:
            self.name_edit.setText(str(item.get("name") or ""))
            self.code_edit.setText(str(item.get("code") or ""))
        if parent_id is not None:
            index = self.parent_combo.findData(int(parent_id))
            if index >= 0:
                self.parent_combo.setCurrentIndex(index)
        elif item is not None and item.get("parent_id") is not None:
            index = self.parent_combo.findData(int(item["parent_id"]))
            if index >= 0:
                self.parent_combo.setCurrentIndex(index)

        form.addRow("Название *", self.name_edit)
        form.addRow("Код", self.code_edit)
        form.addRow("Родитель", self.parent_combo)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Сохранить")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _fill_parents(self, nodes, excluded, level) -> None:
        for node in nodes or []:
            ident = int(node["department_id"])
            if ident in excluded:
                continue
            prefix = "  " * level
            self.parent_combo.addItem(
                f"{prefix}{node.get('name') or ''}", ident
            )
            self._fill_parents(node.get("children") or [], excluded, level + 1)

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.information(self, "Подразделение",
                                   "Укажите название подразделения.")
            return
        code = self.code_edit.text().strip()
        parent_id = self.parent_combo.currentData()
        try:
            if self.item is None:
                self.services.organization.create_department(name, code, parent_id)
            else:
                self.services.organization.update_department(
                    int(self.item["department_id"]), name, code, parent_id
                )
        except CmdbError as exc:
            QMessageBox.warning(self, "Подразделение", str(exc))
            return
        self.accept()


class OrgTab(QWidget):
    """Дерево подразделений и локаций с добавлением и удалением."""

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.addWidget(QLabel("Подразделения:"))
        self.dep_tree = QTreeWidget()
        self.dep_tree.setHeaderLabels(["Название", "Код"])
        root.addWidget(self.dep_tree, 1)
        dep_row_container = QWidget(self)
        dep_row = FlowLayout(dep_row_container, margin=0, spacing=6)
        self.dep_name = QLineEdit()
        self.dep_name.setPlaceholderText("Новое подразделение")
        self.dep_code = QLineEdit()
        self.dep_code.setPlaceholderText("Код")
        add_dep = QPushButton("Добавить подразделение…")
        add_dep.clicked.connect(self._add_dep)
        edit_dep = QPushButton("Изменить выбранное…")
        edit_dep.clicked.connect(self._edit_dep)
        del_dep = QPushButton("Удалить выбранное")
        del_dep.clicked.connect(self._del_dep)
        dep_row.addWidget(self.dep_name)
        dep_row.addWidget(self.dep_code)
        dep_row.addWidget(add_dep)
        dep_row.addWidget(edit_dep)
        dep_row.addWidget(del_dep)
        root.addWidget(dep_row_container)

        root.addWidget(QLabel("Локации:"))
        self.loc_tree = QTreeWidget()
        self.loc_tree.setHeaderLabels(["Название", "Тип"])
        root.addWidget(self.loc_tree, 1)
        loc_row_container = QWidget(self)
        loc_row = FlowLayout(loc_row_container, margin=0, spacing=6)
        self.loc_name = QLineEdit()
        self.loc_name.setPlaceholderText("Новая локация")
        self.loc_type = QLineEdit("room")
        self.loc_type.setMaximumWidth(90)
        add_loc = QPushButton("Добавить в выбранный узел")
        add_loc.clicked.connect(self._add_loc)
        del_loc = QPushButton("Удалить выбранное")
        del_loc.clicked.connect(self._del_loc)
        loc_row.addWidget(self.loc_name)
        loc_row.addWidget(self.loc_type)
        loc_row.addWidget(add_loc)
        loc_row.addWidget(del_loc)
        root.addWidget(loc_row_container)
        self.refresh()

    def refresh(self) -> None:
        org = self.services.organization
        self._fill_tree(self.dep_tree, org.department_tree(),
                        "department_id", "code")
        self._fill_tree(self.loc_tree, org.location_tree(),
                        "location_id", "location_type")

    def _fill_tree(self, widget: QTreeWidget, nodes: list[dict],
                   id_key: str, extra_key: str) -> None:
        widget.clear()

        def add(parent, items: list[dict]) -> None:
            for node in items:
                item = QTreeWidgetItem(
                    [str(node.get("name") or ""), str(node.get(extra_key) or "")]
                )
                item.setData(0, Qt.UserRole, int(node[id_key]))
                if parent is None:
                    widget.addTopLevelItem(item)
                else:
                    parent.addChild(item)
                add(item, node.get("children") or [])

        add(None, nodes)
        widget.expandAll()

    def _selected(self, widget: QTreeWidget) -> int | None:
        item = widget.currentItem()
        return int(item.data(0, Qt.UserRole)) if item else None

    def _run(self, action) -> None:
        try:
            action()
        except CmdbError as exc:
            QMessageBox.warning(self, "Подразделения и локации", str(exc))
            return
        self.refresh()

    def _add_dep(self) -> None:
        parent = self._selected(self.dep_tree)
        dialog = DepartmentDialog(self.services, None, parent_id=parent, parent=self)
        if dialog.exec_() == DepartmentDialog.Accepted:
            self.refresh()

    def _edit_dep(self) -> None:
        ident = self._selected(self.dep_tree)
        if ident is None:
            QMessageBox.information(self, "Подразделения",
                                   "Выберите подразделение.")
            return
        item = self.services.organization.get_department(ident)
        dialog = DepartmentDialog(self.services, item, parent=self)
        if dialog.exec_() == DepartmentDialog.Accepted:
            self.refresh()

    def _del_dep(self) -> None:
        ident = self._selected(self.dep_tree)
        if ident:
            self._run(lambda: self.services.organization.delete_department(ident))

    def _add_loc(self) -> None:
        name = self.loc_name.text().strip()
        if not name:
            return
        parent = self._selected(self.loc_tree)
        self._run(lambda: self.services.organization.create_location(
            name, self.loc_type.text().strip() or "room", parent
        ))
        self.loc_name.clear()

    def _del_loc(self) -> None:
        ident = self._selected(self.loc_tree)
        if ident:
            self._run(lambda: self.services.organization.delete_location(ident))
