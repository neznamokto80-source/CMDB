"""Локальный HTTP веб-версии (3.8.1).

Локально (127.0.0.1, ::1, localhost) веб-версия работает без сертификата,
вход и cookie сеанса тоже. По сети и с внешнего адреса нужен только HTTPS.
"""
from __future__ import annotations

import os
import secrets
import socket
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from web import server as server_module  # noqa: E402
from web.main import create_app  # noqa: E402
from web.security import (  # noqa: E402
    WebSettings,
    is_local_host,
    plain_http_allowed,
)
from web.server import WebServerController  # noqa: E402

SECRET = secrets.token_urlsafe(32)
HTTPS_ERROR = "Служба работает только по HTTPS"


def _client(tmp_path, base_url: str = "https://testserver") -> TestClient:
    app = create_app(
        str(tmp_path / "cmdb.db"),
        settings=WebSettings(secret=SECRET, password_iterations=1000),
    )
    return TestClient(app, base_url=base_url, follow_redirects=False)


def _login(client: TestClient):
    return client.post(
        "/login",
        data={"login": "admin",
              "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    )


# --------------------------------------------------------------------- #
#  HTTP: локально можно, снаружи нельзя
# --------------------------------------------------------------------- #
def test_local_hosts_are_local():
    for host in ("127.0.0.1", "127.0.0.1:8000", "::1", "[::1]:8000",
                 "localhost", "localhost:8000", "LOCALHOST"):
        assert is_local_host(host) is True, host
        assert plain_http_allowed("/login", host) is True, host
    for host in ("192.168.0.10", "0.0.0.0", "10.0.0.5", "example.com", ""):
        assert is_local_host(host) is False, host
        assert plain_http_allowed("/login", host) is False, host


@pytest.mark.parametrize("base_url", [
    "http://127.0.0.1", "http://localhost", "http://[::1]",
])
def test_http_local_is_allowed(tmp_path, base_url):
    client = _client(tmp_path, base_url=base_url)
    assert client.get("/login").status_code == 200
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("base_url", [
    "http://192.168.0.10", "http://0.0.0.0", "http://testserver",
])
def test_http_external_is_refused(tmp_path, base_url):
    client = _client(tmp_path, base_url=base_url)
    login = client.get("/login")
    assert login.status_code == 403
    assert HTTPS_ERROR in login.text
    health = client.get("/health")
    assert health.status_code == 403
    assert HTTPS_ERROR in health.text


# --------------------------------------------------------------------- #
#  HTTPS работает как раньше
# --------------------------------------------------------------------- #
def test_https_still_works(tmp_path):
    client = _client(tmp_path, base_url="https://testserver")
    assert client.get("/login").status_code == 200
    response = _login(client)
    assert response.status_code == 303
    assert "Strict-Transport-Security" in client.get("/login").headers
    cookie = response.headers.get("set-cookie", "")
    assert "cmdb_session=" in cookie
    assert "secure" in cookie.lower()
    assert "httponly" in cookie.lower()


# --------------------------------------------------------------------- #
#  Cookie: без Secure на локальном HTTP, с Secure на HTTPS
# --------------------------------------------------------------------- #
def test_cookie_without_secure_on_local_http(tmp_path):
    client = _client(tmp_path, base_url="http://127.0.0.1")
    response = _login(client)
    assert response.status_code == 303
    cookie = response.headers.get("set-cookie", "")
    assert "cmdb_session=" in cookie
    assert "secure" not in cookie.lower()
    assert "httponly" in cookie.lower()
    # Cookie принята браузером: сеанс администратора виден в /health.
    details = client.get("/health").json()
    assert "schema_version" in details


def test_cookie_with_secure_on_https(tmp_path):
    client = _client(tmp_path, base_url="https://testserver")
    response = _login(client)
    assert response.status_code == 303
    cookie = response.headers.get("set-cookie", "")
    assert "secure" in cookie.lower()


# --------------------------------------------------------------------- #
#  Запуск из окна «Веб-сервер»
# --------------------------------------------------------------------- #
class _FakeProcess:
    def __init__(self, *args, **kwargs):
        self.pid = 4242

    def poll(self):
        return None


def _free_port() -> int:
    """Свободный локальный порт: тесты не зависят от занятого порта 8000."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _controller(tmp_path, monkeypatch, cert: str = "", key: str = ""):
    controller = WebServerController(
        root=tmp_path, db_path=tmp_path / "cmdb.db"
    )
    controller.cert_file = lambda: cert
    controller.key_file = lambda: key
    controller.secret_key = lambda: SECRET
    return controller


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_start_local_without_cert_on_local_host(tmp_path, monkeypatch, host):
    calls = {"http": 0}

    def fake_json(url, method="GET", token="", timeout=5.0, **_kwargs):
        calls["http"] += 1
        if calls["http"] == 1:
            return {"ok": False, "detail": "нет ответа"}
        return {"ok": True}

    captured: dict = {}

    def fake_popen(command, **kwargs):
        captured["command"] = command
        return _FakeProcess()

    monkeypatch.setattr(server_module, "_http_json", fake_json)
    monkeypatch.setattr(
        server_module, "subprocess",
        SimpleNamespace(Popen=fake_popen, CREATE_NEW_PROCESS_GROUP=0,
                        STDOUT=-2),
    )
    controller = _controller(tmp_path, monkeypatch)
    port = _free_port()
    result = controller.start_local(host, port)
    assert result["ok"] is True
    assert "Сервер запущен" in result["message"]
    command = captured["command"]
    assert "--ssl-certfile" not in command
    assert "--ssl-keyfile" not in command
    assert command[command.index("--host") + 1] == host


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.0.10"])
def test_start_local_without_cert_on_network_host_fails(
    tmp_path, monkeypatch, host
):
    def fail_popen(*args, **kwargs):  # pragma: no cover - не должен вызываться
        raise AssertionError("сервер не должен запускаться")

    monkeypatch.setattr(
        server_module, "subprocess",
        SimpleNamespace(Popen=fail_popen, CREATE_NEW_PROCESS_GROUP=0,
                        STDOUT=-2),
    )
    controller = _controller(tmp_path, monkeypatch)
    result = controller.start_local(host, 8000)
    assert result["ok"] is False
    assert "HTTPS не настроен" in result["message"]
    assert "web.ssl_certfile" in result["message"]


def test_plain_http_requires_loopback_peer():
    """Заголовок Host нельзя подделать: сеть по peer — только HTTPS."""
    assert plain_http_allowed("/login", "127.0.0.1", "127.0.0.1") is True
    assert plain_http_allowed("/login", "127.0.0.1", "testclient") is True
    assert plain_http_allowed("/login", "127.0.0.1", "192.168.1.10") is False
    assert plain_http_allowed("/login", "127.0.0.1", "10.0.0.5") is False


def test_http_json_keeps_tls_verification(monkeypatch):
    """Ключ управления не идёт по каналу без проверки сертификата."""
    import ssl

    contexts: list = []
    original = ssl.create_default_context

    def spy(*args, **kwargs):
        context = original(*args, **kwargs)
        contexts.append(context)
        return context

    monkeypatch.setattr(server_module.ssl, "create_default_context", spy)
    answer = server_module._http_json(
        "https://127.0.0.1:1/health", token="x", timeout=0.2
    )
    assert answer["ok"] is False
    assert contexts
    for context in contexts:
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True
