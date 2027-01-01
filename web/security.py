"""
Безопасность веб-версии: ключ, сеансы, CSRF и заголовки ответа.

Здесь всё, что проверяет каждый запрос:

  * ключ подписи сеанса — только из конфига или переменной окружения. Нет
    ключа или ключ равен примеру из документации — служба не запускается;
  * защита форм от подделки: одноразовый номер сеанса в каждой форме и
    проверка Origin/Referer каждого POST;
  * заголовки ответа: CSP с номером страницы, nosniff, запрет рамки,
    Referrer-Policy и HSTS при HTTPS.

Проверки собраны в одном модуле: новая страница не останется без защиты.
"""
from __future__ import annotations

import hmac
import ipaddress
import logging
import secrets
from dataclasses import dataclass
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

#: Значение ключа из примеров: с ним служба не запускается.
PLACEHOLDER_SECRET = "change-me-please"
#: Минимальная длина ключа подписи.
MIN_SECRET_LENGTH = 16

#: Значения по умолчанию: их можно переопределить в config.json.
DEFAULT_IDLE_MINUTES = 20
DEFAULT_ADMIN_IDLE_MINUTES = 15
DEFAULT_ABSOLUTE_HOURS = 8
DEFAULT_PASSWORD_ITERATIONS = 600_000


class SecurityConfigError(RuntimeError):
    """Настройки безопасности не позволяют запустить службу."""


@dataclass(frozen=True)
class WebSettings:
    """Настройки веб-версии, прочитанные один раз при запуске."""

    secret: str
    cookie_name: str = "cmdb_session"
    idle_minutes: int = DEFAULT_IDLE_MINUTES
    admin_idle_minutes: int = DEFAULT_ADMIN_IDLE_MINUTES
    absolute_hours: int = DEFAULT_ABSOLUTE_HOURS
    password_iterations: int = DEFAULT_PASSWORD_ITERATIONS
    csrf_field: str = "csrf_token"
    csrf_header: str = "X-CSRF-Token"
    https_only: bool = False
    session_secure: bool = False
    public_url: str = ""
    ssl_certfile: str = ""
    ssl_keyfile: str = ""
    attachments_quota_mb: int = 2048
    backup_encrypt: bool = True
    backup_encryption: str = "aes"
    backup_key_file: str = ""
    backup_daily: bool = True
    trusted_proxies: tuple[str, ...] = ()
    health_token: str = ""

    @property
    def hsts(self) -> bool:
        """HSTS нужен только при работе по HTTPS."""
        return bool(self.ssl_certfile) or self.session_secure


def _as_int(value, default: int) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _as_bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "да", "on")


def load_settings(config=None, environ: dict | None = None) -> WebSettings:
    """Читает настройки веб-версии и проверяет ключ.

    Ключ берётся из переменной `CMDB_WEB_SECRET`, иначе из раздела `web`
    файла config.json. Слабый ключ или ключ-пример — отказ запуска.
    """
    import os

    env = os.environ if environ is None else environ
    data: dict = {}
    security: dict = {}
    if config is not None:
        try:
            data = dict(config.section("web") or {})
            security = dict(config.section("security") or {})
        except Exception:  # noqa: BLE001 - конфиг без раздела web
            data = {}
    from_env = str(env.get("CMDB_WEB_SECRET") or "").strip()
    from_config = str(data.get("secret") or "").strip()
    if not from_env and from_config:
        logger.warning(
            "Переменная CMDB_WEB_SECRET не задана: используется web.secret "
            "из config.json. Задайте ключ в окружении."
        )
    secret = from_env or from_config
    if not secret:
        raise SecurityConfigError(
            "Не задан ключ подписи сеанса. Добавьте раздел \"web\" с ключом "
            "\"secret\" в config.json или задайте переменную окружения "
            "CMDB_WEB_SECRET. Служба без ключа не запускается."
        )
    if secret == PLACEHOLDER_SECRET or len(secret) < MIN_SECRET_LENGTH:
        raise SecurityConfigError(
            "Ключ подписи сеанса слишком слабый: нужен свой ключ не короче "
            f"{MIN_SECRET_LENGTH} символов. Значение из примеров запрещено."
        )
    return WebSettings(
        secret=secret,
        cookie_name=str(data.get("cookie_name") or "cmdb_session"),
        idle_minutes=_as_int(data.get("idle_minutes"), DEFAULT_IDLE_MINUTES),
        admin_idle_minutes=_as_int(
            data.get("admin_idle_minutes"), DEFAULT_ADMIN_IDLE_MINUTES
        ),
        absolute_hours=_as_int(
            data.get("session_hours"), DEFAULT_ABSOLUTE_HOURS
        ),
        password_iterations=_as_int(
            data.get("password_iterations"), DEFAULT_PASSWORD_ITERATIONS
        ),
        csrf_field=str(data.get("csrf_field") or "csrf_token"),
        csrf_header=str(data.get("csrf_header") or "X-CSRF-Token"),
        https_only=_as_bool(data.get("https_only"), False),
        session_secure=_as_bool(data.get("secure_cookie"), False),
        public_url=str(data.get("public_url") or ""),
        ssl_certfile=str(data.get("ssl_certfile") or ""),
        ssl_keyfile=str(data.get("ssl_keyfile") or ""),
        attachments_quota_mb=_as_int(
            security.get("attachments_quota_mb"), 2048
        ),
        backup_encrypt=_as_bool(security.get("backup_encrypt"), True),
        backup_encryption=str(
            security.get("backup_encryption") or "aes"
        ).strip().lower(),
        backup_key_file=str(security.get("backup_key_file") or ""),
        backup_daily=_as_bool(data.get("backup_daily"), True),
        trusted_proxies=tuple(
            str(item).strip() for item in (data.get("trusted_proxies") or [])
            if str(item).strip()
        ),
        health_token=str(
            env.get("CMDB_WEB_HEALTH_TOKEN") or data.get("health_token") or ""
        ).strip(),
    )


# --------------------------------------------------------------------- #
#  CSRF
# --------------------------------------------------------------------- #
def new_csrf_token() -> str:
    """Новый одноразовый номер формы, привязанный к сеансу."""
    return secrets.token_urlsafe(32)


def csrf_valid(expected: str, submitted: str) -> bool:
    """Сверяет номер формы с номером сеанса за постоянное время."""
    if not expected or not submitted:
        return False
    return hmac.compare_digest(str(expected), str(submitted))


#: Локальные адреса, которым разрешён HTTP без TLS.
LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost")


def client_address(peer: str, forwarded: str,
                   trusted: tuple[str, ...] = ()) -> str:
    """Адрес клиента с учётом доверенных прокси.

    `X-Forwarded-For` читается только если соединение пришло от прокси из
    списка. Иначе заголовок может подделать кто угодно.
    """
    address = str(peer or "").strip()
    if address not in {str(item).strip() for item in trusted}:
        return address
    for part in str(forwarded or "").split(","):
        candidate = part.strip()
        if not candidate:
            continue
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            continue
        return candidate
    return address


def _plain_host(value: str) -> str:
    """Хост без порта и скобок: [::1]:8000 → ::1."""
    text = str(value or "").strip().lower()
    if text.startswith("["):
        return text[1:].split("]", 1)[0]
    if text.count(":") == 1:
        return text.split(":", 1)[0]
    return text


def is_local_host(host: str) -> bool:
    """Локальный ли адрес: 127.0.0.1, ::1 или localhost."""
    return _plain_host(host) in LOCAL_HOSTS


def plain_http_allowed(path: str, host: str, peer: str | None = None) -> bool:
    """Разрешён ли HTTP без TLS: только для локального адреса.

    Локально (127.0.0.1, ::1, localhost) HTTP разрешён для всех страниц.
    По сети и с внешнего адреса нужен HTTPS.

    Решение принимается по адресу соединения (peer), а не по заголовку
    Host: заголовок может подделать кто угодно. Если peer не передан
    (старые вызовы и тесты), проверяется только host.
    """
    if not is_local_host(host):
        return False
    if peer is None:
        return True
    text = str(peer or "").strip().lower()
    if text in ("", "testclient", "localhost", "127.0.0.1", "::1"):
        return True
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return bool(address.is_loopback)


def _origin_parts(value: str) -> tuple[str, str, int] | None:
    """Источник http(s) как (схема, хост, порт); None для мусора и null."""
    text = str(value or "").strip()
    if not text or text.lower() == "null":
        return None
    try:
        parsed = urlparse(text)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if not host:
        return None
    if port is None:
        port = 443 if scheme == "https" else 80
    return scheme, host, int(port)


def _host_of(value: str) -> str:
    """Хост из адреса: http://хост:8000/путь → хост.

    Пустая строка значит, что адрес не разобран или это не http(s).
    """
    parts = _origin_parts(value)
    return parts[1] if parts else ""


def _host_header_parts(host_header: str) -> tuple[str, int | None] | None:
    """Хост и порт из заголовка Host (учитывает IPv6 в скобках)."""
    raw = str(host_header or "").strip()
    if not raw:
        return None
    try:
        parsed = urlparse("//" + raw)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if not host:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    return host, port


def _is_browser(user_agent: str) -> bool:
    """Похож ли клиент на браузер (тогда Origin/Referer обязателен)."""
    text = str(user_agent or "").lower()
    markers = ("mozilla", "chrome", "chromium", "safari", "firefox",
               "edg/", "opr/", "trident", "msie")
    return any(marker in text for marker in markers)


def origin_allowed(origin: str, referer: str, host_header: str,
                   extra_hosts: tuple[str, ...] = (),
                   user_agent: str = "", *, scheme: str = "",
                   sec_fetch_site: str = "", public_url: str = "") -> bool:
    """Совпадает ли источник запроса с источником сервера.

    Сравниваются схема, хост и порт. Присутствующий заголовок обязан
    разбираться как http(s)-адрес того же источника; значение `null`, мусор,
    чужой хост, другой порт и другая схема отклоняются. Отсутствие обоих
    заголовков допускается для не-браузерных клиентов, а для браузера —
    только при Sec-Fetch-Site: same-origin (браузер ставит этот заголовок
    сам; заголовок Referer может не прийти из-за Referrer-Policy).
    """
    host_parts = _host_header_parts(host_header)
    if host_parts is None:
        return False
    host, port = host_parts
    req_scheme = str(scheme or "").strip().lower()
    schemes = (req_scheme,) if req_scheme in ("http", "https") else ("http", "https")
    allowed: set[tuple[str, str, int]] = set()
    for item_scheme in schemes:
        item_port = port if port is not None else (
            443 if item_scheme == "https" else 80
        )
        allowed.add((item_scheme, host, item_port))
        for extra in extra_hosts:
            extra_host = str(extra or "").strip().lower()
            if extra_host:
                allowed.add((item_scheme, extra_host, item_port))
    if public_url:
        public = _origin_parts(public_url)
        if public is not None:
            allowed.add(public)
    origin_text = str(origin or "").strip()
    referer_text = str(referer or "").strip()
    if not origin_text and not referer_text:
        if not _is_browser(user_agent):
            return True
        return str(sec_fetch_site or "").strip().lower() == "same-origin"
    for value in (origin_text, referer_text):
        if not value:
            continue
        source = _origin_parts(value)
        if source is None or source not in allowed:
            return False
    return True


# --------------------------------------------------------------------- #
#  Заголовки ответа
# --------------------------------------------------------------------- #
def content_security_policy(nonce: str) -> str:
    """CSP: скрипты и стили только свои и только с номером страницы."""
    return (
        "default-src 'self'; "
        f"script-src 'self' 'nonce-{nonce}'; "
        f"style-src 'self' 'nonce-{nonce}'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "font-src 'self'; "
        "object-src 'none'; "
        "base-uri 'none'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    )


def security_headers(nonce: str, https: bool = False) -> dict[str, str]:
    """Заголовки безопасности для всех ответов."""
    headers = {
        "Content-Security-Policy": content_security_policy(nonce),
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
    }
    if https:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return headers


__all__ = [
    "DEFAULT_ABSOLUTE_HOURS",
    "DEFAULT_ADMIN_IDLE_MINUTES",
    "DEFAULT_IDLE_MINUTES",
    "DEFAULT_PASSWORD_ITERATIONS",
    "MIN_SECRET_LENGTH",
    "PLACEHOLDER_SECRET",
    "SecurityConfigError",
    "WebSettings",
    "content_security_policy",
    "LOCAL_HOSTS",
    "client_address",
    "csrf_valid",
    "load_settings",
    "is_local_host",
    "plain_http_allowed",
    "new_csrf_token",
    "origin_allowed",
    "security_headers",
]
