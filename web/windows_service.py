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

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import traceback
import uuid
from pathlib import Path

# Скрипт запускается и как отдельный файл (python web/windows_service.py):
# добавляем корень проекта, чтобы импортировать utils.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from utils.paths import app_dir  # noqa: E402 - нужен путь после правки sys.path

SERVICE_NAME = "CMDBWeb"
SERVICE_DISPLAY_NAME = "CMDB Web Server"
SERVICE_DESCRIPTION = (
    "Веб-версия CMDB: запускает uvicorn с настройками config.json"
)
# Каталог рядом с EXE (или корень проекта): один и тот же для GUI и службы,
# даже если GUI запущен из собранного EXE.
ROOT = app_dir()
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


def _service_host_command() -> list[str]:
    """Команда для службы Windows: сам EXE (или python main.py).

    Служба не зависит от установленного Python и pywin32: её запускает
    Windows напрямую из CMDB.exe, а внутри EXE уже есть всё нужное.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--service-run"]
    return [sys.executable, str(ROOT / "main.py"), "--service-run"]


def _service_image_path() -> str:
    """Строка ImagePath для диспетчера служб Windows."""
    return subprocess.list2cmdline(_service_host_command())


def _ensure_web_secret() -> None:
    """Создаёт ключ подписи сеанса в config.json, если его ещё нет.

    Без ключа веб-сервер под службой завершается с ошибкой, поэтому ключ
    сохраняется до установки/запуска службы.
    """
    try:
        from web.server import WebServerController

        WebServerController(root=ROOT).secret_key()
    except Exception:  # noqa: BLE001 - ошибку покажет запуск сервера
        pass


def save_service_settings(host: str, port: int, cert: str = "",
                          key: str = "") -> None:
    """Сохраняет команду запуска для службы Windows."""
    _ensure_web_secret()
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


def _status_text(current: int) -> str:
    """Текст состояния службы по коду Windows."""
    import win32service

    states = {
        win32service.SERVICE_STOPPED: "остановлена",
        win32service.SERVICE_START_PENDING: "запускается",
        win32service.SERVICE_STOP_PENDING: "останавливается",
        win32service.SERVICE_RUNNING: "работает",
        win32service.SERVICE_PAUSED: "приостановлена",
    }
    return states.get(current, "состояние " + str(current))


def service_status() -> dict:
    """Проверяет, установлена ли служба и запущена ли она."""
    check = component_status()
    if not check.get("ok"):
        return {"installed": False, "state": "", "message": check["message"],
                "hint": check.get("hint", "")}
    try:
        import pywintypes
        import win32service

        scm = win32service.OpenSCManager(
            None, None, win32service.SC_MANAGER_CONNECT
        )
        try:
            try:
                handle = win32service.OpenService(
                    scm, SERVICE_NAME, win32service.SERVICE_QUERY_STATUS
                )
            except pywintypes.error as exc:
                if getattr(exc, "winerror", None) == 1060:
                    return {"installed": False, "state": "",
                            "message": "Служба Windows ещё не установлена."}
                raise
            try:
                status = win32service.QueryServiceStatus(handle)
            finally:
                win32service.CloseServiceHandle(handle)
        finally:
            win32service.CloseServiceHandle(scm)
        current = int(status[1])
        state = _status_text(current)
        return {"installed": True,
                "state": "running" if current == win32service.SERVICE_RUNNING
                else "stopped",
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


def _is_admin() -> bool:
    """Запущено ли текущее приложение с правами администратора."""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _result_from_output(returncode: int, text: str) -> dict:
    """Разбирает вывод команды службы в результат для интерфейса."""
    text = (text or "").strip()
    lowered = text.lower()
    access_denied = (
        "отказано в доступе" in lowered
        or "access is denied" in lowered
        or "(5)" in text
    )
    # pywin32 при отказе в доступе печатает «Error installing service: …» и всё
    # равно завершается с кодом 0, поэтому смотрим и текст вывода.
    failed = (
        returncode != 0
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
                    "message": "Не удалось изменить службу: Windows не дала "
                               "права администратора. Подтвердите запрос прав "
                               "и повторите."}
        return {"ok": False, "message": text or
                f"Команда завершилась с кодом {returncode}."}
    return {"ok": True, "message": text or "Готово."}


def _command_prefix() -> list[str]:
    """Как запустить служебную команду: скриптом или самим EXE."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--service-command"]
    return [sys.executable, str(Path(__file__).resolve())]


def _run_script_elevated(arguments: tuple[str, ...]) -> dict:
    """Запускает только команду службы с правами администратора.

    Приложение при этом не перезапускается: Windows показывает запрос прав
    (UAC), дочерний процесс меняет службу и возвращает результат.
    """
    class ShellExecuteInfoW(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.c_uint32),
            ("fMask", ctypes.c_uint32),
            ("hwnd", ctypes.c_void_p),
            ("lpVerb", ctypes.c_wchar_p),
            ("lpFile", ctypes.c_wchar_p),
            ("lpParameters", ctypes.c_wchar_p),
            ("lpDirectory", ctypes.c_wchar_p),
            ("nShow", ctypes.c_int),
            ("hInstApp", ctypes.c_void_p),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", ctypes.c_wchar_p),
            ("hkeyClass", ctypes.c_void_p),
            ("dwHotKey", ctypes.c_uint32),
            ("hIcon", ctypes.c_void_p),
            ("hProcess", ctypes.c_void_p),
        ]

    output_file = (Path(tempfile.gettempdir())
                   / f"cmdb_service_{os.getpid()}_{uuid.uuid4().hex}.json")
    parameters = subprocess.list2cmdline(
        [*_command_prefix(), "--elevated-run", str(output_file), *arguments]
    )
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfoW)]
    shell32.ShellExecuteExW.restype = ctypes.c_int
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    info = ShellExecuteInfoW()
    info.cbSize = ctypes.sizeof(ShellExecuteInfoW)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = sys.executable
    info.lpParameters = parameters
    info.lpDirectory = str(ROOT)
    info.nShow = 0  # SW_HIDE
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == 1223:  # пользователь отменил запрос UAC
            return {"ok": False,
                    "message": "Запуск службы отменён: нужно подтвердить "
                               "запрос прав администратора Windows."}
        return {"ok": False,
                "message": f"Не удалось запросить права администратора "
                           f"для службы (код {error})."}
    try:
        kernel32.WaitForSingleObject(info.hProcess, 60000)
    finally:
        if info.hProcess:
            kernel32.CloseHandle(info.hProcess)
    try:
        data = json.loads(output_file.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - дочерний процесс мог не создать файл
        data = {"returncode": 1,
                "output": "Команда службы не вернула результат."}
    finally:
        try:
            output_file.unlink()
        except OSError:
            pass
    return _result_from_output(int(data.get("returncode", 0)),
                               str(data.get("output") or ""))


def _run_script(*arguments: str) -> dict:
    # Без прав администратора повышаем только команду службы (UAC),
    # а не перезапускаем всё приложение.
    if os.name == "nt" and not _is_admin():
        return _run_script_elevated(arguments)
    try:
        answer = subprocess.run(
            [*_command_prefix(), *arguments],
            cwd=str(ROOT), capture_output=True, text=True, timeout=30,
        )
    except Exception as exc:  # noqa: BLE001 - показываем причину
        return {"ok": False, "message": f"Не удалось выполнить: {exc}"}
    text = ((answer.stdout or "") + (answer.stderr or "")).strip()
    return _result_from_output(answer.returncode, text)


def _native_install() -> dict:
    """Создаёт или обновляет службу напрямую через SCM (без PythonService)."""
    import pywintypes
    import win32service

    image = _service_image_path()
    scm = win32service.OpenSCManager(
        None, None, win32service.SC_MANAGER_ALL_ACCESS
    )
    try:
        handle = None
        try:
            handle = win32service.OpenService(
                scm, SERVICE_NAME, win32service.SERVICE_ALL_ACCESS
            )
        except pywintypes.error as exc:
            if getattr(exc, "winerror", None) != 1060:
                raise
        if handle is not None:
            try:
                win32service.ChangeServiceConfig(
                    handle,
                    win32service.SERVICE_WIN32_OWN_PROCESS,
                    win32service.SERVICE_AUTO_START,
                    win32service.SERVICE_ERROR_NORMAL,
                    image, None, 0, None, None, None,
                    SERVICE_DISPLAY_NAME,
                )
                try:
                    win32service.ChangeServiceConfig2(
                        handle, win32service.SERVICE_CONFIG_DESCRIPTION,
                        SERVICE_DESCRIPTION,
                    )
                except Exception:  # noqa: BLE001 - описание не обязательно
                    pass
            finally:
                win32service.CloseServiceHandle(handle)
            return {
                "ok": True,
                "message": f"Служба {SERVICE_NAME} обновлена: {image}",
            }
        handle = win32service.CreateService(
            scm,
            SERVICE_NAME,
            SERVICE_DISPLAY_NAME,
            win32service.SERVICE_ALL_ACCESS,
            win32service.SERVICE_WIN32_OWN_PROCESS,
            win32service.SERVICE_AUTO_START,
            win32service.SERVICE_ERROR_NORMAL,
            image, None, 0, None, None, None,
        )
        try:
            try:
                win32service.ChangeServiceConfig2(
                    handle, win32service.SERVICE_CONFIG_DESCRIPTION,
                    SERVICE_DESCRIPTION,
                )
            except Exception:  # noqa: BLE001 - описание не обязательно
                pass
        finally:
            win32service.CloseServiceHandle(handle)
        return {
            "ok": True,
            "message": f"Служба {SERVICE_NAME} установлена: {image}",
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False,
                "message": f"Не удалось установить службу {SERVICE_NAME}: {exc}"}
    finally:
        win32service.CloseServiceHandle(scm)


def _native_start() -> dict:
    """Запускает службу и ждёт состояние «работает»."""
    import time

    import pywintypes
    import win32service

    scm = win32service.OpenSCManager(
        None, None, win32service.SC_MANAGER_CONNECT
    )
    try:
        try:
            handle = win32service.OpenService(
                scm, SERVICE_NAME,
                win32service.SERVICE_START | win32service.SERVICE_QUERY_STATUS,
            )
        except pywintypes.error as exc:
            if getattr(exc, "winerror", None) == 1060:
                return {"ok": False,
                        "message": f"Служба {SERVICE_NAME} не установлена. "
                                   "Сначала нажмите «Установить службу»."}
            raise
        try:
            current = int(win32service.QueryServiceStatus(handle)[1])
            if current != win32service.SERVICE_RUNNING:
                try:
                    win32service.StartService(handle, None)
                except pywintypes.error as exc:
                    # 1056 — служба уже запущена.
                    if getattr(exc, "winerror", None) != 1056:
                        raise
                deadline = time.time() + 20
                while time.time() < deadline:
                    current = int(win32service.QueryServiceStatus(handle)[1])
                    if current == win32service.SERVICE_RUNNING:
                        break
                    time.sleep(0.3)
            if current != win32service.SERVICE_RUNNING:
                return {
                    "ok": False,
                    "message": f"Служба {SERVICE_NAME} не запустилась за 20 с "
                               f"({_status_text(current)}). "
                               "Проверьте logs\\web_service.log.",
                }
        finally:
            win32service.CloseServiceHandle(handle)
        return {"ok": True, "message": f"Служба {SERVICE_NAME} запущена."}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False,
                "message": f"Не удалось запустить службу {SERVICE_NAME}: {exc}"}
    finally:
        win32service.CloseServiceHandle(scm)


def _native_stop() -> dict:
    """Останавливает службу и ждёт состояние «остановлена»."""
    import time

    import pywintypes
    import win32service

    scm = win32service.OpenSCManager(
        None, None, win32service.SC_MANAGER_CONNECT
    )
    try:
        try:
            handle = win32service.OpenService(
                scm, SERVICE_NAME,
                win32service.SERVICE_STOP | win32service.SERVICE_QUERY_STATUS,
            )
        except pywintypes.error as exc:
            if getattr(exc, "winerror", None) == 1060:
                return {"ok": False,
                        "message": f"Служба {SERVICE_NAME} не установлена."}
            raise
        try:
            current = int(win32service.QueryServiceStatus(handle)[1])
            if current != win32service.SERVICE_STOPPED:
                try:
                    win32service.ControlService(
                        handle, win32service.SERVICE_CONTROL_STOP
                    )
                except pywintypes.error as exc:
                    # 1062 — служба уже остановлена.
                    if getattr(exc, "winerror", None) != 1062:
                        raise
                deadline = time.time() + 20
                while time.time() < deadline:
                    current = int(win32service.QueryServiceStatus(handle)[1])
                    if current == win32service.SERVICE_STOPPED:
                        break
                    time.sleep(0.3)
            if current != win32service.SERVICE_STOPPED:
                return {
                    "ok": False,
                    "message": f"Служба {SERVICE_NAME} не остановилась за 20 с "
                               f"({_status_text(current)}).",
                }
        finally:
            win32service.CloseServiceHandle(handle)
        return {"ok": True, "message": f"Служба {SERVICE_NAME} остановлена."}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False,
                "message": f"Не удалось остановить службу {SERVICE_NAME}: {exc}"}
    finally:
        win32service.CloseServiceHandle(scm)


def _native_remove() -> dict:
    """Останавливает и удаляет службу из SCM."""
    import time

    import pywintypes
    import win32service

    stop_result = _native_stop()
    if not stop_result.get("ok") and "не установлена" not in str(
        stop_result.get("message") or ""
    ):
        return stop_result
    scm = win32service.OpenSCManager(
        None, None, win32service.SC_MANAGER_CONNECT
    )
    try:
        try:
            handle = win32service.OpenService(
                scm, SERVICE_NAME, win32service.SERVICE_ALL_ACCESS
            )
        except pywintypes.error as exc:
            if getattr(exc, "winerror", None) == 1060:
                return {"ok": True,
                        "message": f"Служба {SERVICE_NAME} уже удалена."}
            raise
        try:
            win32service.DeleteService(handle)
        except pywintypes.error as exc:
            if getattr(exc, "winerror", None) != 1072:
                raise
        finally:
            win32service.CloseServiceHandle(handle)
        # Ждём, пока служба исчезнет из SCM.
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                test = win32service.OpenService(
                    scm, SERVICE_NAME, win32service.SERVICE_QUERY_STATUS
                )
            except pywintypes.error as exc:
                if getattr(exc, "winerror", None) == 1060:
                    break
                raise
            win32service.CloseServiceHandle(test)
            time.sleep(0.3)
        return {"ok": True, "message": f"Служба {SERVICE_NAME} удалена."}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False,
                "message": f"Не удалось удалить службу {SERVICE_NAME}: {exc}"}
    finally:
        win32service.CloseServiceHandle(scm)


def _run_elevated_action(arguments: list[str]) -> tuple[int, str]:
    """Выполняет команду службы в процессе с правами администратора."""
    actions = [str(item).lower() for item in arguments]
    if "install" in actions:
        result = _native_install()
    elif "start" in actions:
        result = _native_start()
    elif "stop" in actions:
        result = _native_stop()
    elif "remove" in actions:
        result = _native_remove()
    else:
        result = {"ok": False,
                  "message": "Неизвестная команда службы: " + " ".join(arguments)}
    return (0 if result.get("ok") else 1), str(result.get("message") or "")


def install_service(host: str, port: int, cert: str = "",
                    key: str = "") -> dict:
    """Устанавливает службу с автозапуском при старте Windows."""
    check = component_status()
    if not check.get("ok"):
        return {"ok": False,
                "message": check["message"] + "\n" + check.get("hint", "")}
    save_service_settings(host, port, cert, key)
    result = _run_script("install")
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
    return _run_script("start")


def stop_service() -> dict:
    check = component_status()
    if not check.get("ok"):
        return {"ok": False,
                "message": check["message"] + "\n" + check.get("hint", "")}
    return _run_script("stop")


def remove_service() -> dict:
    check = component_status()
    if not check.get("ok"):
        return {"ok": False,
                "message": check["message"] + "\n" + check.get("hint", "")}
    return _run_script("remove")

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

        @staticmethod
        def _write_log(message: str) -> None:
            """Служебный журнал самой службы: помогает найти причину отказа."""
            try:
                LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
                with LOG_FILE.open("a", encoding="utf-8") as log:
                    from datetime import datetime

                    log.write(f"{datetime.now().isoformat(timespec='seconds')} "
                              f"{message}\n")
            except OSError:
                pass

        @staticmethod
        def _child_environment() -> dict:
            """Окружение веб-сервера: журнал всегда в UTF-8."""
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            return env

        def SvcDoRun(self):
            servicemanager.LogMsg(
                servicemanager.EVENTLOG_INFORMATION_TYPE,
                servicemanager.PYS_SERVICE_STARTED,
                (self._svc_name_, ""),
            )
            # Сначала сообщаем диспетчеру служб, что служба работает.
            # Без этого StartService ждёт 30 секунд и возвращает ошибку 1053
            # «Служба не ответила на запрос своевременно».
            self.ReportServiceStatus(win32service.SERVICE_RUNNING)
            self._write_log("Служба запущена")
            try:
                if not STATE_FILE.exists():
                    raise FileNotFoundError(
                        f"Нет файла настроек службы: {STATE_FILE}"
                    )
                data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                command = list(data["command"])
                cwd = str(data.get("cwd") or ROOT)
                log_path = Path(data.get("log") or LOG_FILE)
                log_path.parent.mkdir(parents=True, exist_ok=True)
                self._write_log(f"Запуск веб-сервера: {command} (cwd={cwd})")
                with log_path.open("a", encoding="utf-8") as log:
                    self.process = subprocess.Popen(
                        command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                        env=self._child_environment(),
                    )
                    self._write_log(
                        f"Процесс веб-сервера запущен, PID {self.process.pid}"
                    )
                    while win32event.WaitForSingleObject(
                        self.stop_event, 1000
                    ) != win32event.WAIT_OBJECT_0:
                        if self.process.poll() is not None:
                            self._write_log(
                                "Процесс веб-сервера завершился с кодом "
                                f"{self.process.returncode}"
                            )
                            break
            except Exception as exc:
                self._write_log(f"Ошибка запуска службы: {exc}")
                servicemanager.LogErrorMsg(f"CMDB web service: {exc}")
            finally:
                self._stop_child()
                self._write_log("Служба остановлена")
                servicemanager.LogMsg(
                    servicemanager.EVENTLOG_INFORMATION_TYPE,
                    servicemanager.PYS_SERVICE_STOPPED,
                    (self._svc_name_, ""),
                )
except ImportError:  # pragma: no cover - без pywin32 служба не создаётся
    CmdbWebService = None  # type: ignore[assignment]


def cli(argv: list[str] | None = None) -> int:
    """Команды службы из командной строки (в том числе из EXE)."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) > 1 and arguments[0] == "--elevated-run":
        output_path = Path(arguments[1])
        elevated_args = arguments[2:]
        if CmdbWebService is None:
            code, text = 2, "Не установлен pywin32: python -m pip install pywin32"
        else:
            code, text = _run_elevated_action(elevated_args)
        try:
            output_path.write_text(
                json.dumps({"returncode": code, "output": text},
                           ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
        return code
    if CmdbWebService is None:
        print("Не установлен pywin32: python -m pip install pywin32",
              file=sys.stderr)
        return 2
    code, text = _run_elevated_action(arguments)
    if text:
        print(text)
    return code


def run_service_host() -> int:
    """Запускает службу в этом процессе: вызывается SCM для `--service-run`.

    CMDB.exe сам сообщает диспетчеру служб о запуске и остановке. Рабочий
    Python и установленный pywin32 на компьютере не нужны: всё внутри EXE.
    """
    if CmdbWebService is None:
        return 2
    try:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(CmdbWebService)
        servicemanager.StartServiceCtrlDispatcher()
    except Exception as exc:  # noqa: BLE001 - причина важна в журнале
        try:
            CmdbWebService._write_log(f"Ошибка запуска службы: {exc}")
        except Exception:  # noqa: BLE001
            pass
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())


__all__ = [
    "SERVICE_NAME", "SERVICE_DISPLAY_NAME", "component_status",
    "service_status", "install_service", "start_service", "stop_service",
    "remove_service", "save_service_settings", "CmdbWebService", "cli",
    "run_service_host",
]
