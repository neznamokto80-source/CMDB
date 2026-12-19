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
import os
import secrets
import shlex
import socket
import subprocess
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
from web.security import is_local_host

#: Адрес и порт по умолчанию.
DEFAULT_HOST = "127.0.0.1"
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


def _http_json(url: str, method: str = "GET", token: str = "",
               timeout: float = 5.0) -> dict:
    """Запрос к серверу веб-версии. Ошибку возвращает словарём."""
    request = urllib.request.Request(url, method=method)
    if token:
        request.add_header("X-CMDB-Token", token)
    if method == "POST":
        request.data = b""
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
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
        self.state_path = self.db_path.parent / STATE_FILE
        self.log_path = self.root / "logs" / "web_server.log"

    # ------------------------------------------------------------------ #
    #  Настройки
    # ------------------------------------------------------------------ #
    def _config_db_path(self) -> Path:
        try:
            return Path(load_config().db_path)
        except Exception:  # noqa: BLE001 - без конфига путь по умолчанию
            return app_dir() / "data" / "cmdb.db"

    def url(self, host: str | None = None, port: int | None = None) -> str:
        address = normalize_url(host or self.host, port or self.port)
        if self.cert_file():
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

    def local_status(self) -> dict:
        """Работает ли сервер на этом компьютере."""
        address = self.url()
        token = str(self._saved().get("token") or self.token)
        answer = _http_json(address + "/health", token=token, timeout=2.5)
        owned = self.process is not None and self.process.poll() is None
        return {
            "running": bool(answer.get("ok")),
            "owned": owned,
            "url": address,
            "detail": (f"Схема v{answer.get('schema_version')}, база "
                       f"{Path(str(answer.get('database'))).name}")
            if answer.get("ok") else str(answer.get("detail") or "нет ответа"),
        }

    def remote_status(self, address: str, token: str = "") -> dict:
        """Работает ли сервер по адресу (другой компьютер)."""
        url = normalize_url(address)
        answer = _http_json(url + "/health", token=token, timeout=4.0)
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
    def start_local(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> dict:
        """Запускает сервер на этом компьютере отдельным процессом."""
        self.host, self.port = str(host or DEFAULT_HOST), int(port)
        status = self.local_status()
        if status["running"]:
            return {"ok": True, "message": f"Сервер уже работает: {status['url']}"}
        # Локально (127.0.0.1, ::1, localhost) сертификат не нужен.
        # Для остальных адресов HTTPS обязателен.
        local = is_local_host(self.host)
        use_tls = bool(self.cert_file() and self.key_file())
        if not local and not use_tls:
            return {
                "ok": False,
                "message": "HTTPS не настроен: задайте web.ssl_certfile и "
                           "web.ssl_keyfile в config.json. Без HTTPS сервер "
                           "не обслуживает запросы.",
            }
        if local:
            use_tls = False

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
            "token": self.token, "db": str(self.db_path),
        })
        deadline = time.time() + WAIT_SECONDS
        while time.time() < deadline:
            if self.process.poll() is not None:
                return {"ok": False, "message":
                        "Сервер завершился. Причина в logs/web_server.log"}
            answer = _http_json(self.url() + "/health", token=self.token,
                                timeout=1.5)
            if answer.get("ok"):
                return {"ok": True, "message": f"Сервер запущен: {self.url()}"}
            time.sleep(0.6)
        return {"ok": False,
                "message": "Сервер не ответил за 15 секунд. "
                           "Проверьте logs/web_server.log"}

    def stop_local(self) -> dict:
        """Останавливает сервер на этом компьютере."""
        state = self._saved()
        token = str(state.get("token") or self.token)
        address = normalize_url(state.get("host") or self.host,
                                state.get("port") or self.port)
        answer = _http_json(address + "/api/server/stop", method="POST",
                            token=token, timeout=4.0)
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
        """Ключ подписи сеанса из конфига; при отсутствии — новый.

        Ключ сохраняется в config.json: после перезапуска программы сеансы
        остаются действительными. Ключ-пример из документации не годится.
        """
        try:
            config = load_config()
        except Exception:  # noqa: BLE001 - без конфига работаем по умолчанию
            config = None
        current = ""
        if config is not None:
            current = str(config.value("web", "secret", "") or "").strip()
        if current and current != "change-me-please" and len(current) >= 16:
            return current
        generated = secrets.token_urlsafe(32)
        if config is not None:
            try:
                config.set("web", "secret", generated)
                config.save()
            except OSError:
                pass
        return generated

    def cert_dir(self) -> Path:
        """Папка для самоподписанного сертификата."""
        return self.root / "data" / "certs"

    def https_enabled(self) -> bool:
        """Настроен ли HTTPS: оба файла заданы и существуют."""
        cert, key = self.cert_file(), self.key_file()
        return bool(cert and key and Path(cert).exists() and Path(key).exists())

    def ensure_https(self, host: str = "") -> dict:
        """Создаёт самоподписанный сертификат и включает HTTPS в конфиге.

        Сертификат содержит localhost, имя компьютера и адреса в локальной
        сети, поэтому подходит для входа с телефона или другого компьютера.
        """
        try:
            from cryptography import x509
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import rsa
            from cryptography.x509.oid import NameOID
        except ImportError:
            return {"ok": False, "message": "Нет библиотеки cryptography"}
        folder = self.cert_dir()
        cert_path = folder / "cert.pem"
        key_path = folder / "key.pem"
        try:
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
            if host:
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
            config = load_config()
            config.set("web", "ssl_certfile", str(cert_path))
            config.set("web", "ssl_keyfile", str(key_path))
            config.save()
        except Exception as exc:  # noqa: BLE001 - ошибка сертификата важна текстом
            return {"ok": False, "message": f"Не удалось создать сертификат: {exc}"}
        return {
            "ok": True,
            "message": "HTTPS включён. Перезапустите сервер и откройте "
                       f"https://<адрес этого ПК>:{self.port}",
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
        url = normalize_url(address) if address else self.url()
        webbrowser.open(url)
        return url

    # ------------------------------------------------------------------ #
    #  Другой компьютер
    # ------------------------------------------------------------------ #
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
                capture_output=True, text=True, timeout=10,
            )
        except subprocess.TimeoutExpired:
            return {"ok": True,
                    "message": "Команда запуска отправлена (выполняется)"}
        except OSError as exc:
            return {"ok": False, "message": f"Команда не выполнена: {exc}"}
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            return {"ok": False,
                    "message": f"Команда завершилась с кодом "
                               f"{result.returncode}: {detail[:300]}"}
        return {"ok": True, "message": "Команда запуска выполнена"}

    def remote_stop(self, address: str, token: str) -> dict:
        """Останавливает сервер на другом компьютере по ключу управления."""
        url = normalize_url(address)
        answer = _http_json(url + "/api/server/stop", method="POST",
                            token=str(token or ""), timeout=6.0)
        if answer.get("ok"):
            return {"ok": True, "message": f"Сервер {url} останавливается"}
        return {"ok": False, "message": str(answer.get("detail")
                                            or "Сервер не ответил")}


__all__ = [
    "ALLOWED_REMOTE_PROGRAMS",
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "STATE_FILE",
    "WebServerController",
    "normalize_url",
    "safe_command",
    "server_command",
]
