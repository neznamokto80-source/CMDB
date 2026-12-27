"""
Справка приложения: три вкладки.

  * «Локальная версия» — работа в программе на своём компьютере;
  * «Веб версия» — как настроить и запустить сервер для браузера;
  * «Разработчик» — автор, контакты, репозиторий.

Открывается по F1 и из меню «Справка». Версия программы показывается только
здесь — в заголовке окна и имени файла EXE её нет.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap, QRegion
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from gui.version import APP_NAME, APP_VERSION
from ui.design import theme as design_theme
from ui.design.theme import theme_manager
from ui.widgets.tabs import ProjectTabWidget
from utils.paths import app_dir


class _AvatarLabel(QWidget):
    """Круглый аватар с акцентной рамкой (цвета из QSS темы)."""

    def __init__(self, image_path, accent: str = "", parent=None):
        super().__init__(parent)
        self.setFixedSize(150, 150)
        self.setObjectName("avatar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        inner = QLabel(self)
        inner.setObjectName("avatar_fallback")
        inner.setGeometry(3, 3, 144, 144)
        inner.setAlignment(Qt.AlignCenter)
        inner.setMask(QRegion(0, 0, 144, 144, QRegion.Ellipse))
        image = QPixmap(str(image_path)) if image_path.exists() else QPixmap()
        if not image.isNull():
            scaled = image.scaled(
                144, 144, Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation,
            )
            x = max(0, (scaled.width() - 144) // 2)
            y = max(0, (scaled.height() - 144) // 2)
            inner.setPixmap(scaled.copy(x, y, 144, 144))
        else:  # pragma: no cover - файл есть в проекте
            inner.setText("CMDB")


from utils.help_text import (
    GUIDE_HTML,
    PORTAL_HTML as PORTAL_GUIDE_HTML,
    WEB_HTML,
)


class HelpDialog(QDialog):
    """Справка: руководство и сведения о разработчике."""

    def __init__(self, parent=None, services=None, can_admin=None):
        if not isinstance(parent, QWidget) and hasattr(parent, "can_admin"):
            services = parent
            parent = None
        super().__init__(parent)
        if services is None and parent is not None and hasattr(parent, "services"):
            services = parent.services
        if can_admin is None:
            if services is not None:
                can_admin = bool(getattr(services, "can_admin", True))
            else:
                can_admin = True
        self._can_admin = bool(can_admin)
        self.setWindowTitle(f"Справка — {APP_NAME}")
        self.resize(920, 680)
        self.setMinimumSize(720, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self._browsers: list[tuple[QTextBrowser, str]] = []
        self.contacts_label: QLabel | None = None
        self.tabs = ProjectTabWidget(self)
        self.tabs.addTab(self._build_guide(), "Локальная версия")
        if self._can_admin:
            self.tabs.addTab(self._build_web(), "Веб версия")
        self.tabs.addTab(self._build_portal(), "Портал заявителя")
        self.tabs.addTab(self._build_developer(), "Разработчик")
        layout.addWidget(self.tabs, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.button(QDialogButtonBox.Close).setText("Закрыть")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._apply_docs_theme()
        theme_manager().themeChanged.connect(self.refresh_theme)

    # ------------------------------------------------------------------ #
    #  Вкладки
    # ------------------------------------------------------------------ #
    def _css(self) -> str:
        """Оформление текста из токенов текущей темы."""
        current = design_theme.palette()
        return f"""
        body {{ color: {current.text}; font-size: 13px; line-height: 1.5; }}
        h1 {{ color: {current.accent}; font-size: 22px; margin-bottom: 4px; }}
        h2 {{ color: {current.accent}; font-size: 16px; margin-top: 18px; }}
        p.lead {{ color: {current.text_muted}; font-size: 13px; }}
        code {{ background: {current.code_bg}; padding: 1px 4px; }}
        pre {{ background: {current.code_bg}; padding: 8px; }}
        li {{ margin-bottom: 4px; }}
        """

    def _apply_docs_theme(self) -> None:
        """Перерисовывает текстовые вкладки под текущую тему."""
        css = self._css()
        for browser, page_html in self._browsers:
            browser.document().setDefaultStyleSheet(css)
            browser.setHtml(page_html)

    def refresh_theme(self, *_args) -> None:
        """Обновляет цвета уже открытой справки после смены темы."""
        self._apply_docs_theme()
        if self.contacts_label is not None:
            self.contacts_label.setText(self._contacts_html())
        design_theme.repolish(self)

    def _build_guide(self) -> QWidget:
        """Вкладка «Руководство» с версией программы."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)

        version = QLabel(f"{APP_NAME} — версия {APP_VERSION}")
        version.setObjectName("hint")
        layout.addWidget(version)

        browser = QTextBrowser(page)
        browser.setOpenExternalLinks(True)
        self._browsers.append((browser, GUIDE_HTML))
        layout.addWidget(browser, 1)
        return page

    def _build_web(self) -> QWidget:
        """Вкладка «Веб версия»: настройка и запуск сервера."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)

        version = QLabel(f"{APP_NAME} — веб-версия, каталог web/")
        version.setObjectName("hint")
        layout.addWidget(version)

        browser = QTextBrowser(page)
        browser.setOpenExternalLinks(True)
        self._browsers.append((browser, WEB_HTML))
        layout.addWidget(browser, 1)
        return page

    def _build_portal(self) -> QWidget:
        """Вкладка «Портал заявителя»: инструкция для пользователя портала."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)

        version = QLabel(f"{APP_NAME} — портал самообслуживания")
        version.setObjectName("hint")
        layout.addWidget(version)

        browser = QTextBrowser(page)
        browser.setOpenExternalLinks(True)
        self._browsers.append((browser, PORTAL_GUIDE_HTML))
        layout.addWidget(browser, 1)
        return page

    def _contacts_html(self) -> str:
        """Контакты разработчика с акцентным цветом текущей темы."""
        current = design_theme.palette()
        accent = current.accent
        link = f"color:{accent}; text-decoration:none;"
        return (
            f"<p style='margin:4px 0'>"
            f"<span style='color:{accent}'>Telegram:</span> <b>@BDV_80</b></p>"
            f"<p style='margin:4px 0'><span style='color:{accent}'>Почта:</span> "
            f"<a href='mailto:beregovoid80@gmail.com' style='{link}'>"
            "beregovoid80@gmail.com</a></p>"
            f"<p style='margin:8px 0 2px 0; color:{accent}'>Репозиторий:</p>"
            f"<p style='margin:2px 0'><a href='https://github.com/neznamokto80-source/CMDB'"
            f" style='{link}'>github.com/neznamokto80-source/CMDB</a></p>"
        )

    def _build_developer(self) -> QWidget:
        """Вкладка «Разработчик»: карточка автора, контакты, репозиторий."""
        page = QWidget(self)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 20, 24, 12)
        outer.setSpacing(0)

        card = QWidget(page)
        card.setObjectName("developer_card")
        card.setAttribute(Qt.WA_StyledBackground, True)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(8)

        avatar = _AvatarLabel(app_dir() / "assets" / "avatr.jpg", parent=card)
        layout.addWidget(avatar, 0, Qt.AlignHCenter)

        name = QLabel("Береговой Д. В.", card)
        name.setObjectName("developer_name")
        name.setAlignment(Qt.AlignCenter)
        layout.addWidget(name)

        role = QLabel("Разработчик приложения CMDB", card)
        role.setObjectName("developer_role")
        role.setAlignment(Qt.AlignCenter)
        layout.addWidget(role)

        contacts = QLabel(card)
        contacts.setObjectName("developer_contacts")
        contacts.setAlignment(Qt.AlignCenter)
        contacts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        contacts.setOpenExternalLinks(True)
        self.contacts_label = contacts
        contacts.setText(self._contacts_html())
        layout.addWidget(contacts)

        info = QLabel(card)
        info.setObjectName("developer_info")
        info.setWordWrap(True)
        info.setAlignment(Qt.AlignCenter)
        info.setText(
            f"<p>{APP_NAME} {APP_VERSION} · декабрь 2026</p>"
            "<p>Python 3, PyQt5, SQLite. Учёт с историей изменений "
            "(SCD Type 2), сетевой режим БД, выдача техники пользователям.</p>"
            "<p>Сторонние библиотеки: PyQt5 (интерфейс), openpyxl (экспорт "
            "в Excel, необязательно). Логотип и оформление — автора проекта.</p>"
        )
        layout.addWidget(info)

        outer.addWidget(card)
        outer.addStretch(1)

        copyright_label = QLabel("© 2026 Береговой Д. В.")
        copyright_label.setObjectName("developer_copyright")
        copyright_label.setAlignment(Qt.AlignCenter)
        outer.addWidget(copyright_label)
        return page
