"""
Верхняя панель главного окна CMDB.

Слева — кнопка сворачивания меню и логотип CMDB, по центру — глобальный
поиск по существующему сервису `services.search`, справа — пользователь,
переключатель темы, обновление и основные действия (например, «Веб-сервер»).
"""
from __future__ import annotations

from PyQt5.QtCore import QEvent, QPoint, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import style
from ui.design import icons, theme
from ui.design.widgets import IconButton


class GlobalSearch(QWidget):
    """Глобальный поиск: поле ввода и список найденных объектов."""

    #: Пользователь нажал Enter: открыть полный поиск раздела.
    searchRequested = pyqtSignal(str)
    #: Выбран объект из списка: (сущность, ключ) — открыть карточку.
    openRequested = pyqtSignal(str, str)

    def __init__(self, services, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("global_search_box")
        self.services = services
        self.results: list[dict] = []
        self._popup_items: list[tuple[str, str]] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.edit = QLineEdit(self)
        self.edit.setObjectName("global_search")
        self.edit.setPlaceholderText(
            "Глобальный поиск: РМ, техника, пользователь, инвентарный номер…"
        )
        self.edit.setClearButtonEnabled(True)
        self.edit.setMinimumWidth(260)
        self.edit.setMaximumWidth(560)
        self.edit.returnPressed.connect(self._on_return)
        self.edit.textChanged.connect(self._on_text_changed)
        self.edit.installEventFilter(self)
        layout.addWidget(self.edit)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(lambda: self.run_search())

        # Подсказки — отдельное окно без захвата ввода. Qt.Popup забирает
        # клавиатуру и мышь, поэтому поле перестаёт принимать следующую
        # букву, а список выглядит «зависшим». Окно подсказок только
        # показывается поверх и не активируется: фокус остаётся в поле.
        self.popup = QListWidget(self)
        self.popup.setObjectName("search_popup")
        self.popup.setWindowFlags(
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowDoesNotAcceptFocus
        )
        self.popup.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.popup.setFocusPolicy(Qt.NoFocus)
        self.popup.setMouseTracking(True)
        self.popup.setUniformItemSizes(False)
        self.popup.itemClicked.connect(self._on_item_clicked)
        self.edit.installEventFilter(self)
        self.popup.hide()

        self.refresh_theme()

    # ------------------------------------------------------------------ #
    #  Поиск
    # ------------------------------------------------------------------ #
    def refresh_theme(self) -> None:
        """Обновляет иконку поиска при смене темы."""
        if getattr(self, "_search_action", None) is not None:
            self.edit.removeAction(self._search_action)
        self._search_action = self.edit.addAction(
            icons.get_icon("search"), QLineEdit.LeadingPosition
        )

    def _on_text_changed(self, text: str) -> None:
        if not str(text or "").strip():
            self._timer.stop()
            self.results = []
            self.hide_popup()
            return
        self._timer.start()

    def _on_return(self) -> None:
        """Enter: выбрать подсказку или открыть полный поиск с запросом."""
        current = self.popup.currentRow()
        if (
            self.popup.isVisible()
            and 0 <= current < len(self._popup_items)
        ):
            self.activate_result(current)
            return
        self._timer.stop()
        self.hide_popup()
        text = self.edit.text().strip()
        if text:
            self.searchRequested.emit(text)

    def run_search(self, text: str | None = None) -> list[dict]:
        """Ищет через существующий сервис поиска и обновляет подсказки."""
        query = self.edit.text().strip() if text is None else str(text).strip()
        if not query:
            self.results = []
            self.hide_popup()
            return []
        try:
            rows = self.services.search.search(
                query, "all", min(8, max(1, int(self.services.table_limit)))
            )
        except Exception:  # noqa: BLE001 - поиск не должен ронять окно
            rows = []
        self.results = list(rows or [])
        self._fill_popup()
        self._show_popup()
        return self.results

    def _fill_popup(self) -> None:
        self.popup.clear()
        self._popup_items = []
        self.popup.setCurrentRow(-1)
        if not self.results:
            empty = QListWidgetItem("Ничего не найдено")
            empty.setFlags(Qt.NoItemFlags)
            self.popup.addItem(empty)
            return
        for row in self.results:
            kind = str(row.get("kind") or row.get("entity") or "")
            key = str(row.get("key") or "")
            title = str(row.get("title") or "")
            details = str(row.get("details") or "")
            parts = [part for part in (kind, key) if part]
            label = " · ".join(parts)
            if title:
                label = f"{label} — {title}" if label else title
            item = QListWidgetItem(label)
            if details:
                item.setToolTip(details)
            self.popup.addItem(item)
            self._popup_items.append((str(row.get("entity") or ""), key))

    def _show_popup(self) -> None:
        width = max(self.edit.width(), 420)
        rows = min(max(self.popup.count(), 1), 8)
        row_height = 0
        if self.popup.count():
            row_height = self.popup.sizeHintForRow(0)
        height = rows * max(row_height, 34) + 16
        self.popup.resize(width, height)
        origin = self.edit.mapToGlobal(QPoint(0, self.edit.height() + 4))
        self.popup.move(origin)
        if not self.popup.isVisible():
            self.popup.show()
        self.popup.raise_()

    def hide_popup(self) -> None:
        self.popup.hide()

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        row = self.popup.row(item)
        if row < 0 or row >= len(self._popup_items):
            return
        self.activate_result(row)

    def activate_result(self, index: int) -> None:
        """Открывает результат поиска по номеру строки."""
        if index < 0 or index >= len(self._popup_items):
            return
        entity, key = self._popup_items[index]
        self.hide_popup()
        if entity and key:
            self.openRequested.emit(entity, key)

    def focus_search(self) -> None:
        """Фокус в поле глобального поиска с выделением текста."""
        self.edit.setFocus()
        self.edit.selectAll()

    def eventFilter(self, obj, event):  # noqa: N802 - имя из Qt
        if obj is self.edit:
            if event.type() == QEvent.KeyPress:
                if event.key() == Qt.Key_Escape:
                    if self.popup.isVisible():
                        self.hide_popup()
                        return True
                elif event.key() == Qt.Key_Down and self.popup.isVisible():
                    row = self.popup.currentRow()
                    last = max(0, len(self._popup_items) - 1)
                    self.popup.setCurrentRow(min(row + 1, last))
                    return True
                elif event.key() == Qt.Key_Up and self.popup.isVisible():
                    row = self.popup.currentRow()
                    self.popup.setCurrentRow(max(row - 1, 0))
                    return True
                elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
                    self._on_return()
                    return True
                elif event.key() == Qt.Key_Tab:
                    self.hide_popup()
            elif event.type() == QEvent.FocusOut:
                # Клик по подсказке не забирает фокус (окно неактивируемое),
                # поэтому уход фокуса из поля — это клик в другое место.
                QTimer.singleShot(0, self._hide_if_focus_lost)
        return super().eventFilter(obj, event)

    def _hide_if_focus_lost(self) -> None:
        """Скрывает подсказки, если фокус ушёл из поля поиска."""
        if not self.edit.hasFocus():
            self.hide_popup()


class TopBar(QFrame):
    """Верхняя панель: логотип, поиск, пользователь и переключатель темы."""

    sidebarToggleRequested = pyqtSignal()
    themeToggleRequested = pyqtSignal()
    searchRequested = pyqtSignal(str)
    openRequested = pyqtSignal(str, str)
    refreshRequested = pyqtSignal()

    def __init__(self, services, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("top_bar")
        self.services = services
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        self.toggle_button = IconButton(
            "panel-left-close", "Свернуть или развернуть боковое меню", self
        )
        self.toggle_button.clicked.connect(self.sidebarToggleRequested)
        layout.addWidget(self.toggle_button)

        # Логотип: иконка приложения и название CMDB.
        brand = QFrame(self)
        brand.setObjectName("topbar_brand")
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.setSpacing(8)
        self.logo_icon = QLabel(brand)
        self.logo_icon.setObjectName("topbar_logo_icon")
        self.logo_icon.setAlignment(Qt.AlignCenter)
        brand_layout.addWidget(self.logo_icon)
        brand_text = QVBoxLayout()
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(0)
        self.logo_label = QLabel("CMDB", brand)
        self.logo_label.setObjectName("topbar_logo_text")
        brand_text.addWidget(self.logo_label)
        brand_layout.addLayout(brand_text)
        layout.addWidget(brand)

        self.search = GlobalSearch(services, self)
        self.search.searchRequested.connect(self.searchRequested)
        self.search.openRequested.connect(self.openRequested)
        layout.addWidget(self.search, 1)

        # Текущий пользователь.
        user_chip = QFrame(self)
        user_chip.setObjectName("user_chip")
        user_layout = QHBoxLayout(user_chip)
        user_layout.setContentsMargins(4, 0, 4, 0)
        user_layout.setSpacing(8)
        self.user_icon = QLabel(user_chip)
        self.user_icon.setObjectName("topbar_user_icon")
        user_layout.addWidget(self.user_icon)
        names = QVBoxLayout()
        names.setContentsMargins(0, 0, 0, 0)
        names.setSpacing(0)
        self.user_name = QLabel(str(services.user), user_chip)
        self.user_name.setObjectName("user_name")
        names.addWidget(self.user_name)
        self.user_role = QLabel("", user_chip)
        self.user_role.setObjectName("user_role")
        names.addWidget(self.user_role)
        user_layout.addLayout(names)
        layout.addWidget(user_chip)

        self.theme_button = IconButton(
            "sun", "Переключить тему на светлую", self
        )
        self.theme_button.clicked.connect(self.themeToggleRequested)
        layout.addWidget(self.theme_button)

        self.refresh_button = IconButton(
            "refresh-cw", "Обновить данные (F5)", self
        )
        self.refresh_button.clicked.connect(self.refreshRequested)
        layout.addWidget(self.refresh_button)

        self._actions_layout = QHBoxLayout()
        self._actions_layout.setContentsMargins(0, 0, 0, 0)
        self._actions_layout.setSpacing(8)
        layout.addLayout(self._actions_layout)

        self._theme_id = theme.current_theme_id()
        self.set_theme(self._theme_id)
        self.refresh_theme()

    def add_action(self, widget: QWidget) -> None:
        """Добавляет основное действие в правую часть панели."""
        self._actions_layout.addWidget(widget)

    def set_user(self, login: str, role_label: str = "") -> None:
        """Обновляет имя и роль текущего пользователя."""
        self.user_name.setText(str(login or ""))
        self.user_role.setText(str(role_label or ""))

    def set_theme(self, theme_id: str) -> None:
        """Показывает на кнопке темы иконку и подсказку целевой темы."""
        self._theme_id = "light" if str(theme_id) == "light" else "dark"
        if self._theme_id == "dark":
            self.theme_button.set_icon("sun", "Переключить тему на светлую")
        else:
            self.theme_button.set_icon("moon", "Переключить тему на тёмную")

    def set_sidebar_collapsed(self, collapsed: bool) -> None:
        """Меняет иконку кнопки сворачивания меню."""
        if collapsed:
            self.toggle_button.set_icon(
                "panel-left-open", "Развернуть боковое меню"
            )
        else:
            self.toggle_button.set_icon(
                "panel-left-close", "Свернуть боковое меню"
            )

    def refresh_theme(self) -> None:
        """Перечитывает иконки панели при смене темы."""
        self._apply_logo()
        self.user_icon.setPixmap(icons.icon_pixmap("user", 20))
        self.search.refresh_theme()
        self.toggle_button.refresh_theme()
        self.theme_button.refresh_theme()
        self.refresh_button.refresh_theme()
        self.set_theme(theme.current_theme_id())

    def _apply_logo(self) -> None:
        # Логотип как у карточки «Всего оборудования»: цвет зависит от темы.
        self.logo_icon.setPixmap(icons.icon_pixmap("boxes", 26))


__all__ = ["GlobalSearch", "TopBar"]
