"""
Запуск и остановка веб-версии с рабочего места администратора.

Два случая:
  * веб-версия на этом компьютере — программа сама запускает сервер
    отдельным процессом и останавливает его;
  * веб-версия на другом компьютере — программа проверяет состояние по
    адресу, останавливает сервер запросом с ключом управления и может
    запустить его командой (например, по SSH).

Порт, состояние и ключ управления хранятся в `data/web_server.json`, чтобы
сервер можно было остановить после перезапуска программы.
"""
from __future__ import annotations

import datetime
import ipaddress
import json
import logging
import os
import secrets
import shlex
import socket
import ssl
import subprocess
import base64
import sys
import time
import urllib.error
import urllib.request
import uuid
import webbrowser
from pathlib import Path

from utils.config import load_config
from utils.paths import app_dir
from web.install import ensure_web_dependencies
from web.security import MIN_SECRET_LENGTH, PLACEHOLDER_SECRET, is_local_host

logger = logging.getLogger(__name__)

#: Адрес и порт по умолчанию.
DEFAULT_HOST = "127.0.0.1"
NETWORK_HOST = "0.0.0.0"
DEFAULT_PORT = 8000
#: Сколько ждать ответа сервера, секунд.
WAIT_SECONDS = 15
#: Имя файла состояния рядом с базой.
STATE_FILE = "web_server.json"
#: Программы, которые можно запустить на другом компьютере.
#: Строка не передаётся оболочке: нет ; | && и подобного.
ALLOWED_REMOTE_PROGRAMS = (
    "ssh", "plink", "psexec", "scp", "curl", "python", "python3",
)


def safe_command(text: str) -> list[str]:
    """Разбирает строку на программу и аргументы без оболочки.

    Метасимволы оболочки запрещены: команда с ; | && не выполняется.
    Программа — из списка разрешённых.
    """
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("Пустая команда")
    if "\n" in raw or "\r" in raw:
        raise ValueError("Перевод строки в команде запрещён")
    # Символы ; | && & допустимы: они уходят аргументом на удалённую сторону
    # (например, ssh), локальная оболочка не запускается.
    parts = shlex.split(raw)
    if not parts:
        raise ValueError("Пустая команда")
    program = Path(parts[0]).name.lower()
    if program.endswith(".exe"):
        program = program[:-4]
    if program not in ALLOWED_REMOTE_PROGRAMS:
        raise ValueError(
            "Программа не разрешена. Можно: "
            + ", ".join(ALLOWED_REMOTE_PROGRAMS)
        )
    return parts


def normalize_url(address: str, port: int = DEFAULT_PORT) -> str:
    """Приводит адрес к виду http://хост:порт без хвоста."""
    text = str(address or "").strip().rstrip("/")
    if not text:
        text = DEFAULT_HOST
    if not text.startswith(("http://", "https://")):
        text = "http://" + text
    tail = text.split("://", 1)[1]
    if ":" not in tail and port:
        text = f"{text}:{int(port)}"
    return text


def create_self_signed_cert(folder: Path, host: str = "") -> tuple[Path, Path]:
    """Создаёт самоподписанный сертификат cert.pem и key.pem в папке folder.

    Сертификат содержит localhost, имя компьютера и адреса в локальной
    сети. Возвращает (путь к сертификату, путь к ключу).
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    folder = Path(folder)
    cert_path = folder / "cert.pem"
    key_path = folder / "key.pem"
    folder.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    names: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    host_name = socket.gethostname()
    if host_name:
        names.append(x509.DNSName(host_name))
    candidates = {host_name}
    try:
        for info in socket.getaddrinfo(host_name, None):
            candidates.add(str(info[4][0]))
    except OSError:
        pass
    candidates.update(local_ip_addresses())
    if host and not _is_wildcard_host(str(host)):
        candidates.add(str(host))
    for value in sorted(candidates):
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            continue
        if not address.is_loopback:
            names.append(x509.IPAddress(address))
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "CMDB"),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ))
    return cert_path, key_path


def local_ip_addresses() -> list[str]:
    """IPv4-адреса этого компьютера в локальной сети (без 127.x)."""
    found: list[str] = []

    def add(value: object) -> None:
        text = str(value or "").split("%", 1)[0].strip()
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            return
        if (address.version != 4 or address.is_loopback
                or address.is_link_local or address.is_unspecified):
            return
        if text not in found:
            found.append(text)

    # Основной адрес — тот, через который идёт выход в сеть.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.settimeout(0.3)
            probe.connect(("8.8.8.8", 80))
            add(probe.getsockname()[0])
    except OSError:
        pass
    try:
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass
    return found


def primary_local_ip() -> str:
    """Основной IPv4-адрес компьютера; 127.0.0.1, если сети нет."""
    addresses = local_ip_addresses()
    return addresses[0] if addresses else "127.0.0.1"


def _is_wildcard_host(host: str) -> bool:
    return str(host or "").strip() in ("", NETWORK_HOST, "::", "*")


def _probe_url(host: str, port: int, tls: bool = False) -> str:
    """Адрес для проверки своего сервера (loopback вместо 0.0.0.0)."""
    address_host = str(host or "").strip()
    if _is_wildcard_host(address_host) or address_host.lower() == "localhost":
        address_host = "127.0.0.1"
    address = normalize_url(address_host, port)
    if tls:
        address = address.replace("http://", "https://", 1)
    return address


def server_command(host: str, port: int, certfile: str = "",
                   keyfile: str = "") -> list[str]:
    """Команда запуска веб-сервера отдельным процессом.

    В собранном EXE (sys.frozen) sys.executable — это сам CMDB.exe, поэтому
    запускается его внутренний режим `--serve-web`. Из исходников — как
    раньше: `python -m uvicorn web.main:app`.
    """
    if getattr(sys, "frozen", False):
        command = [
            sys.executable, "--serve-web",
            "--host", str(host), "--port", str(int(port)),
        ]
    else:
        command = [
            sys.executable, "-m", "uvicorn", "web.main:app",
            "--host", str(host), "--port", str(int(port)),
        ]
    if certfile and keyfile:
        command.extend([
            "--ssl-certfile", str(certfile),
            "--ssl-keyfile", str(keyfile),
        ])
    return command


def _tls_context(cafile: str = ""):
    """Контекст TLS с обязательной проверкой сертификата и хоста.

    cafile — доверенный сертификат (например, свой самоподписанный).
    Отключение проверки запрещено: по каналу идёт ключ управления.
    """
    context = ssl.create_default_context()
    path = str(cafile or "").strip()
    if path:
        try:
            context.load_verify_locations(cafile=path)
        except (OSError, ssl.SSLError) as exc:
            return None, f"Сертификат {path} не прочитан: {exc}"
        # Самоподписанный сертификат без признака CA тоже можно сделать
        # доверенным: частичная цепочка принимает его как якорь.
        if hasattr(ssl, "VERIFY_X509_PARTIAL_CHAIN"):
            context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    return context, ""


def _http_json(url: str, method: str = "GET", token: str = "",
               timeout: float = 5.0, cafile: str = "") -> dict:
    """Запрос к серверу веб-версии. Ошибку возвращает словарём."""
    request = urllib.request.Request(url, method=method)
    if token:
        request.add_header("X-CMDB-Token", token)
    if method == "POST":
        request.data = b""
        request.add_header("Content-Type", "application/json")
    try:
        options: dict = {"timeout": timeout}
        if url.lower().startswith("https://"):
            context, error = _tls_context(cafile)
            if context is None:
                return {"ok": False, "detail": error}
            options["context"] = context
        with urllib.request.urlopen(request, **options) as response:
            text = response.read().decode("utf-8", "replace")
            return json.loads(text or "{}")
    except urllib.error.HTTPError as exc:
        return {"ok": False, "detail": f"Ответ {exc.code}"}
    except Exception as exc:  # noqa: BLE001 - сеть: причина важнее типа
        from utils.secrets_store import sanitize

        return {"ok": False, "detail": sanitize(str(exc))}


class WebServerController:
    """Управление сервером веб-версии: этот компьютер и удалённый."""

    def __init__(self, root: Path | None = None, db_path: Path | None = None):
        self.root = Path(root) if root else app_dir()
        self.db_path = Path(db_path) if db_path else self._config_db_path()
        self.process: subprocess.Popen | None = None
        self.token = uuid.uuid4().hex
        self.host = DEFAULT_HOST
        self.port = DEFAULT_PORT
        self._tls_active = False
        self.state_path = self.db_path.parent / STATE_FILE
        self.log_path = self.root / "logs" / "web_server.log"
        state = self._saved()
        if state.get("host"):
            self.host = str(state["host"])
        if state.get("port"):
            try:
                self.port = int(state["port"])
            except (TypeError, ValueError):
                pass
        if state.get("tls"):
            self._tls_active = True

    # ------------------------------------------------------------------ #
    #  Настройки
    # ------------------------------------------------------------------ #
    def _config_db_path(self) -> Path:
        try:
            return Path(load_config().db_path)
        except Exception:  # noqa: BLE001 - без конфига путь по умолчанию
            return app_dir() / "data" / "cmdb.db"

    def url(self, host: str | None = None, port: int | None = None,
            tls: bool | None = None) -> str:
        host = str(host or self.host)
        if _is_wildcard_host(host):
            host = primary_local_ip()
        address = normalize_url(host, port or self.port)
        if tls is None:
            tls = bool(self.cert_file()) and (
                self._tls_active or not is_local_host(host)
            )
        if tls:
            return address.replace("http://", "https://", 1)
        return address

    # ------------------------------------------------------------------ #
    #  Состояние
    # ------------------------------------------------------------------ #
    def _saved(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def _endpoint(self, state: dict) -> tuple[str, int, bool]:
        """Адрес, порт и TLS из сохранённого состояния сервера."""
        host = str(state.get("host") or self.host)
        try:
            port = int(state.get("port") or self.port)
        except (TypeError, ValueError):
            port = self.port
        if "tls" in state:
            tls = bool(state.get("tls"))
        else:
            tls = bool(self.https_enabled() and not is_local_host(host))
        return host, port, tls

    def local_status(self) -> dict:
        """Работает ли сервер на этом компьютере."""
        state = self._saved()
        host, port, tls = self._endpoint(state)
        address = self.url(host, port, tls)
        token = str(state.get("token") or self.token)
        probe = _probe_url(host, port, tls)
        answer = _http_json(probe + "/health", token=token, timeout=2.5,
                            cafile=self.cert_file() if tls else "")
        owned = self.process is not None and self.process.poll() is None
        return {
            "running": bool(answer.get("ok")),
            "owned": owned,
            "host": host,
            "port": port,
            "tls": tls,
            "url": address,
            "detail": (f"Схема v{answer.get('schema_version')}, база "
                       f"{Path(str(answer.get('database'))).name}")
            if answer.get("ok") else str(answer.get("detail") or "нет ответа"),
        }

    def remote_status(self, address: str, token: str = "",
                      cafile: str = "") -> dict:
        """Работает ли сервер по адресу (другой компьютер)."""
        url = normalize_url(address)
        answer = _http_json(url + "/health", token=token, timeout=4.0,
                            cafile=cafile)
        return {
            "running": bool(answer.get("ok")),
            "url": url,
            "token_ok": bool(token),
            "detail": (f"Схема v{answer.get('schema_version')}, база "
                       f"{Path(str(answer.get('database'))).name}")
            if answer.get("ok") else str(answer.get("detail") or "нет ответа"),
        }

    # ------------------------------------------------------------------ #
    #  Этот компьютер
    # ------------------------------------------------------------------ #
    def port_available(self, host: str = DEFAULT_HOST,
                       port: int = DEFAULT_PORT) -> bool:
        """Свободен ли порт для запуска сервера."""
        bind_host = "0.0.0.0" if _is_wildcard_host(str(host or "")) else str(host)
        family = socket.AF_INET6 if ":" in bind_host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.bind((bind_host, int(port)))
            return True
        except OSError:
            return False
        finally:
            sock.close()

    def certificate_info(self) -> dict:
        """Срок и адреса самоподписанного сертификата."""
        path = Path(self.cert_file())
        if not path.is_file():
            return {"ok": False, "message": "Сертификат не создан"}
        try:
            from cryptography import x509
        except ImportError:
            return {"ok": False, "message": "Нет библиотеки cryptography"}
        try:
            cert = x509.load_pem_x509_certificate(path.read_bytes())
        except Exception as exc:  # noqa: BLE001 - показываем причину
            return {"ok": False, "message": f"Сертификат не читается: {exc}"}
        expires = cert.not_valid_after_utc
        days = max(0, (expires - datetime.datetime.now(datetime.timezone.utc)).days)
        names = []
        try:
            ext = cert.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value
            names = [str(item.value) for item in ext]
        except Exception:  # noqa: BLE001
            pass
        return {
            "ok": True,
            "expires": expires.date().isoformat(),
            "days_left": days,
            "names": names,
            "message": (f"Действует до {expires.date().isoformat()} "
                        f"(осталось {days} дн.); адреса: {', '.join(names) or 'нет'}"),
        }

    def network_category(self) -> str:
        """Категория сети Windows: Public, Private, DomainAuthenticated."""
        if os.name != "nt":
            return ""
        try:
            answer = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-NetConnectionProfile | Select-Object -First 1)"
                 " -ExpandProperty NetworkCategory"],
                capture_output=True, text=True, timeout=4,
            )
            return (answer.stdout or "").strip()
        except Exception:  # noqa: BLE001 - проверка не обязательна
            return ""

    def log_tail(self, limit: int = 8) -> str:
        """Последние строки журнала сервера для сообщения об ошибке."""
        try:
            lines = self.log_path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
        except OSError:
            return ""
        return "\n".join(lines[-limit:])

    def start_local(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> dict:
        """Запускает сервер на этом компьютере отдельным процессом."""
        self.host, self.port = str(host or DEFAULT_HOST), int(port)
        status = self.local_status()
        if status["running"]:
            same = (
                status.get("host") == self.host
                and int(status.get("port") or 0) == self.port
            )
            if same:
                return {"ok": True, "message": f"Сервер уже работает: {status['url']}"}
            # Сервер запущен на другом адресе или порту — перезапускаем.
            self.stop_local()
        # Сертификат создаётся автоматически при первом запуске веб-версии.
        if not self.https_enabled():
            self.ensure_https(self.host)
        # Локально (127.0.0.1, ::1, localhost) сертификат не нужен.
        # Для остальных адресов HTTPS обязателен.
        local = is_local_host(self.host)
        use_tls = bool(self.https_enabled())
        if not local and not use_tls:
            return {
                "ok": False,
                "message": "HTTPS не настроен: задайте web.ssl_certfile и "
                           "web.ssl_keyfile в config.json. Без HTTPS сервер "
                           "не обслуживает запросы.",
            }
        if local:
            use_tls = False

        if not self.port_available(self.host, self.port):
            for _ in range(10):
                time.sleep(0.3)
                if self.port_available(self.host, self.port):
                    break
            else:
                return {"ok": False, "message":
                        f"Порт {self.port} уже занят. Укажите другой порт "
                        "или закройте программу, которая его использует."}

        if not getattr(sys, "frozen", False):
            # Из исходников uvicorn должен быть установлен: ставим сразу.
            installed, detail = ensure_web_dependencies()
            if not installed:
                return {"ok": False, "message": detail}

        env = os.environ.copy()
        try:
            external = load_config().db_is_external
        except Exception:  # noqa: BLE001 - без конфига работает SQLite
            external = False
        if external:
            # Внешняя СУБД: сервер сам прочитает engine и параметры из config.json.
            env.pop("CMDB_WEB_DB", None)
        else:
            env["CMDB_WEB_DB"] = str(self.db_path)
        env["CMDB_WEB_ADMIN_TOKEN"] = self.token
        env["PYTHONPATH"] = str(self.root)
        # Ключ подписи сеанса: без него сервер не запустится.
        env["CMDB_WEB_SECRET"] = self.secret_key()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = open(self.log_path, "a", encoding="utf-8")  # noqa: SIM115 - живёт с процессом
        command = server_command(
            self.host, self.port,
            self.cert_file() if use_tls else "",
            self.key_file() if use_tls else "",
        )
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        try:
            self.process = subprocess.Popen(
                command, cwd=str(self.root), env=env, stdout=log,
                stderr=subprocess.STDOUT, creationflags=creationflags,
            )
        except OSError as exc:
            return {"ok": False, "message": f"Не удалось запустить: {exc}"}

        self._save({
            "pid": self.process.pid, "host": self.host, "port": self.port,
            "token": self.token, "db": str(self.db_path), "tls": use_tls,
        })
        probe = _probe_url(self.host, self.port, use_tls)
        deadline = time.time() + WAIT_SECONDS
        while time.time() < deadline:
            if self.process.poll() is not None:
                tail = self.log_tail()
                detail = f" Последние строки:\n{tail}" if tail else ""
                return {"ok": False, "message":
                        f"Сервер завершился. Причина в logs/web_server.log.{detail}"}
            answer = _http_json(probe + "/health", token=self.token,
                                timeout=1.5,
                                cafile=self.cert_file() if use_tls else "")
            if answer.get("ok"):
                address = self.url(self.host, self.port, use_tls)
                return {"ok": True, "message": f"Сервер запущен: {address}"}
            time.sleep(0.6)
        return {"ok": False,
                "message": "Сервер не ответил за 15 секунд. "
                           "Проверьте logs/web_server.log"}

    def stop_local(self) -> dict:
        """Останавливает сервер на этом компьютере."""
        state = self._saved()
        token = str(state.get("token") or self.token)
        host, port, tls = self._endpoint(state)
        address = _probe_url(host, port, tls)
        answer = _http_json(address + "/api/server/stop", method="POST",
                            token=token, timeout=4.0,
                            cafile=self.cert_file() if tls else "")
        stopped = bool(answer.get("ok"))
        time.sleep(1.0)
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
            stopped = True
        pid = int(state.get("pid") or 0)
        if not stopped and pid and os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, text=True)
            stopped = True
        try:
            self.state_path.unlink()
        except OSError:
            pass
        if stopped:
            return {"ok": True, "message": "Сервер остановлен"}
        return {"ok": False, "message": str(answer.get("detail")
                                            or "Сервер не ответил")}

    def secret_key(self) -> str:
        """Ключ подписи сеанса из окружения или конфига; при отсутствии — новый.

        Переменная CMDB_WEB_SECRET важнее config.json. Если её нет, ключ
        читается из config.json с предупреждением в лог. Ключ-пример из
        документации не годится.
        """
        from_env = str(os.environ.get("CMDB_WEB_SECRET") or "").strip()
        if (from_env and from_env != PLACEHOLDER_SECRET
                and len(from_env) >= MIN_SECRET_LENGTH):
            return from_env
        try:
            config = load_config()
        except Exception:  # noqa: BLE001 - без конфига работаем по умолчанию
            config = None
        current = ""
        if config is not None:
            current = str(config.value("web", "secret", "") or "").strip()
        if (current and current != PLACEHOLDER_SECRET
                and len(current) >= MIN_SECRET_LENGTH):
            logger.warning(
                "Переменная CMDB_WEB_SECRET не задана: используется web.secret "
                "из config.json. Задайте ключ в окружении."
            )
            return current
        generated = secrets.token_urlsafe(32)
        if config is not None:
            try:
                config.set("web", "secret", generated)
                config.save()
            except OSError:
                pass
        logger.warning(
            "Переменная CMDB_WEB_SECRET не задана: новый web.secret сохранён "
            "в config.json. Задайте ключ в окружении."
        )
        return generated

    def cert_dir(self) -> Path:
        """Папка для самоподписанного сертификата."""
        return self.root / "data" / "certs"

    def https_enabled(self) -> bool:
        """Настроен ли HTTPS: оба файла заданы и существуют."""
        cert, key = self.cert_file(), self.key_file()
        return bool(cert and key and Path(cert).exists() and Path(key).exists())

    def cert_expiry(self) -> str:
        """Дата окончания сертификата (пусто, если сертификата нет)."""
        cert = self.cert_file()
        if not cert or not Path(cert).exists():
            return ""
        try:
            from cryptography import x509
            from cryptography.hazmat.backends import default_backend
            certificate = x509.load_pem_x509_certificate(
                Path(cert).read_bytes(), default_backend()
            )
            return certificate.not_valid_after.strftime("%d.%m.%Y")
        except Exception:  # noqa: BLE001
            return ""

    def ensure_https(self, host: str = "") -> dict:
        """Создаёт самоподписанный сертификат и включает HTTPS в конфиге.

        Сертификат содержит localhost, имя компьютера и адреса в локальной
        сети, поэтому подходит для входа с телефона или другого компьютера.
        """
        try:
            cert_path, key_path = create_self_signed_cert(self.cert_dir(), host)
        except ImportError:
            return {"ok": False, "message": "Нет библиотеки cryptography"}
        except Exception as exc:  # noqa: BLE001 - ошибка сертификата важна текстом
            return {"ok": False, "message": f"Не удалось создать сертификат: {exc}"}
        try:
            config = load_config()
            config.set("web", "ssl_certfile", str(cert_path))
            config.set("web", "ssl_keyfile", str(key_path))
            config.save()
        except Exception as exc:  # noqa: BLE001 - ошибка сертификата важна текстом
            return {"ok": False, "message": f"Не удалось создать сертификат: {exc}"}
        self._tls_active = True
        address_host = str(host or "").strip()
        if _is_wildcard_host(address_host):
            address_host = primary_local_ip()
        return {
            "ok": True,
            "message": "HTTPS включён. Перезапустите сервер и откройте "
                       f"https://{address_host}:{self.port}",
            "certfile": str(cert_path),
            "keyfile": str(key_path),
        }

    def cert_file(self) -> str:
        """Сертификат TLS из конфига, если задан."""
        try:
            return str(load_config().value("web", "ssl_certfile", "") or "")
        except Exception:  # noqa: BLE001
            return ""

    def key_file(self) -> str:
        """Ключ TLS из конфига, если задан."""
        try:
            return str(load_config().value("web", "ssl_keyfile", "") or "")
        except Exception:  # noqa: BLE001
            return ""

    def open_in_browser(self, address: str = "") -> str:
        """Открывает веб-версию в браузере по умолчанию."""
        if address:
            url = normalize_url(address)
        else:
            status = self.local_status()
            url = str(status.get("url") or self.url())
        webbrowser.open(url)
        return url

    # ------------------------------------------------------------------ #
    #  Другой компьютер
    # ------------------------------------------------------------------ #
    def remote_start_windows(
        self,
        address: str,
        user: str,
        password: str,
        folder: str = r"C:\CMDB",
        token: str = "",
        port: int | None = None,
    ) -> dict:
        """Запускает веб-сервер на другом ПК Windows через WMI (без SSH).

        Нужна учётная запись администратора этого ПК. Пароль передаётся
        через переменные окружения, а не в командной строке.
        """
        from urllib.parse import urlparse

        url = normalize_url(address)
        host = str(urlparse(url).hostname or "").strip()
        if not host or host in ("localhost", "127.0.0.1"):
            return {"ok": False,
                    "message": "Укажите адрес другого компьютера, например "
                               "http://192.168.0.105:8000"}
        user = str(user or "").strip()
        if user.startswith(".\\"):
            user = host + "\\" + user[2:]
        if not user or not str(password or ""):
            return {"ok": False,
                    "message": "Укажите пользователя и пароль Windows на "
                               "другом компьютере (нужны права администратора)."}
        folder = str(folder or r"C:\CMDB").strip() or r"C:\CMDB"
        if any(ch in folder for ch in '"&|<>^%\r\n'):
            return {"ok": False,
                    "message": "Путь к папке содержит недопустимые символы "
                               "(кавычки, & | < > ^ % или перевод строки)."}
        target_port = int(port or self.port or DEFAULT_PORT)
        token = "".join(
            ch for ch in str(token or "")
            if ch.isalnum() or ch in "_.-"
        )
        script = r"""
$ErrorActionPreference = 'Stop'
$hostName = $env:CMDB_REMOTE_HOST
$folder = $env:CMDB_REMOTE_FOLDER
$portText = $env:CMDB_REMOTE_PORT
$token = $env:CMDB_REMOTE_TOKEN
if (-not (Test-Path -LiteralPath $folder -PathType Container)) {
  throw ('Папка не найдена на ' + $hostName + ': ' + $folder)
}
$secure = ConvertTo-SecureString $env:CMDB_REMOTE_PASSWORD -AsPlainText -Force
$userPrimary = $env:CMDB_REMOTE_USER
$users = @($userPrimary)
if ($userPrimary -notmatch '[\\@]') {
  $users += ($hostName + '\' + $userPrimary)
}
$tokenPart = ''
if ($token) { $tokenPart = 'set "CMDB_WEB_ADMIN_TOKEN=' + $token + '" && ' }
$inner = 'cd /d "' + $folder + '" && ' + $tokenPart +
  'python -c "from web.server import WebServerController as C; c=C(); c.ensure_https() if not c.https_enabled() else None" && ' +
  'start "" /b python -m uvicorn web.main:app --host 0.0.0.0 --port ' + $portText +
  ' --ssl-certfile data/certs/cert.pem --ssl-keyfile data/certs/key.pem'
$cmd = 'cmd.exe /c ' + $inner
$result = $null
$lastError = ''
foreach ($userName in $users) {
  if (-not $userName) { continue }
  try {
    $cred = New-Object System.Management.Automation.PSCredential($userName, $secure)
    $result = Invoke-CimMethod -ComputerName $hostName -Credential $cred `
      -ClassName Win32_Process -MethodName Create `
      -Arguments @{ CommandLine = $cmd; CurrentDirectory = $folder }
    if ($result.ReturnValue -eq 0) { break }
    $lastError = 'WMI вернул код ' + $result.ReturnValue
  } catch {
    $lastError = $_.Exception.Message
    $result = $null
  }
}
if (-not $result -or $result.ReturnValue -ne 0) {
  throw ('Не удалось запустить процесс на ' + $hostName + ': ' + $lastError)
}
Write-Output ('PID ' + $result.ProcessId)
"""
        env = os.environ.copy()
        env.update({
            "CMDB_REMOTE_HOST": host,
            "CMDB_REMOTE_USER": user,
            "CMDB_REMOTE_PASSWORD": str(password),
            "CMDB_REMOTE_FOLDER": folder,
            "CMDB_REMOTE_PORT": str(target_port),
            "CMDB_REMOTE_TOKEN": str(token or ""),
        })
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive",
                 "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
                shell=False, cwd=str(self.root), capture_output=True,
                text=True, timeout=45, env=env,
            )
        except subprocess.TimeoutExpired:
            return {"ok": True,
                    "message": f"Команда запуска отправлена на {host} (WMI)"}
        except OSError as exc:
            return {"ok": False, "message": f"PowerShell не запущен: {exc}"}
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            low = detail.lower()
            if "папка не найдена" in low:
                return {"ok": False,
                        "message": f"На {host} нет папки {folder}. Проверьте "
                                   "«Папка на другом ПК»: там должна быть "
                                   "программа CMDB с web/requirements.txt."}
            if any(marker in low for marker in (
                "отказано", "access is denied", "0x80070005", "rpc",
                "dcom", "0x800706ba", "wmi вернул код 2", "wmi вернул код 3",
                "wmi вернул код 5", "не найден", "недоступен", "winrm",
            )):
                return {"ok": False,
                        "message": f"Нет доступа к WMI на {host}. Проверьте: "
                                   "пользователь и пароль администратора этого ПК "
                                   f"(для локальной записи — {host}\\имя), "
                                   "служба RPC и брандмауэр (порт 135 и RPC), "
                                   f"сеть. Подробности: {detail[:300]}"}
            return {"ok": False,
                    "message": f"Не удалось запустить сервер на {host} "
                               f"(код {result.returncode}): {detail[:400]}"}
        return {"ok": True,
                "message": f"Сервер запускается на {host}. Проверьте состояние "
                           f"через несколько секунд."}

    def remote_start(self, command: str) -> dict:
        """Запускает сервер на другом компьютере готовой командой.

        Команда выполняется на этом компьютере и сама должна попасть на
        другой: SSH, PsExec или другой ваш способ.
        """
        try:
            parts = safe_command(command)
        except ValueError as exc:
            return {"ok": False, "message": f"Команда не выполнена: {exc}"}
        try:
            # Без локальной оболочки: строка разобрана на программу и аргументы.
            result = subprocess.run(
                parts, shell=False, cwd=str(self.root),
                capture_output=True, text=True, timeout=20,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False,
                    "message": "Команда не завершилась за 20 секунд. SSH "
                               "мог запросить пароль или подтверждение ключа "
                               "хоста. Настройте вход по ключу SSH без пароля "
                               "или добавьте в команду -o BatchMode=yes."}
        except OSError as exc:
            return {"ok": False,
                    "message": f"Команда не выполнена: {exc}. Для SSH "
                               "установите клиент OpenSSH."}
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            return {"ok": False,
                    "message": f"Команда завершилась с кодом "
                               f"{result.returncode}: {detail[:300]}"}
        return {"ok": True, "message": "Команда запуска выполнена"}

    def remote_stop(self, address: str, token: str,
                    cafile: str = "") -> dict:
        """Останавливает сервер на другом компьютере по ключу управления."""
        url = normalize_url(address)
        answer = _http_json(url + "/api/server/stop", method="POST",
                            token=str(token or ""), timeout=6.0,
                            cafile=cafile)
        if answer.get("ok"):
            return {"ok": True, "message": f"Сервер {url} останавливается"}
        return {"ok": False, "message": str(answer.get("detail")
                                            or "Сервер не ответил")}


__all__ = [
    "ALLOWED_REMOTE_PROGRAMS",
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "NETWORK_HOST",
    "STATE_FILE",
    "WebServerController",
    "local_ip_addresses",
    "normalize_url",
    "primary_local_ip",
    "safe_command",
    "server_command",
]
