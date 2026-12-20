"""
Служба Windows для веб-сервера CMDB.

Установка и управление из GUI: окно «Веб-сервер» → блок «Служба Windows».
Служба запускает тот же веб-сервер (`main.py --serve-web ...`) и
останавливает его при остановке службы. Настройки запуска хранятся в
`data/web_service.json`.

Для установки нужны права администратора. Если pywin32 не установлен,
интерфейс покажет, что установить.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SERVICE_NAME = "CMDBWeb"
SERVICE_DISPLAY_NAME = "CMDB Web Server"
SERVICE_DESCRIPTION = (
    "Веб-версия CMDB: запускает uvicorn с настройками config.json"
)
ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "data" / "web_service.json"
LOG_FILE = ROOT / "logs" / "web_service.log"


def _service_command(host: str, port: int, cert: str = "",
                     key: str = "") -> list[str]:
    args = ["--serve-web", "--host", str(host), "--port", str(int(port))]
    if cert and key:
        args += ["--ssl-certfile", str(cert), "--ssl-keyfile", str(key)]
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, str(ROOT / "main.py"), *args]


def save_service_settings(host: str, port: int, cert: str = "",
                          key: str = "") -> None:
    """Сохраняет команду запуска для службы Windows."""
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps({
            "command": _service_command(host, port, cert, key),
            "cwd": str(ROOT),
            "log": str(LOG_FILE),
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def component_status() -> dict:
    """Проверяет, можно ли управлять службой Windows с этого компьютера."""
    if os.name != "nt":
        return {
            "ok": False,
            "message": "Служба Windows доступна только в Windows.",
        }
    try:
        import win32serviceutil  # noqa: F401
        import win32service  # noqa: F401
        import servicemanager  # noqa: F401
        import win32event  # noqa: F401
    except ImportError:
        return {
            "ok": False,
            "message": "Не установлен pywin32.",
            "hint": "Выполните: python -m pip install pywin32 и перезапустите программу.",
        }
    return {"ok": True, "message": ""}


def service_status() -> dict:
    """Проверяет, установлена ли служба: установлена ли и запущена ли."""
    check = component_status()
    if not check.get("ok"):
        return {"installed": False, "state": "", "message": check["message"],
                "hint": check.get("hint", "")}
    try:
        import win32service
        import win32serviceutil
        status = win32serviceutil.QueryServiceStatus(SERVICE_NAME)
        current = int(status[1])
        states = {
            win32service.SERVICE_STOPPED: "остановлена",
            win32service.SERVICE_START_PENDING: "запускается",
            win32service.SERVICE_STOP_PENDING: "останавливается",
            win32service.SERVICE_RUNNING: "работает",
        }
        state = states.get(current, "состояние " + str(current))
        return {"installed": True, "state": "running" if current ==
                win32service.SERVICE_RUNNING else "stopped",
                "message": f"Служба {SERVICE_NAME}: {state}."}
    except Exception as exc:  # noqa: BLE001 - служба может быть не установлена
        text = str(exc)
        winerror = getattr(exc, "winerror", None)
        lowered = text.lower()
        if (winerror == 1060
                or "1060" in text
                or "не существует" in lowered
                or "does not exist" in lowered):
            return {"installed": False, "state": "",
                    "message": "Служба Windows ещё не установлена."}
        return {"installed": False, "state": "",
                "message": f"Не удалось проверить службу: {exc}"}


def _run_script(*arguments: str) -> dict:
    script = Path(__file__).resolve()
    try:
        answer = subprocess.run(
            [sys.executable, str(script), *arguments],
            cwd=str(ROOT), capture_output=True, text=True, timeout=30,
        )
    except Exception as exc:  # noqa: BLE001 - показываем причину
        return {"ok": False, "message": f"Не удалось выполнить: {exc}"}
    text = ((answer.stdout or "") + (answer.stderr or "")).strip()
    lowered = text.lower()
    access_denied = (
        "отказано в доступе" in lowered
        or "access is denied" in lowered
        or "(5)" in text
    )
    # pywin32 при отказе в доступе печатает «Error installing service: …» и всё
    # равно завершается с кодом 0, поэтому смотрим и текст вывода.
    failed = (
        answer.returncode != 0
        or "error installing service" in lowered
        or "error starting service" in lowered
        or "error stopping service" in lowered
        or "error removing service" in lowered
        or "error opening service" in lowered
        or "traceback" in lowered
    )
    if failed:
        if access_denied:
            return {"ok": False,
                    "message": "Нужны права администратора. Запустите программу "
                               "от имени администратора и повторите."}
        return {"ok": False, "message": text or
                f"Команда завершилась с кодом {answer.returncode}."}
    return {"ok": True, "message": text or "Готово."}


def install_service(host: str, port: int, cert: str = "",
                    key: str = "") -> dict:
    """Устанавливает службу с автозапуском при старте Windows."""
    check = component_status()
    if not check.get("ok"):
        return {"ok": False,
                "message": check["message"] + "\n" + check.get("hint", "")}
    save_service_settings(host, port, cert, key)
    result = _run_script("--startup", "auto", "install")
    if result.get("ok"):
        status = service_status()
        if not status.get("installed"):
            return {"ok": False,
                    "message": "Служба не установлена: " +
                               str(status.get("message") or "проверьте права")}
        result["message"] = (
            f"Служба {SERVICE_NAME} установлена. Автозапуск при старте "
            "Windows включён. Запустите её кнопкой «Запустить службу»."
        )
    return result


def start_service() -> dict:
    check = component_status()
    if not check.get("ok"):
        return {"ok": False,
                "message": check["message"] + "\n" + check.get("hint", "")}
    result = _run_script("start")
    if result.get("ok"):
        result["message"] = f"Служба {SERVICE_NAME} запущена."
    return result


def stop_service() -> dict:
    check = component_status()
    if not check.get("ok"):
        return {"ok": False,
                "message": check["message"] + "\n" + check.get("hint", "")}
    result = _run_script("stop")
    if result.get("ok"):
        result["message"] = f"Служба {SERVICE_NAME} остановлена."
    return result


def remove_service() -> dict:
    check = component_status()
    if not check.get("ok"):
        return {"ok": False,
                "message": check["message"] + "\n" + check.get("hint", "")}
    result = _run_script("remove")
    if result.get("ok"):
        result["message"] = f"Служба {SERVICE_NAME} удалена."
    return result

try:  # pywin32 нужен только для работы самой службы
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    class CmdbWebService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = SERVICE_DISPLAY_NAME
        _svc_description_ = SERVICE_DESCRIPTION

        def __init__(self, args):
            win32serviceutil.ServiceFramework.__init__(self, args)
            self.stop_event = win32event.CreateEvent(None, 0, 0, None)
            self.process = None

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self.stop_event)
            self._stop_child()

        def _stop_child(self):
            process = self.process
            if process is not None and process.poll() is None:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True, timeout=10,
                    )
                except Exception:
                    try:
                        process.terminate()
                    except Exception:
                        pass

        def SvcDoRun(self):
            servicemanager.LogMsg(
                servicemanager.EVENTLOG_INFORMATION_TYPE,
                servicemanager.PYS_SERVICE_STARTED,
                (self._svc_name_, ""),
            )
            try:
                data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                command = list(data["command"])
                cwd = str(data.get("cwd") or ROOT)
                log_path = Path(data.get("log") or LOG_FILE)
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as log:
                    self.process = subprocess.Popen(
                        command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                    )
                    while win32event.WaitForSingleObject(
                        self.stop_event, 1000
                    ) != win32event.WAIT_OBJECT_0:
                        if self.process.poll() is not None:
                            break
            except Exception as exc:
                servicemanager.LogErrorMsg(f"CMDB web service: {exc}")
            finally:
                self._stop_child()
                servicemanager.LogMsg(
                    servicemanager.EVENTLOG_INFORMATION_TYPE,
                    servicemanager.PYS_SERVICE_STOPPED,
                    (self._svc_name_, ""),
                )
except ImportError:  # pragma: no cover - без pywin32 служба не создаётся
    CmdbWebService = None  # type: ignore[assignment]


if __name__ == "__main__":
    if CmdbWebService is None:
        print("Не установлен pywin32: python -m pip install pywin32",
              file=sys.stderr)
        raise SystemExit(2)
    win32serviceutil.HandleCommandLine(CmdbWebService)


__all__ = [
    "SERVICE_NAME", "SERVICE_DISPLAY_NAME", "component_status",
    "service_status", "install_service", "start_service", "stop_service",
    "remove_service", "save_service_settings", "CmdbWebService",
]
