"""
QR-код ссылки на веб-версию и адрес для проверки с телефона.

Ссылка собирается из настроек `web`: поле `public_url`, иначе адрес
компьютера в локальной сети, порт и HTTPS. QR-код рисуется библиотекой
segno без интернета и без внешних сервисов. Если библиотеки нет, функции
возвращают пустое значение — окно и веб-страница показывают только ссылку.
"""
from __future__ import annotations

import base64
import socket

#: Порт веб-версии по умолчанию.
DEFAULT_PORT = 8000
#: Адреса, по которым телефон в сети компьютер не найдёт.
_WILDCARD_HOSTS = ("", "0.0.0.0", "::", "127.0.0.1", "localhost", "::1")


def local_ip() -> str:
    """Адрес этого компьютера в локальной сети."""
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # Пакет не отправляется: так берётся адрес исходящего интерфейса.
            probe.connect(("10.255.255.255", 1))
            address = str(probe.getsockname()[0] or "")
        finally:
            probe.close()
        if address and not address.startswith("127."):
            return address
    except OSError:
        pass
    try:
        address = socket.gethostbyname(socket.gethostname())
        if address and not address.startswith("127."):
            return address
    except OSError:
        pass
    return "127.0.0.1"


def web_url(section: dict | None = None, host: str | None = None,
            port: int | None = None, https: bool | None = None,
            ip: str | None = None) -> str:
    """Ссылка на веб-версию для телефона.

    `public_url` из настроек важнее всего. Иначе адрес собирается из
    хоста, порта и HTTPS; дикие и локальные адреса заменяются адресом
    компьютера в сети, чтобы ссылка открылась с телефона.
    """
    data = dict(section or {})
    public = str(data.get("public_url") or "").strip().rstrip("/")
    if public:
        return public
    value = str(host if host is not None else data.get("host") or "").strip()
    if value in _WILDCARD_HOSTS:
        value = ip or local_ip()
    try:
        number = int(port if port is not None else data.get("port")
                     or DEFAULT_PORT)
    except (TypeError, ValueError):
        number = DEFAULT_PORT
    if https is None:
        if "https" in data:
            https = bool(data.get("https"))
        else:
            https = bool(
                (data.get("ssl_certfile") and data.get("ssl_keyfile"))
                or (data.get("https_only") and data.get("ssl_certfile"))
            )
    scheme = "https" if https else "http"
    return f"{scheme}://{value}:{number}"


def qr_available() -> bool:
    """Есть ли библиотека segno для QR-кода."""
    try:
        import segno  # noqa: F401
    except ImportError:
        return False
    return True


def qr_png(text: str, scale: int = 5, border: int = 2) -> bytes:
    """PNG-картинка QR-кода; пустые байты, если библиотеки нет."""
    value = str(text or "").strip()
    if not value:
        return b""
    try:
        import segno
    except ImportError:
        return b""
    from io import BytesIO

    buffer = BytesIO()
    segno.make(value, error="m").save(
        buffer, kind="png", scale=max(1, int(scale)), border=max(0, int(border))
    )
    return buffer.getvalue()


def qr_data_uri(text: str, scale: int = 5) -> str:
    """QR-код картинкой data:image/png;base64 для веб-страницы."""
    data = qr_png(text, scale=scale)
    if not data:
        return ""
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def qr_pixmap(text: str, size: int = 180):
    """QR-код для окна PyQt; пустой QPixmap, если библиотеки нет."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QPixmap

    pixmap = QPixmap()
    data = qr_png(text, scale=6)
    if not data:
        return pixmap
    pixmap.loadFromData(data, "PNG")
    if pixmap.isNull():
        return pixmap
    return pixmap.scaled(int(size), int(size),
                         Qt.KeepAspectRatio, Qt.SmoothTransformation)


__all__ = [
    "DEFAULT_PORT",
    "local_ip",
    "qr_available",
    "qr_data_uri",
    "qr_pixmap",
    "qr_png",
    "web_url",
]
