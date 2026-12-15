"""
Учётные записи: список, роли и пароли.

Роль больше не лежит в config.json: её видно и меняет только администратор,
и хранится она в таблице `app_users` общей базы. Обычный пользователь здесь
может сменить только свой пароль.
"""
from __future__ import annotations

from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from utils.access import ROLES, ROLE_LABELS
from utils.errors import CmdbError
from ui.tablefit import fit_columns

#: Колонки списка: подпись и ключ.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("login", "Логин"),
    ("full_name", "ФИО"),
    ("department", "Подразделение"),
    ("role_label", "Роль"),
    ("active_label", "Вход"),
    ("state_label", "Состояние"),
    ("last_login", "Последний вход"),
)


class AccessDialog(QDialog):
    """Список учётных записей и действия администратора."""

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.auth = services.auth
        self.setWindowTitle("Пользователи и роли")
        self.resize(820, 460)
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ #
    #  Построение
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Логин, пароль и роль хранятся в базе данных, а не в config.json. "
            "Под этим логином записывается автор каждой правки. "
            "Роль «администратор» — всё; «редактор» — записи и связи; "
            "«просмотр» — только чтение."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.table = QTableWidget(0, len(COLUMNS), self)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setHorizontalHeaderLabels([label for _key, label in COLUMNS])
        root.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.add_button = QPushButton("Добавить…")
        self.add_button.setObjectName("primary")
        self.add_button.clicked.connect(self.add_user)
        self.password_button = QPushButton("Сменить пароль…")
        self.password_button.setObjectName("secondary")
        self.password_button.clicked.connect(self.reset_password)
        self.role_button = QPushButton("Сменить роль…")
        self.role_button.setObjectName("secondary")
        self.role_button.clicked.connect(self.change_role)
        self.active_button = QPushButton("Включить / отключить")
        self.active_button.setObjectName("secondary")
        self.active_button.clicked.connect(self.toggle_active)
        self.lock_button = QPushButton("Блокировка…")
        self.lock_button.setObjectName("secondary")
        self.lock_button.clicked.connect(self.toggle_lock)
        self.own_button = QPushButton("Свой пароль…")
        self.own_button.setObjectName("secondary")
        self.own_button.clicked.connect(self.change_own_password)
        self.keyword_button = QPushButton("Ключевое слово…")
        self.keyword_button.setObjectName("secondary")
        self.keyword_button.setToolTip(
            "Ключевое слово выбранного пользователя для сброса пароля"
        )
        self.keyword_button.clicked.connect(self.set_user_keyword)
        self.own_keyword_button = QPushButton("Своё ключевое слово…")
        self.own_keyword_button.setObjectName("secondary")
        self.own_keyword_button.setToolTip(
            "Ключевое слово для сброса своего пароля при входе"
        )
        self.own_keyword_button.clicked.connect(self.set_own_keyword)
        close_button = QPushButton("Закрыть")
        close_button.setObjectName("secondary")
        close_button.clicked.connect(self.accept)

        buttons.addWidget(self.add_button)
        buttons.addWidget(self.password_button)
        buttons.addWidget(self.role_button)
        buttons.addWidget(self.active_button)
        buttons.addWidget(self.lock_button)
        buttons.addWidget(self.own_button)
        buttons.addWidget(self.keyword_button)
        buttons.addWidget(self.own_keyword_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

        if not self.services.can_admin:
            for button in (self.add_button, self.password_button,
                           self.role_button, self.active_button,
                           self.lock_button, self.keyword_button):
                button.setEnabled(False)
            self.add_button.setToolTip("Доступно только администратору")

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает список учётных записей."""
        try:
            items = self.auth.list_users()
        except CmdbError as exc:
            QMessageBox.warning(self, "Учётные записи", str(exc))
            items = []
        self.items = items
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            values = dict(item)
            values["role_label"] = ROLE_LABELS.get(str(item["role"]), str(item["role"]))
            values["active_label"] = "разрешён" if item["is_active"] else "закрыт"
            if item.get("is_locked"):
                values["state_label"] = "заблокирована"
            elif int(item.get("must_change_password") or 0):
                values["state_label"] = "нужна смена пароля"
            else:
                values["state_label"] = ""
            values["last_login"] = str(item.get("last_login") or "")[:16].replace(
                "T", " "
            )
            for column, (name, _label) in enumerate(COLUMNS):
                self.table.setItem(
                    row, column, QTableWidgetItem(str(values.get(name) or ""))
                )
        fit_columns(self.table)

    def _selected(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(getattr(self, "items", [])):
            QMessageBox.information(self, "Учётные записи", "Выберите пользователя.")
            return None
        return self.items[row]

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def _ask_password(self, caption: str) -> str | None:
        """Запрашивает пароль дважды."""
        first, ok = QInputDialog.getText(
            self, caption, "Новый пароль:", QLineEdit.Password
        )
        if not ok or not first:
            return None
        second, ok = QInputDialog.getText(
            self, caption, "Повторите пароль:", QLineEdit.Password
        )
        if not ok:
            return None
        if first != second:
            QMessageBox.warning(self, caption, "Пароли не совпадают.")
            return None
        return str(first)

    def add_user(self) -> None:
        """Создаёт учётную запись."""
        login, ok = QInputDialog.getText(self, "Новая учётная запись", "Логин:")
        if not ok or not str(login).strip():
            return
        password = self._ask_password("Новая учётная запись")
        if password is None:
            return
        role_label, ok = QInputDialog.getItem(
            self,
            "Новая учётная запись",
            "Роль:",
            [label for _value, label in ROLES],
            0,
            False,
        )
        if not ok:
            return
        role = next(value for value, label in ROLES if label == role_label)
        full_name, ok = QInputDialog.getText(
            self, "Новая учётная запись", "ФИО (необязательно):"
        )
        if not ok:
            full_name = ""
        department, ok = QInputDialog.getText(
            self, "Новая учётная запись", "Подразделение (необязательно):"
        )
        if not ok:
            department = ""
        try:
            self.auth.add(str(login), password, role, str(full_name), str(department))
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось создать", str(exc))
            return
        self.refresh()

    def reset_password(self) -> None:
        """Задаёт новый пароль выбранному пользователю."""
        item = self._selected()
        if item is None:
            return
        password = self._ask_password(f"Пароль: {item['login']}")
        if password is None:
            return
        try:
            # Сброс администратором: при входе потребуется своя смена.
            self.auth.reset_password(int(item["id"]), password,
                                     actor=str(self.services.user))
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось сменить пароль", str(exc))
            return
        QMessageBox.information(
            self, "Пароль",
            "Пароль сброшен. При входе пользователь задаст свой пароль.",
        )
        self.refresh()

    def change_role(self) -> None:
        """Меняет роль выбранного пользователя."""
        item = self._selected()
        if item is None:
            return
        values = [value for value, _label in ROLES]
        labels = [label for _value, label in ROLES]
        index = values.index(str(item["role"])) if item["role"] in values else 0
        role_label, ok = QInputDialog.getItem(
            self, "Роль", "Новая роль:", labels, index, False
        )
        if not ok:
            return
        role = next(value for value, label in ROLES if label == role_label)
        try:
            self.auth.set_role(int(item["id"]), role)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось сменить роль", str(exc))
            return
        self.refresh()

    def toggle_active(self) -> None:
        """Закрывает или снова разрешает вход."""
        item = self._selected()
        if item is None:
            return
        active = not bool(item["is_active"])
        try:
            self.auth.set_active(int(item["id"]), active)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось изменить", str(exc))
            return
        self.refresh()

    def toggle_lock(self) -> None:
        """Блокирует или разблокирует выбранную учётную запись."""
        item = self._selected()
        if item is None:
            return
        try:
            if item.get("is_locked"):
                self.auth.unlock(int(item["id"]), actor=str(self.services.user))
            else:
                own = self.auth.row_of(str(self.services.user)) or {}
                self.auth.lock(int(item["id"]),
                               actor_id=int(own.get("id") or 0),
                               actor=str(self.services.user))
        except CmdbError as exc:
            QMessageBox.warning(self, "Блокировка", str(exc))
            return
        self.refresh()

    def _ask_keyword(self, caption: str) -> str | None:
        """Запрашивает ключевое слово для сброса пароля."""
        text, ok = QInputDialog.getText(
            self, caption, "Ключевое слово (его нужно ввести при сбросе):"
        )
        if not ok:
            return None
        return str(text or "")

    def set_user_keyword(self) -> None:
        """Администратор задаёт ключевое слово выбранному пользователю."""
        item = self._selected()
        if item is None:
            return
        keyword = self._ask_keyword(f"Ключевое слово: {item['login']}")
        if keyword is None:
            return
        try:
            self.auth.set_reset_keyword(
                str(item["login"]), keyword, actor=str(self.services.user)
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Ключевое слово", str(exc))
            return
        QMessageBox.information(
            self, "Ключевое слово",
            "Ключевое слово сохранено. Пользователь сможет сбросить пароль "
            "по нему на окне входа.",
        )

    def set_own_keyword(self) -> None:
        """Пользователь задаёт своё ключевое слово для сброса пароля."""
        login = str(self.services.user)
        keyword = self._ask_keyword("Своё ключевое слово")
        if keyword is None:
            return
        try:
            self.auth.set_reset_keyword(login, keyword, actor=login)
        except CmdbError as exc:
            QMessageBox.warning(self, "Ключевое слово", str(exc))
            return
        QMessageBox.information(
            self, "Ключевое слово", "Ключевое слово сохранено."
        )

    def change_own_password(self) -> None:
        """Пользователь меняет свой пароль: нужен старый."""
        login = str(self.services.user)
        old, ok = QInputDialog.getText(
            self, "Свой пароль", "Текущий пароль:", QLineEdit.Password
        )
        if not ok:
            return
        password = self._ask_password("Свой пароль")
        if password is None:
            return
        try:
            self.auth.change_own_password(login, str(old), password)
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось сменить пароль", str(exc))
            return
        QMessageBox.information(self, "Пароль", "Пароль изменён.")


__all__ = ["AccessDialog", "COLUMNS"]
