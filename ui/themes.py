"""
Темы интерфейса: тёмная (Catppuccin Mocha) и светлая (Catppuccin Latte).

Палитра, радиусы и типографика взяты из проекта BO_API (gui/themes.py),
чтобы оба приложения выглядели одинаково. Добавлены правила для виджетов,
которых там нет: QTableView, QDateEdit, QMenu, QToolBar, QSplitter,
QMessageBox и служебные метки #accent_chip / #warning.
"""

# Шрифт названий вкладок задаётся темой — правило QTabBar::tab.
TAB_FONT_SIZE = 11

# Единая высота полей ввода: QSS-высота — это высота содержимого,
# поэтому из итоговой вычитаются вертикальные паддинги и рамки.
FIELD_HEIGHT = 30
FIELD_PADDING_V = 8
FIELD_BORDER = 1
FIELD_CONTENT_HEIGHT = FIELD_HEIGHT - 2 * FIELD_PADDING_V - 2 * FIELD_BORDER

FIELD_RULES = f"""
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QDateTimeEdit {{
    min-height: {FIELD_CONTENT_HEIGHT}px;
    max-height: {FIELD_CONTENT_HEIGHT}px;
    padding-top: {FIELD_PADDING_V}px;
    padding-bottom: {FIELD_PADDING_V}px;
}}
"""

DARK_THEME = """
QMainWindow { background-color: #1e1e2e; }
QDialog { background-color: #1e1e2e; }
QWidget#content_area { background-color: #1e1e2e; }
QListWidget#sidebar { background-color: #181825; border: 1px solid #313244;
    border-radius: 10px; padding: 6px; outline: none; }
QListWidget#sidebar::item { color: #cdd6f4; padding: 10px 12px; border-radius: 8px;
    margin: 1px 0; font-size: 13px; }
QListWidget#sidebar::item:hover { background-color: #313244; }
QListWidget#sidebar::item:selected { background-color: #313244; color: #89b4fa;
    font-weight: 600; }
QTreeWidget#sidebar { background-color: #181825; border: 1px solid #313244;
    border-radius: 10px; padding: 6px; outline: none; }
QTreeWidget#sidebar::item { color: #cdd6f4; padding: 8px 6px; border-radius: 8px;
    font-size: 13px; }
QTreeWidget#sidebar::item:hover { background-color: #313244; }
QTreeWidget#sidebar::item:selected { background-color: #313244; color: #89b4fa;
    font-weight: 600; }
QTreeWidget#sidebar::branch { background: transparent; }
QScrollArea { background-color: #1e1e2e; border: none; }
QScrollArea > QWidget { background-color: #1e1e2e; }
QScrollArea > QWidget > QWidget { background-color: #1e1e2e; }

QGroupBox { background-color: #1e1e2e; border: 1px solid #313244; border-radius: 10px;
    margin-top: 12px; padding-top: 20px; font-size: 13px; font-weight: 600; color: #cdd6f4; }
QGroupBox::title { subcontrol-origin: margin; left: 16px; padding: 0 8px; color: #89b4fa; }
QLabel#filter_title { color: #89b4fa; font-weight: 600; font-size: 12px;
    letter-spacing: 1px; }

QLabel { color: #cdd6f4; }
QLabel#subtitle { color: #6c7086; font-size: 12px; }
QLabel#section_title { color: #cdd6f4; font-size: 16px; font-weight: 700; }
QLabel#tooltip { color: #9399b2; font-size: 11px; font-style: italic; }
QLabel#hint { color: #9399b2; font-size: 11px; }
QLabel#accent_chip { background-color: #313244; color: #89b4fa; border: 1px solid #45475a;
    border-radius: 8px; padding: 4px 10px; font-size: 11px; font-weight: 600; }
QLabel#warning { background-color: #45475a; color: #f9e2af; border: 1px solid #f9e2af;
    border-radius: 6px; padding: 8px 12px; font-size: 12px; font-weight: 600; }

QLineEdit, QComboBox, QDateEdit, QDateTimeEdit { background-color: #313244; color: #cdd6f4;
    border: 1px solid #45475a; border-radius: 6px; padding: 8px 12px; font-size: 13px;
    selection-background-color: #89b4fa; }
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QDateTimeEdit:focus { border-color: #89b4fa; }
QLineEdit:disabled, QComboBox:disabled { background-color: #181825; color: #6c7086; }
QLineEdit[readOnly="true"] { background-color: #181825; color: #9399b2; }
QComboBox::drop-down { border: none; width: 26px; background: transparent; }
QComboBox::down-arrow { image: url(__ARROW__); width: 12px; height: 8px; }
QComboBox QAbstractItemView { background-color: #313244; color: #cdd6f4; border: 1px solid #45475a;
    selection-background-color: #45475a; padding: 2px; }

QSpinBox, QDoubleSpinBox { background-color: #313244; color: #cdd6f4; border: 1px solid #45475a;
    border-radius: 6px; padding: 4px 8px; }

QPushButton { background-color: #313244; color: #cdd6f4; border: 1px solid #45475a;
    border-radius: 8px; padding: 8px 16px; font-size: 12px; }
QPushButton:hover { background-color: #45475a; border-color: #585b70; }
QPushButton:pressed { background-color: #585b70; }
QPushButton:disabled { color: #6c7086; border-color: #313244; }
QPushButton#primary { background-color: #89b4fa; color: #1e1e2e; border: none;
    border-radius: 8px; padding: 10px 20px; font-size: 13px; font-weight: 600; }
QPushButton#primary:hover { background-color: #74c7ec; }
QPushButton#primary:pressed { background-color: #89dceb; }
QPushButton#primary:disabled { background-color: #45475a; color: #6c7086; }
QPushButton#secondary { background-color: #313244; color: #cdd6f4; border: 1px solid #45475a;
    border-radius: 8px; padding: 8px 16px; font-size: 12px; }
QPushButton#secondary:hover { background-color: #45475a; border-color: #585b70; }
QPushButton#danger { background-color: #45475a; color: #f38ba8; border: 1px solid #f38ba8;
    border-radius: 8px; padding: 10px 20px; font-size: 13px; font-weight: 600; }
QPushButton#danger:hover { background-color: #f38ba8; color: #1e1e2e; }

QTableView, QTableWidget { background-color: #1e1e2e; alternate-background-color: #232334;
    color: #cdd6f4; border: 1px solid #313244; border-radius: 8px;
    gridline-color: #313244; font-size: 12px; selection-background-color: #45475a;
    selection-color: #cdd6f4; }
QTableView::item, QTableWidget::item { padding: 6px; }
QTableView::item:selected, QTableWidget::item:selected { background-color: #45475a; }
QHeaderView::section { background-color: #181825; color: #89b4fa; border: none;
    border-bottom: 1px solid #313244; border-right: 1px solid #313244;
    padding: 8px; font-weight: 600; font-size: 12px; }
QTableCornerButton::section { background-color: #181825; border: none; }

QTabWidget::pane { border: 1px solid #313244; border-radius: 8px; background-color: #1e1e2e;
    top: -1px; }
QTabWidget::tab-bar { alignment: left; }
QTabBar { background-color: #181825; }
QTabBar::tab { background-color: #181825; color: #6c7086; border: none;
    border-bottom: 2px solid transparent; padding: 8px 14px;
    font-size: 11px; font-weight: 500; }
QTabBar::tab:selected { color: #89b4fa; border-bottom-color: #89b4fa; }
QTabBar::tab:hover { color: #cdd6f4; background-color: #1e1e2e; }

QMenuBar { background-color: #181825; color: #cdd6f4; border-bottom: 1px solid #313244; }
QMenuBar::item { padding: 6px 12px; background: transparent; }
QMenuBar::item:selected { background-color: #313244; border-radius: 6px; }
QMenu { background-color: #181825; color: #cdd6f4; border: 1px solid #45475a;
    border-radius: 8px; padding: 6px; }
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 6px; }
QMenu::item:selected { background-color: #313244; color: #89b4fa; }
QMenu::separator { height: 1px; background-color: #313244; margin: 6px 8px; }

QToolBar { background-color: #1e1e2e; border: none; spacing: 6px; padding: 4px; }
QSplitter::handle { background-color: #313244; }
QSplitter::handle:hover { background-color: #45475a; }

QStatusBar { background-color: #181825; color: #cdd6f4; border-top: 1px solid #313244;
    font-size: 11px; padding: 4px 12px; }
QStatusBar QLabel { color: #9399b2; font-size: 11px; }

QCheckBox, QRadioButton { color: #cdd6f4; spacing: 6px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #45475a; background-color: #313244; }
QCheckBox::indicator:hover { border-color: #89b4fa; }
QCheckBox::indicator:checked { background-color: #89b4fa; border-color: #89b4fa; }
QRadioButton::indicator { width: 16px; height: 16px; border-radius: 8px;
    border: 2px solid #45475a; background-color: transparent; }
QRadioButton::indicator:checked { border-color: #89b4fa; background-color: #89b4fa; }

QScrollBar:vertical { background: #181825; width: 12px; margin: 0; border: none; }
QScrollBar::handle:vertical { background: #45475a; min-height: 28px; border-radius: 6px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: #585b70; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; border: none; background: none; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: #181825; height: 12px; margin: 0; border: none; }
QScrollBar::handle:horizontal { background: #45475a; min-width: 28px; border-radius: 6px; margin: 2px; }
QScrollBar::handle:horizontal:hover { background: #585b70; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; border: none; background: none; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

QPlainTextEdit, QTextEdit, QTextBrowser { background-color: #11111b; color: #cdd6f4;
    border: 1px solid #313244; border-radius: 8px; padding: 8px;
    font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px; }
QMessageBox { background-color: #1e1e2e; }
QMessageBox QLabel { color: #cdd6f4; }
QToolTip { background-color: #181825; color: #cdd6f4; border: 1px solid #45475a; padding: 4px; }
"""

LIGHT_THEME = """
QMainWindow { background-color: #eff1f5; }
QDialog { background-color: #eff1f5; }
QWidget#content_area { background-color: #eff1f5; }
QListWidget#sidebar { background-color: #e6e9ef; border: 1px solid #ccd0da;
    border-radius: 10px; padding: 6px; outline: none; }
QListWidget#sidebar::item { color: #4c4f69; padding: 10px 12px; border-radius: 8px;
    margin: 1px 0; font-size: 13px; }
QListWidget#sidebar::item:hover { background-color: #dce0e8; }
QListWidget#sidebar::item:selected { background-color: #bcc0cc; color: #1e66f5;
    font-weight: 600; }
QTreeWidget#sidebar { background-color: #e6e9ef; border: 1px solid #ccd0da;
    border-radius: 10px; padding: 6px; outline: none; }
QTreeWidget#sidebar::item { color: #4c4f69; padding: 8px 6px; border-radius: 8px;
    font-size: 13px; }
QTreeWidget#sidebar::item:hover { background-color: #dce0e8; }
QTreeWidget#sidebar::item:selected { background-color: #bcc0cc; color: #1e66f5;
    font-weight: 600; }
QTreeWidget#sidebar::branch { background: transparent; }
QScrollArea { background-color: #eff1f5; border: none; }
QScrollArea > QWidget { background-color: #eff1f5; }
QScrollArea > QWidget > QWidget { background-color: #eff1f5; }

QGroupBox { background-color: #eff1f5; border: 1px solid #ccd0da; border-radius: 10px;
    margin-top: 12px; padding-top: 20px; font-size: 13px; font-weight: 600; color: #4c4f69; }
QGroupBox::title { subcontrol-origin: margin; left: 16px; padding: 0 8px; color: #1e66f5; }
QLabel#filter_title { color: #1e66f5; font-weight: 600; font-size: 12px;
    letter-spacing: 1px; }

QLabel { color: #4c4f69; }
QLabel#subtitle { color: #9ca0b0; font-size: 12px; }
QLabel#section_title { color: #4c4f69; font-size: 16px; font-weight: 700; }
QLabel#tooltip { color: #7c7f93; font-size: 11px; font-style: italic; }
QLabel#hint { color: #7c7f93; font-size: 11px; }
QLabel#accent_chip { background-color: #e6e9ef; color: #1e66f5; border: 1px solid #ccd0da;
    border-radius: 8px; padding: 4px 10px; font-size: 11px; font-weight: 600; }
QLabel#warning { background-color: #e6e9ef; color: #df8e1d; border: 1px solid #df8e1d;
    border-radius: 6px; padding: 8px 12px; font-size: 12px; font-weight: 600; }

QLineEdit, QComboBox, QDateEdit, QDateTimeEdit { background-color: #ffffff; color: #4c4f69;
    border: 1px solid #ccd0da; border-radius: 6px; padding: 8px 12px; font-size: 13px;
    selection-background-color: #1e66f5; }
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QDateTimeEdit:focus { border-color: #1e66f5; }
QLineEdit:disabled, QComboBox:disabled { background-color: #eff1f5; color: #9ca0b0; }
QLineEdit[readOnly="true"] { background-color: #f4f5f7; color: #7c7f93; }
QComboBox::drop-down { border: none; width: 26px; background: transparent; }
QComboBox::down-arrow { image: url(__ARROW__); width: 12px; height: 8px; }
QComboBox QAbstractItemView { background-color: #ffffff; color: #4c4f69; border: 1px solid #ccd0da;
    selection-background-color: #e6e9ef; padding: 2px; }

QSpinBox, QDoubleSpinBox { background-color: #ffffff; color: #4c4f69; border: 1px solid #ccd0da;
    border-radius: 6px; padding: 4px 8px; }

QPushButton { background-color: #e6e9ef; color: #4c4f69; border: 1px solid #ccd0da;
    border-radius: 8px; padding: 8px 16px; font-size: 12px; }
QPushButton:hover { background-color: #ccd0da; border-color: #bcc0cc; }
QPushButton:pressed { background-color: #bcc0cc; }
QPushButton:disabled { color: #9ca0b0; border-color: #e6e9ef; }
QPushButton#primary { background-color: #1e66f5; color: #ffffff; border: none;
    border-radius: 8px; padding: 10px 20px; font-size: 13px; font-weight: 600; }
QPushButton#primary:hover { background-color: #2a7ae9; }
QPushButton#primary:pressed { background-color: #1a5cd4; }
QPushButton#primary:disabled { background-color: #ccd0da; color: #9ca0b0; }
QPushButton#secondary { background-color: #e6e9ef; color: #4c4f69; border: 1px solid #ccd0da;
    border-radius: 8px; padding: 8px 16px; font-size: 12px; }
QPushButton#secondary:hover { background-color: #ccd0da; border-color: #bcc0cc; }
QPushButton#danger { background-color: #e6e9ef; color: #d20f39; border: 1px solid #d20f39;
    border-radius: 8px; padding: 10px 20px; font-size: 13px; font-weight: 600; }
QPushButton#danger:hover { background-color: #d20f39; color: #ffffff; }

QTableView, QTableWidget { background-color: #ffffff; alternate-background-color: #f7f8fa;
    color: #4c4f69; border: 1px solid #ccd0da; border-radius: 8px;
    gridline-color: #e6e9ef; font-size: 12px; selection-background-color: #e6e9ef;
    selection-color: #4c4f69; }
QTableView::item, QTableWidget::item { padding: 6px; }
QTableView::item:selected, QTableWidget::item:selected { background-color: #e6e9ef; }
QHeaderView::section { background-color: #e6e9ef; color: #1e66f5; border: none;
    border-bottom: 1px solid #ccd0da; border-right: 1px solid #d7dbe3;
    padding: 8px; font-weight: 600; font-size: 12px; }
QTableCornerButton::section { background-color: #e6e9ef; border: none; }

QTabWidget::pane { border: 1px solid #ccd0da; border-radius: 8px; background-color: #eff1f5;
    top: -1px; }
QTabWidget::tab-bar { alignment: left; }
QTabBar { background-color: #e6e9ef; }
QTabBar::tab { background-color: #e6e9ef; color: #9ca0b0; border: none;
    border-bottom: 2px solid transparent; padding: 8px 14px;
    font-size: 11px; font-weight: 500; }
QTabBar::tab:selected { color: #1e66f5; border-bottom-color: #1e66f5; }
QTabBar::tab:hover { color: #4c4f69; background-color: #eff1f5; }

QMenuBar { background-color: #e6e9ef; color: #4c4f69; border-bottom: 1px solid #ccd0da; }
QMenuBar::item { padding: 6px 12px; background: transparent; }
QMenuBar::item:selected { background-color: #ccd0da; border-radius: 6px; }
QMenu { background-color: #ffffff; color: #4c4f69; border: 1px solid #ccd0da;
    border-radius: 8px; padding: 6px; }
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 6px; }
QMenu::item:selected { background-color: #e6e9ef; color: #1e66f5; }
QMenu::separator { height: 1px; background-color: #ccd0da; margin: 6px 8px; }

QToolBar { background-color: #eff1f5; border: none; spacing: 6px; padding: 4px; }
QSplitter::handle { background-color: #ccd0da; }
QSplitter::handle:hover { background-color: #bcc0cc; }

QStatusBar { background-color: #e6e9ef; color: #4c4f69; border-top: 1px solid #ccd0da;
    font-size: 11px; padding: 4px 12px; }
QStatusBar QLabel { color: #7c7f93; font-size: 11px; }

QCheckBox, QRadioButton { color: #4c4f69; spacing: 6px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #ccd0da; background-color: #ffffff; }
QCheckBox::indicator:hover { border-color: #1e66f5; }
QCheckBox::indicator:checked { background-color: #1e66f5; border-color: #1e66f5; }
QRadioButton::indicator { width: 16px; height: 16px; border-radius: 8px;
    border: 2px solid #bcc0cc; background-color: transparent; }
QRadioButton::indicator:checked { border-color: #1e66f5; background-color: #1e66f5; }

QScrollBar:vertical { background: #e6e9ef; width: 12px; margin: 0; border: none; }
QScrollBar::handle:vertical { background: #bcc0cc; min-height: 28px; border-radius: 6px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: #9ca0b0; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; border: none; background: none; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: #e6e9ef; height: 12px; margin: 0; border: none; }
QScrollBar::handle:horizontal { background: #bcc0cc; min-width: 28px; border-radius: 6px; margin: 2px; }
QScrollBar::handle:horizontal:hover { background: #9ca0b0; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; border: none; background: none; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

QPlainTextEdit, QTextEdit, QTextBrowser { background-color: #ffffff; color: #4c4f69;
    border: 1px solid #ccd0da; border-radius: 8px; padding: 8px;
    font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px; }
QMessageBox { background-color: #eff1f5; }
QMessageBox QLabel { color: #4c4f69; }
QToolTip { background-color: #ffffff; color: #4c4f69; border: 1px solid #ccd0da; padding: 4px; }
"""

# Путь к стрелке выпадающего списка: абсолютный, чтобы работал и в EXE.
from utils.paths import resource_path  # noqa: E402


def _arrow_url(name: str) -> str:
    """Путь к картинке стрелки для QSS (пустая строка, если файла нет)."""
    path = resource_path("assets", name)
    return path.as_posix() if path.exists() else ""


DARK_THEME = DARK_THEME.replace("__ARROW__", _arrow_url("arrow_down_light.png"))
LIGHT_THEME = LIGHT_THEME.replace("__ARROW__", _arrow_url("arrow_down_dark.png"))

# Готовые таблицы стилей: имя темы → QSS.
THEMES = {
    "Тёмная (Catppuccin Mocha)": DARK_THEME + FIELD_RULES,
    "Светлая (Catppuccin Latte)": LIGHT_THEME + FIELD_RULES,
}

# Тема по умолчанию (как в BO_API — тёмная).
DEFAULT_THEME = "Тёмная (Catppuccin Mocha)"

# Акцентный цвет и цвет «архивных» строк для каждой темы.
ACCENTS = {
    "Тёмная (Catppuccin Mocha)": "#89b4fa",
    "Светлая (Catppuccin Latte)": "#1e66f5",
}
ARCHIVE_COLORS = {
    "Тёмная (Catppuccin Mocha)": "#6c7086",
    "Светлая (Catppuccin Latte)": "#9ca0b0",
}
OK_COLORS = {
    "Тёмная (Catppuccin Mocha)": "#a6e3a1",
    "Светлая (Catppuccin Latte)": "#40a02b",
}
ERROR_COLORS = {
    "Тёмная (Catppuccin Mocha)": "#f38ba8",
    "Светлая (Catppuccin Latte)": "#d20f39",
}
