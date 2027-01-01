"""Запуск веб-сервера из собранного EXE (3.8.2).

В EXE sys.executable — это сам CMDB.exe, поэтому `-m uvicorn` не работает.
Кнопка «Запустить» вызывает `CMDB.exe --serve-web --host ... --port ...`.
"""
from __future__ import annotations

import secrets
import socket
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

SECRET = secrets.token_urlsafe(32)


# --------------------------------------------------------------------- #
#  Команда запуска: EXE и исходники
# --------------------------------------------------------------------- #
def test_server_command_frozen_uses_serve_web(monkeypatch):
    from web.server import server_command

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\CMDB\CMDB.exe")
    command = server_command("127.0.0.1", 8000)
    assert command == [
        r"C:\CMDB\CMDB.exe", "--serve-web",
        "--host", "127.0.0.1", "--port", "8000",
    ]
    assert "-m" not in command
    assert "uvicorn" not in command


def test_server_command_frozen_with_tls(monkeypatch):
    from web.server import server_command

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\CMDB\CMDB.exe")
    command = server_command("0.0.0.0", 8443, "C:/certs/cert.pem", "C:/certs/key.pem")
    assert command[:2] == [r"C:\CMDB\CMDB.exe", "--serve-web"]
    assert command[command.index("--host") + 1] == "0.0.0.0"
    assert command[command.index("--port") + 1] == "8443"
    assert command[command.index("--ssl-certfile") + 1] == "C:/certs/cert.pem"
    assert command[command.index("--ssl-keyfile") + 1] == "C:/certs/key.pem"


def test_server_command_not_frozen_uses_uvicorn(monkeypatch):
    from web.server import server_command

    monkeypatch.delattr(sys, "frozen", raising=False)
    command = server_command("127.0.0.1", 8000)
    assert command[:5] == [
        sys.executable, "-m", "uvicorn", "web.main:app", "--host",
    ]
    assert command[-2:] == ["--port", "8000"]
    assert "--ssl-certfile" not in command


def _free_port() -> int:
    """Свободный локальный порт: тест не зависит от занятого порта 8000."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_start_local_in_frozen_uses_serve_web(tmp_path, monkeypatch):
    from web import server as server_module
    from web.server import WebServerController

    calls = {"http": 0, "command": None}

    def fake_json(url, method="GET", token="", timeout=5.0, **_kwargs):
        calls["http"] += 1
        if calls["http"] == 1:
            return {"ok": False, "detail": "нет ответа"}
        return {"ok": True}

    class FakeProcess:
        pid = 4242

        def poll(self):
            return None

    def fake_popen(command, **kwargs):
        calls["command"] = list(command)
        return FakeProcess()

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\CMDB\CMDB.exe")
    monkeypatch.setattr(server_module, "_http_json", fake_json)
    monkeypatch.setattr(
        server_module, "subprocess",
        SimpleNamespace(Popen=fake_popen, CREATE_NEW_PROCESS_GROUP=0,
                        STDOUT=-2),
    )
    controller = WebServerController(
        root=tmp_path, db_path=tmp_path / "cmdb.db"
    )
    controller.cert_file = lambda: ""
    controller.key_file = lambda: ""
    controller.secret_key = lambda: SECRET

    port = _free_port()
    result = controller.start_local("127.0.0.1", port)

    assert result["ok"] is True
    command = calls["command"]
    assert command[:2] == [r"C:\CMDB\CMDB.exe", "--serve-web"]
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert command[command.index("--port") + 1] == str(port)
    assert "-m" not in command


# --------------------------------------------------------------------- #
#  Разбор аргументов --serve-web
# --------------------------------------------------------------------- #
def _parse(argv):
    import main

    return main.parse_args(argv)


def test_serve_web_args_valid():
    args = _parse([
        "--serve-web", "--host", "127.0.0.1", "--port", "8000",
        "--ssl-certfile", "cert.pem", "--ssl-keyfile", "key.pem",
    ])
    assert args.serve_web is True
    assert args.host == "127.0.0.1"
    assert args.port == 8000
    assert args.ssl_certfile == "cert.pem"
    assert args.ssl_keyfile == "key.pem"


def test_serve_web_args_minimal():
    args = _parse(["--serve-web", "--host", "localhost", "--port", "8001"])
    assert args.serve_web is True
    assert args.host == "localhost"
    assert args.port == 8001
    assert args.ssl_certfile == ""
    assert args.ssl_keyfile == ""


def test_old_args_still_work():
    args = _parse(["--db", "data/test.db", "--seed-demo", "5"])
    assert args.serve_web is False
    assert args.db == "data/test.db"
    assert args.seed_demo == 5


@pytest.mark.parametrize("argv", [
    ["--serve-web"],
    ["--serve-web", "--port", "8000"],
    ["--serve-web", "--host", "127.0.0.1"],
    ["--serve-web", "--host", "", "--port", "8000"],
    ["--serve-web", "--host", "127.0.0.1", "--port", "0"],
    ["--serve-web", "--host", "127.0.0.1", "--port", "65536"],
    ["--serve-web", "--host", "127.0.0.1", "--port", "-1"],
    ["--serve-web", "--host", "127.0.0.1", "--port", "abc"],
    ["--serve-web", "--host", "127.0.0.1", "--port", "8000",
     "--ssl-certfile", "cert.pem"],
    ["--serve-web", "--host", "127.0.0.1", "--port", "8000",
     "--ssl-keyfile", "key.pem"],
])
def test_serve_web_args_invalid(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        _parse(argv)
    assert exc.value.code == 2
    assert "error" in capsys.readouterr().err


def test_serve_web_runs_uvicorn_with_app(monkeypatch, capsys):
    import main

    captured: dict = {}

    def fake_run(app, **kwargs):
        captured["app"] = app
        captured["kwargs"] = kwargs

    fake_uvicorn = SimpleNamespace(run=fake_run)
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)
    monkeypatch.setenv("CMDB_WEB_SECRET", SECRET)

    args = SimpleNamespace(
        serve_web=True, host="127.0.0.1", port=8000,
        ssl_certfile="", ssl_keyfile="",
    )
    assert main.serve_web(args) == 0
    assert callable(captured["app"])
    assert captured["kwargs"] == {"host": "127.0.0.1", "port": 8000}

    main.serve_web(SimpleNamespace(
        serve_web=True, host="0.0.0.0", port=8443,
        ssl_certfile="cert.pem", ssl_keyfile="key.pem",
    ))
    assert captured["kwargs"] == {
        "host": "0.0.0.0", "port": 8443,
        "ssl_certfile": "cert.pem", "ssl_keyfile": "key.pem",
    }
    assert "Веб-сервер CMDB" in capsys.readouterr().out
