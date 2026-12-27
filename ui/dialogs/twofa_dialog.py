"""Диалог двухфакторной аутентификации (TOTP)."""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from services import totp
from utils.qr import qr_pixmap, qr_available


class TwoFactorDialog(QDialog):
    """Включение, подтверждение и управление 2FA для учётной записи."""

    def __init__(self, services, login: str, parent=None):
        super().__init__(parent)
        self.services = services
        self.auth = services.auth
        self.login = str(login or "")
        self._secret = ""
        self._recovery = []
        self.setWindowTitle("Двойная аутентификация")
        self.resize(520, 620)
        self._build()
        self._refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        self.qr_label = QLabel("")
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setMinimumSize(180, 180)
        root.addWidget(self.qr_label)

        self.secret_label = QLabel("")
        self.secret_label.setWordWrap(True)
        self.secret_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.secret_label)

        form = QFormLayout()
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("6 цифр из приложения")
        form.addRow("Код", self.code_edit)
        root.addLayout(form)

        btns = QHBoxLayout()
        self.setup_btn = QPushButton("Включить")
        self.confirm_btn = QPushButton("Подтвердить")
        self.regenerate_btn = QPushButton("Перевыпустить коды")
        self.disable_btn = QPushButton("Выключить")
        self.copy_btn = QPushButton("Скопировать секрет")
        for button in (self.setup_btn, self.confirm_btn, self.regenerate_btn,
                       self.disable_btn, self.copy_btn):
            btns.addWidget(button)
        root.addLayout(btns)

        self.recovery_edit = QTextEdit()
        self.recovery_edit.setReadOnly(True)
        self.recovery_edit.setVisible(False)
        root.addWidget(self.recovery_edit)

        self.setup_btn.clicked.connect(self._setup)
        self.confirm_btn.clicked.connect(self._confirm)
        self.regenerate_btn.clicked.connect(self._regenerate)
        self.disable_btn.clicked.connect(self._disable)
        self.copy_btn.clicked.connect(self._copy_secret)

    def _row(self):
        return self.auth.row_of(self.login)

    def _refresh(self) -> None:
        row = self._row() or {}
        enabled = bool(int(row.get("totp_enabled") or 0))
        confirmed = str(row.get("totp_confirmed_at") or "")
        if enabled:
            self.status.setText(
                f"2FA включена. Подтверждена: {confirmed or '—'}"
            )
        else:
            self.status.setText("2FA выключена.")
        self.setup_btn.setEnabled(not enabled)
        self.confirm_btn.setEnabled(bool(self._secret))
        self.regenerate_btn.setEnabled(enabled)
        self.disable_btn.setEnabled(enabled)
        self.copy_btn.setEnabled(bool(self._secret))
        if self._secret:
            self.secret_label.setText(f"Секрет: {self._secret}")
            if qr_available():
                pixmap = qr_pixmap(
                    totp.otpauth_url(self._secret, self.login), size=180
                )
                self.qr_label.setPixmap(pixmap)
            else:
                self.qr_label.setText("segno недоступен")
        else:
            self.secret_label.setText("")
            self.qr_label.setPixmap(QPixmap())
        if self._recovery:
            self.recovery_edit.setVisible(True)
            self.recovery_edit.setPlainText("\n".join(self._recovery))
        else:
            self.recovery_edit.setVisible(False)

    def _setup(self) -> None:
        result = self.auth.setup_totp(self.login)
        self._secret = str(result.get("secret") or "")
        self._recovery = []
        self._refresh()

    def _confirm(self) -> None:
        code = self.code_edit.text().strip()
        codes = self.auth.confirm_totp(self.login, code)
        if codes is None:
            QMessageBox.warning(self, "2FA", "Неверный код.")
            return
        self._secret = ""
        self._recovery = list(codes)
        QMessageBox.information(
            self, "2FA", "2FA включена. Сохраните коды восстановления."
        )
        self._refresh()

    def _regenerate(self) -> None:
        code = self.code_edit.text().strip()
        if not self.auth.verify_totp(self.login, code):
            QMessageBox.warning(self, "2FA", "Неверный код.")
            return
        codes = self.auth.regenerate_recovery_codes(self.login)
        self._recovery = list(codes or [])
        QMessageBox.information(self, "2FA", "Коды восстановления перевыпущены.")
        self._refresh()

    def _disable(self) -> None:
        code = self.code_edit.text().strip()
        if not self.auth.verify_totp(self.login, code):
            QMessageBox.warning(self, "2FA", "Неверный код.")
            return
        answer = QMessageBox.question(
            self, "2FA", "Выключить двухфакторную аутентификацию?"
        )
        if answer != QMessageBox.Yes:
            return
        self.auth.disable_totp(self.login, actor=self.login)
        self._secret = ""
        self._recovery = []
        QMessageBox.information(self, "2FA", "2FA выключена.")
        self._refresh()

    def _copy_secret(self) -> None:
        from PyQt5.QtWidgets import QApplication

        if self._secret:
            QApplication.clipboard().setText(self._secret)


# Aliases for tests/imports.
TotpDialog = TwoFactorDialog
TOTPDialog = TwoFactorDialog
TwoFactorAuthDialog = TwoFactorDialog
