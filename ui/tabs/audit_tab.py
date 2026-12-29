"""Вкладка «Журнал изменений»: кто, когда и что изменил."""
from __future__ import annotations

from html import escape

from PyQt5.QtCore import QSortFilterProxyModel, Qt, pyqtSignal
from PyQt5.QtGui import QTextDocument
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QStyledItemDelegate,
    QApplication,
    QComboBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QStyle,
    QStyleOptionViewItem,
    QTableView,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)
from PyQt5.QtCore import QRectF, QSize


from services import AppServices
from ui.design import theme as theme_module
from ui.design.widgets import Card, EmptyState, FlowLayout, PageHeader, make_button
from ui.models.audit_model import AuditModel
from ui.widgets.search_widget import SearchLineEdit
from utils.export import default_name, export_csv
from utils.paths import app_dir
from ui.tablefit import fit_columns

#: Раздел карточки по имени таблицы в журнале.
AUDIT_ENTITY_MAP = {
    "workplaces": "workplaces",
    "users": "users",
    "computers": "computers",
    "laptops": "laptops",
    "printers": "printers",
    "monitors": "monitors",
    "phones": "phones",
    "workplace_equipment": "links",
    "user_equipment": "assignments",
}
#: Вид техники в таблице devices и раздел интерфейса.
DEVICE_TYPE_ENTITIES = {
    "pc": "computers",
    "laptop": "laptops",
    "printer": "printers",
    "monitor": "monitors",
    "phone": "phones",
}

# Таблицы, по которым можно фильтровать журнал.
AUDIT_TABLES = (
    ("", "Все объекты"),
    ("workplaces", "Рабочие места"),
    ("computers", "ПК"),
    ("printers", "Принтеры"),
    ("monitors", "Мониторы"),
    ("workplace_equipment", "Связи"),
)


class AuditSummaryDelegate(QStyledItemDelegate):
    """Рисует поле «Что изменилось»: старое значение приглушённым цветом."""

    def _html(self, text: str) -> str:
        muted = theme_module.color_hex("text_muted")
        lines = []
        for line in str(text or "").splitlines():
            if " → " in line:
                left, new_value = line.rsplit(" → ", 1)
                if ": " in left:
                    field_name, old_value = left.split(": ", 1)
                    lines.append(
                        f"{escape(field_name)}: "
                        f"<span style='color:{muted}'>{escape(old_value)}</span> → "
                        f"{escape(new_value)}"
                    )
                else:
                    lines.append(escape(line))
            else:
                lines.append(escape(line))
        return "<br>".join(lines)

    def paint(self, painter, option, index):

        text = index.data(Qt.DisplayRole) or ""
        html = self._html(str(text))
        document = QTextDocument()
        document.setHtml(html)
        document.setTextWidth(max(1, option.rect.width()))

        painter.save()
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        QApplication.style().drawControl(
            QStyle.CE_ItemViewItem, opt, painter
        )
        painter.translate(opt.rect.topLeft())
        document.drawContents(
            painter, QRectF(0, 0, opt.rect.width(), opt.rect.height())
        )
        painter.restore()

    def sizeHint(self, option, index):
        text = index.data(Qt.DisplayRole) or ""
        html = self._html(str(text))
        document = QTextDocument()
        document.setHtml(html)
        width = option.rect.width() if option.rect.width() > 0 else 320
        document.setTextWidth(width)
        return QSize(int(document.idealWidth()), int(document.size().height()) + 6)


class AuditTab(QWidget):
    """Просмотр audit_log с фильтрами и выгрузкой."""

    #: Двойной клик: раздел и ключ записи.
    openRequested = pyqtSignal(str, str)

    def __init__(self, services: AppServices, config=None, parent=None):
        super().__init__(parent)
        self.services = services
        self.config = config
        self.model = AuditModel(services.audit, services.table_limit)
        self.proxy = QSortFilterProxyModel(self)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.page_header = PageHeader(
            "История изменений", "Кто, когда и что изменил", self
        )
        root.addWidget(self.page_header)

        row_container = QWidget(self)
        row = FlowLayout(row_container, margin=0, spacing=8)
        self.table_combo = QComboBox(self)
        for value, label in AUDIT_TABLES:
            self.table_combo.addItem(label, value)
        self.table_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        row.addWidget(self.table_combo)

        self.search = SearchLineEdit("Фильтр по ключу (коду РМ или номеру)…")
        self.search.setMinimumWidth(280)
        self.search.searchTriggered.connect(lambda _text: self.refresh())
        row.addWidget(self.search, 1)

        self.device_edit = QLineEdit(self)
        self.device_edit.setPlaceholderText("ID устройства")
        self.device_edit.setMaximumWidth(120)
        self.device_edit.setToolTip(
            "Показать только действия с техникой по её ID"
        )
        self.device_edit.returnPressed.connect(self.refresh)
        self.device_edit.editingFinished.connect(self.refresh)
        row.addWidget(self.device_edit)

        export_button = make_button("Экспорт CSV", "secondary", parent=self)
        export_button.clicked.connect(self.export_csv)
        row.addWidget(export_button)
        root.addWidget(row_container)

        table_card = Card(self)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)
        table_layout.setSpacing(6)

        self.view = QTableView(self)
        self.view.setObjectName("history_view")
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseInsensitive)
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setWordWrap(True)
        self.view.setShowGrid(False)
        self.view.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        summary_column = next(
            (i for i, column in enumerate(self.model.COLUMNS)
             if column.attr == "summary"),
            None,
        )
        if summary_column is not None:
            self.view.setItemDelegateForColumn(
                summary_column, AuditSummaryDelegate(self.view)
            )
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.view.doubleClicked.connect(self._open_row)
        table_layout.addWidget(self.view, 1)

        self.empty_state = EmptyState("Записей в журнале нет.", table_card)
        self.empty_state.setVisible(False)
        table_layout.addWidget(self.empty_state)

        root.addWidget(table_card, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        root.addWidget(self.hint)

    def refresh(self) -> None:
        """Перечитывает журнал с учётом фильтров."""
        device_text = self.device_edit.text().strip()
        device_id = int(device_text) if device_text.isdigit() else None
        self.model.refresh(
            str(self.table_combo.currentData() or ""),
            self.search.text().strip(),
            device_id,
        )
        fit_columns(self.view)
        self.hint.setText(
            f"Записей в выборке: {self.model.rowCount()}. "
            "История значений хранится в версиях, журнал фиксирует действия."
        )
        if hasattr(self, "empty_state"):
            self.empty_state.setVisible(self.model.rowCount() == 0)

    def _open_row(self, index) -> None:
        """Двойной клик открывает карточку записи из журнала."""
        source = self.proxy.mapToSource(index)
        row = source.row()
        if not 0 <= row < len(self.model.rows):
            return
        item = self.model.rows[row]
        table = str(item.get("table_name") or "")
        key = str(item.get("business_key") or "")
        if not key:
            return
        entity = AUDIT_ENTITY_MAP.get(table, "")
        if table == "devices":
            entity = self._device_entity(key)
        if entity:
            self.openRequested.emit(entity, key)

    def _device_entity(self, inventory_no: str) -> str:
        """Раздел техники по инвентарному номеру."""
        try:
            row = self.services.database.query_one(
                "SELECT device_type FROM devices WHERE inventory_no = ?",
                (inventory_no,),
            )
        except Exception:  # noqa: BLE001 - журнал не должен падать
            return ""
        if row is None:
            return ""
        return DEVICE_TYPE_ENTITIES.get(str(row["device_type"] or ""), "")

    def export_csv(self) -> None:
        """Выгрузка журнала в CSV."""
        rows = self.model.rows
        if not rows:
            QMessageBox.information(self, "Экспорт", "Нет данных для выгрузки.")
            return
        columns = [
            ("changed_at", "Когда"),
            ("table_name", "Объект"),
            ("business_key", "Ключ"),
            ("action", "Действие"),
            ("changed_by", "Кто"),
            ("summary", "Что изменилось"),
        ]
        folder = self.config.export_dir if self.config is not None else app_dir() / "exports"
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Экспорт журнала",
            str(folder / default_name("audit", "csv")),
            "CSV (*.csv)",
        )
        if not path:
            return
        delimiter = self.config.csv_delimiter if self.config is not None else ";"
        encoding = self.config.csv_encoding if self.config is not None else "utf-8-sig"
        try:
            count = export_csv(path, columns, rows, delimiter, encoding)
        except OSError as exc:
            QMessageBox.critical(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(
            self, "Экспорт завершён", f"Строк выгружено: {count}\n{path}"
        )

    def refresh_theme(self) -> None:
        """Обновляет элементы после смены темы."""
        if hasattr(self, "page_header"):
            self.page_header.refresh_theme()


__all__ = ["AuditTab"]
