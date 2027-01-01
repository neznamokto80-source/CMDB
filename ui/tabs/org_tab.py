"""Вкладка «Подразделения и локации» (вынесена из ITSM-вкладки)."""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from services import AppServices
from utils.errors import CmdbError
from ui.design.widgets import FlowLayout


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
