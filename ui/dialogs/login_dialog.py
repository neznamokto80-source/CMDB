"""
Вход в приложение по логину и паролю.

Логин и роль берутся из таблицы `app_users` общей базы. Конфиг роль больше
не задаёт: правка config.json не делает человека администратором. Автор
каждой правки в журнале — это логин, под которым выполнен вход.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ui.design.widgets import set_state
from utils.errors import CmdbError


class LoginDialog(QDialog):
    """Логин и пароль; после успешного входа — запись пользователя."""

    def __init__(self, auth, parent=None, config=None):
        super().__init__(parent)
        self.auth = auth
        self.config = config
        #: Заполняется после успешного входа: {login, role, department, ...}.
        self.user: dict | None = None
        #: True — пользователь изменил БД; приложение откроет её заново.
        self.database_changed = False
        self.setWindowTitle("Вход в CMDB")
        self.setMinimumWidth(420)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Первый вход: логин admin, поле пароля пустое. После входа задайте "
            "пароль в «Файл → Пользователи и роли → Изменить…».\n"
            "Забыли пароль? Ключевое слово задаётся в «Пользователи и роли → "
            "Изменить…», затем нажмите «Забыли пароль?» здесь.\n"
            "Роль (администратор, редактор, просмотр) хранится в базе и "
            "определяет доступные действия. Пять неудачных попыток подряд "
            "закрывают вход на 15 минут."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        root.addWidget(hint)

        form = QFormLayout()
        self.login_edit = QLineEdit()
        self.login_edit.setPlaceholderText("логин")
        form.addRow("Логин", self.login_edit)

        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.setPlaceholderText("пароль")
        form.addRow("Пароль", self.password_edit)
        root.addLayout(form)

        self.error_label = QLabel("")
        self.error_label.setObjectName("hint")
        set_state(self.error_label, "error")
        root.addWidget(self.error_label)

        links = QHBoxLayout()
        self.forgot_button = QPushButton("Забыли пароль?")
        self.forgot_button.setObjectName("secondary")
        self.forgot_button.setToolTip(
            "Сбросить пароль по ключевому слову"
        )
        self.forgot_button.clicked.connect(self.open_reset)
        self.database_button = QPushButton("База данных…")
        self.database_button.setObjectName("secondary")
        self.database_button.setToolTip(
            "Выбрать базу данных и настроить подключение "
            "(SQLite, PostgreSQL, MSSQL, Oracle)"
        )
        self.database_button.clicked.connect(self.open_database)
        self.database_button.setEnabled(self.config is not None)
        links.addWidget(self.forgot_button)
        links.addWidget(self.database_button)
        links.addStretch(1)
        root.addLayout(links)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Войти")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Выход")
        buttons.accepted.connect(self.try_login)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.password_edit.returnPressed.connect(self.try_login)
        self.login_edit.returnPressed.connect(self.password_edit.setFocus)

    def try_login(self) -> None:
        """Проверяет пару логин/пароль. Ошибка не закрывает окно."""
        from utils.errors import RoleRetiredError

        try:
            user = self.auth.authenticate(
                self.login_edit.text(), self.password_edit.text()
            )
        except RoleRetiredError as exc:
            self.error_label.setText(str(exc))
            self.password_edit.clear()
            self.password_edit.setFocus()
            QMessageBox.warning(self, "Вход", str(exc))
            return
        if user is None:
            self.error_label.setText("Неверный логин или пароль.")
            self.password_edit.clear()
            self.password_edit.setFocus()
            QMessageBox.warning(self, "Вход", "Неверный логин или пароль.")
            return
        self.user = user
        self.accept()

    def open_database(self) -> None:
        """Меню выбора БД и настроек подключения."""
        if self.config is None:
            return
        from ui.dialogs.database_dialog import DatabaseDialog
        dialog = DatabaseDialog(self.config, self)
        if dialog.exec_() == QDialog.Accepted:
            self.database_changed = True
            self.accept()

    def open_reset(self) -> None:
        """Сброс забытого пароля по ключевому слову."""
        dialog = PasswordResetDialog(
            self.auth, login=self.login_edit.text().strip(), parent=self
        )
        if dialog.exec_() == QDialog.Accepted:
            self.login_edit.setText(dialog.login)
            self.password_edit.clear()
            self.password_edit.setFocus()
            self.error_label.setText("Пароль сброшен. Войдите с новым паролем.")


class PasswordResetDialog(QDialog):
    """Сброс пароля по логину, ключевому слову и новому паролю."""

    def __init__(self, auth, login: str = "", parent=None):
        super().__init__(parent)
        self.auth = auth
        self.login = login
        self.setWindowTitle("Сброс пароля по ключевому слову")
        self.setMinimumWidth(420)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)
        hint = QLabel(
            "Введите логин, ключевое слово (его задают в «Пользователи и "
            "роли») и новый пароль. Пароль сразу станет действующим."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        root.addWidget(hint)
        form = QFormLayout()
        self.login_edit = QLineEdit(self.login)
        self.login_edit.setPlaceholderText("логин")
        form.addRow("Логин", self.login_edit)
        self.keyword_edit = QLineEdit()
        self.keyword_edit.setPlaceholderText("ключевое слово")
        form.addRow("Ключевое слово", self.keyword_edit)
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        form.addRow("Новый пароль", self.password_edit)
        self.repeat_edit = QLineEdit()
        self.repeat_edit.setEchoMode(QLineEdit.Password)
        form.addRow("Повторите пароль", self.repeat_edit)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        buttons.button(QDialogButtonBox.Ok).setText("Сбросить пароль")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.try_reset)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def try_reset(self) -> None:
        """Проверяет данные и сбрасывает пароль. Ошибка не закрывает окно."""
        login = self.login_edit.text().strip()
        keyword = self.keyword_edit.text()
        first = self.password_edit.text()
        second = self.repeat_edit.text()
        if not login:
            QMessageBox.warning(self, "Сброс пароля", "Укажите логин.")
            return
        if first != second:
            QMessageBox.warning(self, "Сброс пароля", "Пароли не совпадают.")
            return
        try:
            self.auth.reset_password_by_keyword(login, keyword, first)
        except CmdbError as exc:
            QMessageBox.warning(self, "Сброс пароля", str(exc))
            return
        self.login = login.lower()
        QMessageBox.information(
            self, "Сброс пароля",
            "Пароль сброшен. Войдите с новым паролем.",
        )
        self.accept()


def force_password_change(auth, user: dict) -> bool:
    """Требует сменить пароль при первом входе или после сброса.

    Пока пароль не сменён, работа закрыта: так требует политика. Возвращает
    True, если пароль задан или смена не нужна.
    """
    flags = auth.password_state(user)
    if not (flags.get("must_change_password") or flags.get("password_expired")):
        return True
    reason = ("Пароль сброшен или ещё не задан." if flags.get("must_change_password")
              else "Срок действия пароля истёк.")
    QMessageBox.information(
        None, "Смена пароля",
        reason + " Задайте свой пароль: без этого работа недоступна.",
    )
    while True:
        first, ok = QInputDialog.getText(
            None, "Смена пароля", "Новый пароль:", QLineEdit.Password
        )
        if not ok:
            return False
        second, ok = QInputDialog.getText(
            None, "Смена пароля", "Повторите пароль:", QLineEdit.Password
        )
        if not ok:
            return False
        if str(first) != str(second):
            QMessageBox.warning(None, "Смена пароля", "Пароли не совпадают.")
            continue
        try:
            auth.change_own_password(str(user["login"]), "", str(first),
                                     force=True)
        except CmdbError as exc:
            QMessageBox.warning(None, "Смена пароля", str(exc))
            continue
        return True


__all__ = ["LoginDialog", "PasswordResetDialog", "force_password_change"]
