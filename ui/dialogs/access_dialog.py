"""
Учётные записи: список, роли, пароли и настройки пользователей.

Роль больше не лежит в config.json: её видно и меняет только администратор,
и хранится она в таблице `app_users` общей базы. Обычный пользователь здесь
видит только список.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QFrame,
)

from utils.access import ROLES, ROLE_LABELS
from utils.errors import CmdbError
from ui.design.widgets import set_state
from ui.dialogs.changes_dialog import (
    ReviewField,
    diff_fields,
    review_changes,
    snapshot,
)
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


class UserEditDialog(QDialog):
    """Создание и изменение пользователя в одном окне."""

    def __init__(self, services, item: dict | None = None, parent=None):
        super().__init__(parent)
        self.services = services
        self.auth = services.auth
        self.item = item
        self.user_id = int(item["id"]) if item else None
        self.setWindowTitle(
            f"Изменение пользователя: {item['login']}"
            if item else "Новая учётная запись"
        )
        self.resize(520, 620)
        self._build_ui()
        self._fill()
        self._update_password_state()
        self._initial_values = snapshot(self._review_fields())

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        group = QGroupBox("Пользователь")
        form = QFormLayout(group)
        form.setContentsMargins(16, 12, 16, 12)
        form.setSpacing(8)

        self.login_edit = QLineEdit()
        self.login_edit.setPlaceholderText("латиница, цифры, точка, дефис")
        self.login_edit.textChanged.connect(self._update_password_state)
        form.addRow("Логин *", self.login_edit)

        self.full_name_edit = QLineEdit()
        form.addRow("ФИО", self.full_name_edit)

        self.department_edit = QLineEdit()
        form.addRow("Подразделение", self.department_edit)

        self.role_combo = QComboBox()
        for value, label in ROLES:
            self.role_combo.addItem(label, value)
        form.addRow("Роль", self.role_combo)

        self.active_check = QCheckBox("Вход разрешён")
        self.active_check.setChecked(True)
        form.addRow("", self.active_check)

        self.allow_reset_check = QCheckBox(
            "Разрешить одноразовый сброс пароля администратором"
        )
        self.allow_reset_check.setChecked(True)
        self.allow_reset_check.setToolTip(
            "Администратор может выдать временный пароль без ключевого слова. "
            "При входе пользователь обязан сменить пароль."
        )
        form.addRow("", self.allow_reset_check)

        self.keyword_edit = QLineEdit()
        self.keyword_edit.setPlaceholderText(
            "не короче 3 символов; пусто — не менять"
        )
        self.keyword_hint = QLabel("")
        self.keyword_hint.setObjectName("hint")
        self.keyword_hint.setWordWrap(True)
        form.addRow("Ключевое слово", self.keyword_edit)
        form.addRow("", self.keyword_hint)

        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.setPlaceholderText("новый пароль")
        self.password_edit.textChanged.connect(self._update_password_state)
        form.addRow("Пароль", self.password_edit)

        self.repeat_edit = QLineEdit()
        self.repeat_edit.setEchoMode(QLineEdit.Password)
        self.repeat_edit.setPlaceholderText("повторите пароль")
        self.repeat_edit.textChanged.connect(self._update_password_state)
        form.addRow("Повторите пароль", self.repeat_edit)

        self.no_password_check = QCheckBox(
            "Оставить без пароля (вход с пустым паролем)"
        )
        self.no_password_check.toggled.connect(self._update_password_state)
        form.addRow("", self.no_password_check)

        self.password_status = QLabel("")
        self.password_status.setWordWrap(True)
        form.addRow("", self.password_status)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(group)
        root.addWidget(scroll, 1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        save = self.buttons.button(QDialogButtonBox.Ok)
        save.setText("Сохранить")
        save.setObjectName("primary")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        self.buttons.accepted.connect(self.review)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)

    def _fill(self) -> None:
        if not self.item:
            self.login_edit.setFocus()
            return
        row = self.auth.get(self.user_id) or self.item
        self.login_edit.setText(str(row.get("login") or ""))
        self.login_edit.setReadOnly(True)
        self.login_edit.setToolTip("Логин существующей записи не меняется.")
        self.full_name_edit.setText(str(row.get("full_name") or ""))
        self.department_edit.setText(str(row.get("department") or ""))
        index = self.role_combo.findData(str(row.get("role") or "viewer"))
        self.role_combo.setCurrentIndex(index if index >= 0 else 0)
        self.active_check.setChecked(bool(row.get("is_active")))
        allow = row.get("allow_admin_reset")
        self.allow_reset_check.setChecked(True if allow is None else bool(int(allow)))
        if self.auth.has_reset_keyword(str(row.get("login") or "")):
            self.keyword_hint.setText(
                "Ключевое слово задано. Оставьте поле пустым, чтобы не менять."
            )
        else:
            self.keyword_hint.setText(
                "Ключевое слово не задано. Его можно задать здесь."
            )

    def _is_single_mode(self) -> bool:
        if self.user_id is None:
            return not self.auth.policy_required(adding=True)
        return not self.auth.policy_required(user_id=self.user_id)

    def _password_problem(self) -> str:
        """Текст ошибки пароля для живого показа (пусто — всё верно)."""
        adding = self.user_id is None
        password = self.password_edit.text()
        if not adding and not password:
            return ""
        if not self._is_single_mode() and not password:
            return "Укажите пароль: действует парольная политика."
        login = self.login_edit.text().strip().lower()
        problems = self.auth.password_errors(
            password, login, adding=adding, user_id=self.user_id
        )
        if problems:
            return "; ".join(problems)
        return ""

    def _update_password_state(self, *_args) -> None:
        adding = self.user_id is None
        single = self._is_single_mode()
        self.no_password_check.setVisible(not adding and single)
        if self.no_password_check.isChecked():
            self.password_edit.setEnabled(False)
            self.repeat_edit.setEnabled(False)
            self.password_status.setText(
                "Пароль не задан: вход с пустым паролем разрешён."
            )
            set_state(self.password_status, "ok")
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(True)
            return
        self.password_edit.setEnabled(True)
        self.repeat_edit.setEnabled(True)

        password = self.password_edit.text()
        repeat = self.repeat_edit.text()
        problem = self._password_problem()
        if not adding and not password:
            if single:
                self.password_status.setText(
                    "Пока пользователь один: пароль может быть простым или "
                    "пустым. Пустое поле пароль не меняет."
                )
            else:
                self.password_status.setText(
                    "Оставьте пустым, чтобы не менять пароль."
                )
            set_state(self.password_status, "muted")
        elif problem:
            self.password_status.setText("Пароль не подходит: " + problem)
            set_state(self.password_status, "error")
        elif password != repeat:
            self.password_status.setText("Пароли не совпадают.")
            set_state(self.password_status, "error")
        else:
            if single:
                self.password_status.setText(
                    "Пароль подходит. Пока пользователь один, политика не "
                    "требуется."
                )
            else:
                self.password_status.setText("Пароль подходит.")
            set_state(self.password_status, "ok")
        save = self.buttons.button(QDialogButtonBox.Ok)
        invalid = bool(problem) or (
            password != repeat and (bool(password) or bool(repeat))
        ) or (adding and not single and not password)
        save.setEnabled(not invalid)

    def _validate_keyword(self) -> str | None:
        keyword = self.keyword_edit.text().strip()
        if keyword and len(keyword) < 3:
            QMessageBox.warning(
                self, "Проверьте данные",
                "Ключевое слово: не короче 3 символов.",
            )
            return None
        return keyword

    def _review_fields(self) -> list[ReviewField]:
        """Поля учётной записи для окна изменений."""
        return [
            ReviewField("login", "Логин", widget=self.login_edit),
            ReviewField("full_name", "ФИО", widget=self.full_name_edit),
            ReviewField("department", "Подразделение", widget=self.department_edit),
            ReviewField("role", "Роль", widget=self.role_combo),
            ReviewField("active", "Вход разрешён", widget=self.active_check),
            ReviewField("allow_reset", "Сброс пароля",
                        widget=self.allow_reset_check),
            ReviewField("keyword", "Ключевое слово",
                        widget=self.keyword_edit, secret=True),
            ReviewField("password", "Пароль",
                        widget=self.password_edit, secret=True),
            ReviewField("no_password", "Без пароля",
                        widget=self.no_password_check),
        ]

    def review(self) -> None:
        """Показывает изменения и сохраняет после подтверждения."""
        changes = diff_fields(self._review_fields(), self._initial_values)
        if review_changes(self, changes):
            self._save()

    def _save(self) -> None:
        login = self.login_edit.text().strip().lower()
        if not login:
            QMessageBox.warning(self, "Проверьте данные", "Укажите логин.")
            return
        password = self.password_edit.text()
        repeat = self.repeat_edit.text()
        if not self.no_password_check.isChecked():
            if password != repeat:
                QMessageBox.warning(
                    self, "Проверьте данные", "Пароли не совпадают."
                )
                return
            problem = self._password_problem()
            if problem:
                QMessageBox.warning(self, "Проверьте данные", problem)
                return
        keyword = self._validate_keyword()
        if keyword is None:
            return
        role = str(self.role_combo.currentData() or "viewer")
        author = str(self.services.user)
        try:
            if self.user_id is None:
                self.auth.add(
                    login,
                    password,
                    role,
                    self.full_name_edit.text(),
                    self.department_edit.text(),
                    actor=author,
                    allow_admin_reset=self.allow_reset_check.isChecked(),
                    reset_keyword=keyword,
                )
            else:
                row = self.auth.get(self.user_id) or self.item or {}
                self.auth.update_user(
                    self.user_id,
                    self.full_name_edit.text(),
                    self.department_edit.text(),
                    role=role,
                    is_active=self.active_check.isChecked(),
                    allow_admin_reset=self.allow_reset_check.isChecked(),
                    actor=author,
                )
                if keyword:
                    self.auth.set_reset_keyword(
                        str(row.get("login") or login), keyword, actor=author
                    )
                if self.no_password_check.isChecked():
                    self.auth.set_password(
                        self.user_id, "", actor=author, force_change=False
                    )
                elif password:
                    self.auth.set_password(
                        self.user_id, password, actor=author, force_change=True
                    )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось сохранить", str(exc))
            return
        self.accept()


class AccessDialog(QDialog):
    """Список учётных записей и действия администратора."""

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.auth = services.auth
        self.setWindowTitle("Пользователи и роли")
        self.resize(860, 460)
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
            "«просмотр» — только чтение. Кнопки действий активны после "
            "выбора пользователя."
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
        self.table.itemSelectionChanged.connect(self._update_buttons)
        root.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.add_button = QPushButton("Добавить…")
        self.add_button.setObjectName("primary")
        self.add_button.clicked.connect(self.add_user)
        self.edit_button = QPushButton("Изменить…")
        self.edit_button.setObjectName("secondary")
        self.edit_button.clicked.connect(self.edit_user)
        self.password_button = QPushButton("Сменить пароль…")
        self.password_button.setObjectName("secondary")
        self.password_button.clicked.connect(self.reset_password)
        self.twofa_button = QPushButton("Сбросить 2FA")
        self.twofa_button.setObjectName("secondary")
        self.twofa_button.clicked.connect(self.reset_twofa)
        self.database_button = QPushButton("База данных…")
        self.database_button.setObjectName("secondary")
        self.database_button.setToolTip(
            "Выбрать базу данных и настроить подключение"
        )
        self.database_button.clicked.connect(self.open_database_settings)
        self.lock_button = QPushButton("Блокировать / разблокировать")
        self.lock_button.setObjectName("secondary")
        self.lock_button.clicked.connect(self.toggle_lock)
        self.active_button = QPushButton("Включить / отключить")
        self.active_button.setObjectName("secondary")
        self.active_button.clicked.connect(self.toggle_active)
        close_button = QPushButton("Закрыть")
        close_button.setObjectName("secondary")
        close_button.clicked.connect(self.accept)

        buttons.addWidget(self.add_button)
        buttons.addWidget(self.edit_button)
        buttons.addWidget(self.password_button)
        buttons.addWidget(self.twofa_button)
        buttons.addWidget(self.database_button)
        buttons.addWidget(self.lock_button)
        buttons.addWidget(self.active_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

        self.action_buttons = (
            self.edit_button, self.password_button, self.twofa_button,
            self.lock_button, self.active_button,
        )
        if not self.services.can_admin:
            self.add_button.setEnabled(False)
            self.add_button.setToolTip("Доступно только администратору")
            self.database_button.setEnabled(False)
            self.database_button.setToolTip("Доступно только администратору")
        self._update_buttons()

    def open_database_settings(self) -> None:
        """Меню выбора БД и настройки подключения."""
        if not self.services.can_admin:
            return
        config = getattr(self.services, "config", None)
        if config is None:
            return
        from ui.dialogs.database_dialog import DatabaseDialog
        dialog = DatabaseDialog(config, self)
        if dialog.exec_() == QDialog.Accepted:
            QMessageBox.information(
                self, "База данных",
                "Настройки сохранены. Перезапустите приложение, чтобы "
                "открыть выбранную базу.",
            )

    def _update_buttons(self) -> None:
        """Кнопки действий активны только при выбранном пользователе."""
        selected = self.table.currentRow() >= 0 and bool(
            self.table.selectionModel().selectedRows()
        )
        allowed = bool(self.services.can_admin) and selected
        for button in self.action_buttons:
            button.setEnabled(allowed)
            if not self.services.can_admin:
                button.setToolTip("Доступно только администратору")
            elif not selected:
                button.setToolTip("Сначала выберите пользователя")
            else:
                button.setToolTip("")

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
        self.table.blockSignals(True)
        self.table.clearSelection()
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
        self.table.setCurrentCell(-1, -1)
        self.table.blockSignals(False)
        self._update_buttons()

    def _selected(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(getattr(self, "items", [])):
            return None
        return self.items[row]

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def add_user(self) -> None:
        """Создаёт учётную запись в окне редактирования."""
        dialog = UserEditDialog(self.services, None, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()

    def edit_user(self) -> None:
        """Открывает окно изменения выбранного пользователя."""
        item = self._selected()
        if item is None:
            return
        dialog = UserEditDialog(self.services, item, self)
        if dialog.exec_() == QDialog.Accepted:
            self.refresh()

    def reset_password(self) -> None:
        """Выдаёт выбранному пользователю одноразовый временный пароль."""
        item = self._selected()
        if item is None:
            return
        if not item.get("allow_admin_reset", 1):
            QMessageBox.information(
                self, "Сброс пароля",
                "Сброс пароля администратором отключён в настройках "
                "пользователя.",
            )
            return
        try:
            temporary = self.auth.reset_password_once(
                int(item["id"]), actor=str(self.services.user)
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Не удалось сменить пароль", str(exc))
            return
        box = QMessageBox(self)
        box.setWindowTitle("Одноразовый пароль")
        box.setIcon(QMessageBox.Information)
        box.setText(
            f"Временный пароль для {item['login']}: {temporary}\n\n"
            "Покажите его пользователю. При входе он обязан задать свой "
            "пароль. Пароль показывается один раз."
        )
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.exec_()
        self.refresh()

    def reset_twofa(self) -> None:
        """Сбрасывает 2FA выбранной учётной записи (только администратор)."""
        item = self._selected()
        if item is None:
            return
        answer = QMessageBox.question(
            self, "Сброс 2FA",
            f"Сбросить двухфакторную аутентификацию для {item['login']}?",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.auth.reset_totp(
                int(item["id"]), actor=str(self.services.user)
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Сброс 2FA", str(exc))
            return
        self.refresh()

    def toggle_active(self) -> None:
        """Закрывает или снова разрешает вход."""
        item = self._selected()
        if item is None:
            return
        active = not bool(item["is_active"])
        try:
            self.auth.set_active(
                int(item["id"]), active, actor=str(self.services.user)
            )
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
                self.auth.lock(
                    int(item["id"]),
                    actor_id=int(own.get("id") or 0),
                    actor=str(self.services.user),
                )
        except CmdbError as exc:
            QMessageBox.warning(self, "Блокировка", str(exc))
            return
        self.refresh()


__all__ = ["AccessDialog", "COLUMNS", "UserEditDialog"]
