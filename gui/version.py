"""
Версия приложения CMDB.

Версия показывается ТОЛЬКО в справке (вкладка «Разработчик»): в заголовке
окна и в имени EXE её нет — так требует заказчик.
"""

APP_VERSION = "3.10.0"
APP_VERSION_LABEL = f"v{APP_VERSION}"
APP_VERSION_PEP440 = APP_VERSION

# Отображаемое имя приложения.
APP_NAME = "CMDB"

# Строка версии для справки.
APP_VERSION_TEXT = f"Версия {APP_VERSION_LABEL}"


def app_title(module: str = "") -> str:
    """Заголовок окна: только имя (версия — в справке)."""
    return f"{module} {APP_NAME}".strip()
