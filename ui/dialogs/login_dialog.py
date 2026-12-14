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
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from utils.errors import CmdbError


class LoginDialog(QDialog):
    """Логин и пароль; после успешного входа — запись пользователя."""

    def __init__(self, auth, parent=None):
        super().__init__(parent)
        self.auth = auth
        #: Заполняется после успешного входа: {login, role, department, ...}.
        self.user: dict | None = None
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
            "пароль: «Файл → Пользователи и роли → Свой пароль».\n"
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
        self.error_label.setStyleSheet("color: #d20f39;")
        root.addWidget(self.error_label)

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
        user = self.auth.authenticate(
            self.login_edit.text(), self.password_edit.text()
        )
        if user is None:
            self.error_label.setText("Неверный логин или пароль.")
            self.password_edit.clear()
            self.password_edit.setFocus()
            QMessageBox.warning(self, "Вход", "Неверный логин или пароль.")
            return
        self.user = user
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


__all__ = ["LoginDialog", "force_password_change"]
