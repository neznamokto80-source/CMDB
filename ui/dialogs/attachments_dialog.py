"""
Окно вложений записи.

Показывает файлы, приложенные к записи. «Добавить» копирует файл в каталог
рядом с базой, «Открыть» запускает его в программе по умолчанию, «Удалить»
убирает и строку, и файл.
"""
from __future__ import annotations

from PyQt5.QtCore import QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from services import antivirus
from utils.errors import CmdbError
from utils.fields import ENTITY_LABELS
from ui.tablefit import fit_columns

#: Колонки: подпись и ключ строки вложения.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("file_name", "Файл"),
    ("caption", "Подпись"),
    ("size_text", "Размер"),
    ("created_by", "Кто"),
    ("created_text", "Когда"),
    ("av_label", "Проверка"),
)


class AttachmentsDialog(QDialog):
    """Вложения одной записи."""

    def __init__(self, services, entity: str, key: str, parent=None):
        super().__init__(parent)
        self.services = services
        self.entity = entity
        self.key = str(key or "").strip()
        label = ENTITY_LABELS.get(entity, "Запись")
        self.setWindowTitle(f"Вложения: {label} {self.key}")
        self.resize(760, 420)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        hint = QLabel(
            "Файлы хранятся в каталоге attachments рядом с базой данных. "
            "В записи остаётся имя файла и подпись."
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
        self.table.doubleClicked.connect(lambda _index: self.open_selected())
        root.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        add_button = QPushButton("Добавить…")
        add_button.setObjectName("primary")
        add_button.clicked.connect(self.add_file)
        open_button = QPushButton("Открыть")
        open_button.setObjectName("secondary")
        open_button.clicked.connect(self.open_selected)
        remove_button = QPushButton("Удалить")
        remove_button.setObjectName("secondary")
        remove_button.clicked.connect(self.remove_selected)
        close_button = QPushButton("Закрыть")
        close_button.setObjectName("secondary")
        close_button.clicked.connect(self.reject)
        buttons.addWidget(add_button)
        buttons.addWidget(open_button)
        buttons.addWidget(remove_button)
        value = getattr(self.services, "can_admin", False)
        allowed = value() if callable(value) else bool(value)
        if allowed:
            rescan_button = QPushButton("Проверить снова")
            rescan_button.setObjectName("secondary")
            rescan_button.clicked.connect(self.rescan_attachments)
            buttons.addWidget(rescan_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

    # ------------------------------------------------------------------ #
    #  Данные
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        """Перечитывает список вложений."""
        try:
            items = self.services.attachments.list(self.entity, self.key)
        except CmdbError as exc:
            QMessageBox.warning(self, "Вложения", str(exc))
            items = []
        self.items = items
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            values = dict(item)
            size = values.get("size")
            values["size_text"] = (
                f"{int(size) / 1024:.0f} КБ" if size else ""
            )
            values["created_text"] = str(values.get("created_at") or "")[:16].replace(
                "T", " "
            )
            values["av_label"] = antivirus.STATUS_LABELS.get(
                str(values.get("av_status") or ""), "не проверен"
            )
            for column, (name, _label) in enumerate(COLUMNS):
                self.table.setItem(
                    row, column, QTableWidgetItem(str(values.get(name) or ""))
                )
        fit_columns(self.table)

    def _selected(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(getattr(self, "items", [])):
            return None
        return self.items[row]

    # ------------------------------------------------------------------ #
    #  Действия
    # ------------------------------------------------------------------ #
    def add_file(self) -> None:
        """Копирует выбранный файл в каталог вложений."""
        chosen, _filter = QFileDialog.getOpenFileName(
            self,
            "Приложить файл",
            "",
            "Документы и изображения (*.pdf *.png *.jpg *.jpeg *.doc *.docx "
            "*.xls *.xlsx *.ods *.txt *.zip);;Все файлы (*)",
        )
        if not chosen:
            return
        try:
            self.services.attachments.add(
                self.entity, self.key, chosen, user=self.services.user
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Вложение не добавлено", str(exc))
            return
        self.refresh()

    def open_selected(self) -> None:
        """Открывает файл вложения программой по умолчанию."""
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Вложения", "Выберите вложение.")
            return
        try:
            path = self.services.attachments.path(int(item["attachment_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Вложение", str(exc))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def rescan_attachments(self) -> None:
        """Повторно проверяет вложения со статусом «не проверен»."""
        try:
            result = self.services.attachments.rescan()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Проверка вложений", str(exc))
            return
        checked = int(result.get("checked", 0) or 0)
        clean = int(result.get("clean", 0) or 0)
        infected = int(result.get("infected", 0) or 0)
        pending = int(result.get("pending", result.get("remaining", 0)) or 0)
        QMessageBox.information(
            self,
            "Проверка вложений",
            f"Проверено: {checked}\n"
            f"Чистых: {clean}\n"
            f"Заражённых: {infected}\n"
            f"Осталось непроверенными: {pending}",
        )
        self.refresh()

    def remove_selected(self) -> None:
        """Удаляет выбранное вложение."""
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Вложения", "Выберите вложение.")
            return
        if QMessageBox.question(
            self,
            "Удаление вложения",
            f"Удалить файл «{item['file_name']}»?",
        ) != QMessageBox.Yes:
            return
        try:
            self.services.attachments.remove(int(item["attachment_id"]))
        except CmdbError as exc:
            QMessageBox.warning(self, "Вложение", str(exc))
            return
        self.refresh()


__all__ = ["AttachmentsDialog", "COLUMNS"]
