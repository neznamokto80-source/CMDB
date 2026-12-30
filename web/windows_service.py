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
from datetime import datetime
from pathlib import Path

# Скрипт запускается и как отдельный файл (python web/windows_service.py):
# добавляем корень проекта, чтобы импортировать utils.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from utils.paths import app_dir, data_dir  # noqa: E402 - нужен путь после правки sys.path

SERVICE_NAME = "CMDBWeb"
SERVICE_DISPLAY_NAME = "CMDB Web Server"
SERVICE_DESCRIPTION = (
    "Веб-версия CMDB: запускает uvicorn с настройками config.json"
)
# Каталог рядом с EXE (или корень проекта): один и тот же для GUI и службы,
# даже если GUI запущен из собранного EXE.
ROOT = app_dir()
# Настройки службы программа пишет в профиль пользователя: туда можно писать
# всегда, даже если EXE лежит в Program Files. Перед установкой и запуском
# копия кладётся рядом с EXE — её читает служба под учётной записью LocalSystem.
STATE_FILE = data_dir() / "data" / "web_service.json"
HOST_STATE_FILE = ROOT / "data" / "web_service.json"
LOG_FILE = ROOT / "logs" / "web_service.log"


def _log_targets() -> list[Path]:
    """Куда писать журнал службы: рядом с EXE, затем в ProgramData."""
    targets = [Path(LOG_FILE)]
    program_data = os.environ.get("ProgramData") or tempfile.gettempdir()
    fallback = Path(program_data) / "CMDB" / "logs" / "web_service.log"
    if fallback not in targets:
        targets.append(fallback)
    return targets


def write_service_log(message: str) -> None:
    """Пишет строку в журнал службы (logs/web_service.log).

    Если рядом с EXE писать нельзя (например, Program Files), журнал уходит
    в %ProgramData%\\CMDB\\logs\\web_service.log. Причина ошибки запуска
    службы всегда остаётся в журнале.
    """
    line = f"{datetime.now().isoformat(timespec='seconds')} {message}\n"
    for target in _log_targets():
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as log:
                log.write(line)
            return
        except OSError:
            continue


def _service_log_tail(limit: int = 8) -> str:
    """Последние строки журнала службы для сообщения об ошибке."""
    for target in _log_targets():
        try:
            lines = Path(target).read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
        except OSError:
            continue
        if lines:
            return "\n".join(lines[-limit:])
    return ""


def service_child_environment(state: dict | None = None) -> dict[str, str]:
    """Окружение веб-сервера, запущенного службой.

    Служба работает под LocalSystem, поэтому профиль пользователя передаётся
    явно переменной CMDB_DATA_DIR: веб-сервер читает тот же config.json и ту
    же базу, что и программа.
    """
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    data_root = str((state or {}).get("data_dir") or "").strip()
    if data_root:
        env["CMDB_DATA_DIR"] = data_root
    return env


def _sync_host_state(source: Path | None = None) -> None:
    """Копирует настройки службы рядом с EXE (их читает LocalSystem)."""
    origin = Path(source) if source is not None else STATE_FILE
    try:
        payload = origin.read_text(encoding="utf-8")
    except OSError:
        return
    try:
        HOST_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        if (not HOST_STATE_FILE.exists()
                or HOST_STATE_FILE.read_text(encoding="utf-8") != payload):
            HOST_STATE_FILE.write_text(payload, encoding="utf-8")
    except OSError as exc:
        write_service_log(
            f"Не удалось сохранить настройки службы {HOST_STATE_FILE}: {exc}"
        )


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


class ServiceSettingsError(RuntimeError):
    """Настройки службы нельзя прочитать или использовать."""


def _state_candidates() -> list[Path]:
    candidates = [Path(STATE_FILE), Path(HOST_STATE_FILE)]
    # Установленная служба запускает EXE из dist, а старые настройки могут
    # лежать в CMDB/data/web_service.json (рядом с папкой dist).
    root = Path(ROOT)
    if root.name.lower() == "dist":
        legacy = root.parent / "data" / "web_service.json"
        if legacy not in candidates:
            candidates.append(legacy)
    return candidates


def read_service_settings() -> tuple[Path, dict]:
    """Читает настройки службы и возвращает (путь, данные)."""
    state_path = next((path for path in _state_candidates() if path.exists()), None)
    if state_path is None:
        raise ServiceSettingsError(
            f"Нет файла настроек службы: {HOST_STATE_FILE}. "
            "Откройте программу, окно «Веб-сервер» и нажмите "
            "«Установить службу» или «Запустить службу»."
        )
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ServiceSettingsError(
            f"Файл настроек службы {state_path} не читается: {exc}. "
            "Откройте программу, окно «Веб-сервер» и нажмите "
            "«Установить службу»."
        ) from exc
    if not isinstance(data, dict):
        raise ServiceSettingsError(
            f"Файл настроек службы {state_path} повреждён: нужен объект JSON. "
            "Откройте программу, окно «Веб-сервер» и нажмите «Установить службу»."
        )
    command = data.get("command")
    if not isinstance(command, list) or not command:
        raise ServiceSettingsError(
            f"В файле настроек службы {state_path} нет команды запуска. "
            "Откройте программу, окно «Веб-сервер» и нажмите «Установить службу»."
        )
    data["command"] = [str(part) for part in command]
    return state_path, data


def _arg_value(command: list[str], flag: str) -> str:
    if flag in command:
        index = command.index(flag)
        if index + 1 < len(command):
            return str(command[index + 1])
    return ""


def _set_arg(command: list[str], flag: str, value: str) -> list[str]:
    result = list(command)
    if flag in result:
        index = result.index(flag)
        if index + 1 < len(result):
            result[index + 1] = value
        else:
            result.append(value)
    else:
        result.extend([flag, value])
    return result


def _remove_arg(command: list[str], flag: str) -> list[str]:
    result = list(command)
    if flag in result:
        index = result.index(flag)
        del result[index:index + 2]
    return result


def _serve_tail(command: list[str]) -> list[str]:
    if "--serve-web" in command:
        return list(command[command.index("--serve-web"):])
    tail = [part for part in command[1:]
            if not str(part).lower().endswith("main.py")]
    if "--serve-web" not in tail:
        tail = ["--serve-web", *tail]
    return tail


def _self_signed_cert_dir(data: dict, profile_dir: Path | None) -> Path:
    if profile_dir is not None:
        return Path(profile_dir) / "data" / "certs"
    saved = str(data.get("data_dir") or "").strip()
    base = Path(saved) if saved else Path(data_dir())
    return base / "data" / "certs"


def prepare_service_command(
    data: dict,
    *,
    root: Path | None = None,
    profile_dir: Path | None = None,
    executable: str | None = None,
    frozen: bool | None = None,
) -> tuple[list[str], list[str]]:
    """Проверяет и при необходимости чинит команду запуска службы.

    Возвращает (команда, сообщения для logs\\web_service.log). Если нет
    интерпретатора, берётся текущий; если нет файлов сертификата, создаётся
    самоподписанный сертификат в профильной папке data\\certs. Если
    сертификат создать не удалось, служба запускает веб-сервер по HTTP.
    """
    root = Path(root) if root is not None else Path(ROOT)
    executable = str(executable or sys.executable)
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    command = [str(part) for part in (data.get("command") or [])]
    notes: list[str] = []
    if not command:
        raise ServiceSettingsError("В настройках службы нет команды запуска.")

    interpreter = command[0]
    script = (command[1]
              if len(command) > 1 and command[1].lower().endswith(".py")
              else "")
    interpreter_missing = not Path(interpreter).is_file()
    script_missing = bool(script) and not Path(script).is_file()
    if interpreter_missing or script_missing:
        tail = _serve_tail(command)
        if frozen:
            command = [executable, *tail]
        else:
            command = [executable, str(root / "main.py"), *tail]
        reason = "интерпретатор" if interpreter_missing else "скрипт запуска"
        bad = interpreter if interpreter_missing else script
        notes.append(
            f"Ошибка настроек службы: {reason} {bad} не найден; "
            "служба запускает веб-сервер через " + " ".join(command[:2]) + "."
        )

    cwd_text = str(data.get("cwd") or root)
    cwd = Path(cwd_text)
    if not cwd.is_dir():
        notes.append(
            f"Настройки службы: папка запуска {cwd_text} не найдена; "
            f"используется {root}."
        )
        cwd = root
        data["cwd"] = str(root)

    cert_flag = "--ssl-certfile"
    key_flag = "--ssl-keyfile"
    cert_value = _arg_value(command, cert_flag)
    key_value = _arg_value(command, key_flag)
    if cert_value or key_value:
        def _exists(value: str) -> bool:
            if not value:
                return False
            path = Path(value)
            if not path.is_absolute():
                path = cwd / path
            return path.is_file()

        cert_bad = not _exists(cert_value)
        key_bad = not _exists(key_value)
        if cert_bad or key_bad:
            bad_paths = [
                value
                for value, bad in (
                    (cert_value, cert_bad), (key_value, key_bad)
                )
                if bad
            ]
            folder = _self_signed_cert_dir(data, profile_dir)
            cert_path = folder / "cert.pem"
            key_path = folder / "key.pem"
            try:
                if not (cert_path.is_file() and key_path.is_file()):
                    from web.server import create_self_signed_cert

                    host = _arg_value(command, "--host")
                    cert_path, key_path = create_self_signed_cert(
                        folder, host
                    )
                command = _set_arg(command, cert_flag, str(cert_path))
                command = _set_arg(command, key_flag, str(key_path))
                notes.append(
                    "Ошибка настроек службы: файлы сертификата не найдены ("
                    + ", ".join(bad_paths)
                    + f"); используется самоподписанный сертификат {cert_path}."
                )
            except Exception as exc:  # noqa: BLE001 - запускаем HTTP вместо отказа
                command = _remove_arg(_remove_arg(command, cert_flag), key_flag)
                notes.append(
                    "Ошибка настроек службы: файлы сертификата не найдены ("
                    + ", ".join(bad_paths)
                    + f"), создать сертификат не удалось: {exc}; "
                    "служба запускает веб-сервер по HTTP без SSL."
                )
    data["command"] = command
    return command, notes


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
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    STATE_FILE.write_text(
        json.dumps({
            "command": _service_command(host, port, cert, key),
            "cwd": str(ROOT),
            "log": str(LOG_FILE),
            "data_dir": str(data_dir()),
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
        if getattr(sys, "frozen", False):
            return {
                "ok": False,
                "message": "В сборке нет компонента службы Windows (pywin32).",
                "hint": "Соберите CMDB.exe заново через build_exe.py.",
            }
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


def _command_parts() -> tuple[str, list[str]]:
    """Программа и начальные аргументы служебной команды.

    Из EXE это сам CMDB.exe с ключом --service-command, из исходников —
    python и путь к windows_service.py. Программа не дублируется в
    аргументах: ShellExecuteExW получает её через lpFile.
    """
    if getattr(sys, "frozen", False):
        return sys.executable, ["--service-command"]
    return sys.executable, [str(Path(__file__).resolve())]


def _command_prefix() -> list[str]:
    """Как запустить служебную команду: скриптом или самим EXE."""
    program, prefix = _command_parts()
    return [program, *prefix]


def _elevated_command(arguments: tuple[str, ...],
                      output_file: Path) -> tuple[str, str]:
    """Программа и параметры для запуска команды службы с правами админа.

    lpFile и lpParameters в ShellExecuteExW не должны повторять программу:
    иначе EXE получает свой путь как первый аргумент и завершается без
    результата (окно «Команда службы не вернула результат»).
    """
    program, prefix = _command_parts()
    parameter_list = [
        *prefix, "--elevated-run", str(output_file),
        f"--state={STATE_FILE}", *arguments,
    ]
    return program, subprocess.list2cmdline(parameter_list)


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
    program, parameters = _elevated_command(arguments, output_file)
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
    info.lpFile = program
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
    wait_result = 0
    try:
        wait_result = kernel32.WaitForSingleObject(info.hProcess, 120000)
    finally:
        if info.hProcess:
            kernel32.CloseHandle(info.hProcess)
    try:
        data = json.loads(output_file.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - дочерний процесс мог не создать файл
        if wait_result == 0x102:  # WAIT_TIMEOUT
            reason = ("Команда службы не завершилась за 120 секунд. "
                      "Подтвердите запрос прав администратора и повторите.")
        else:
            reason = ("Команда службы не вернула результат. "
                      "Причина — в logs\\web_service.log.")
        write_service_log("Ошибка служебной команды "
                          + " ".join(arguments) + ": " + reason)
        data = {"returncode": 1, "output": reason}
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
            [*_command_prefix(), *arguments, f"--state={STATE_FILE}"],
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
                        tail = _service_log_tail()
                        detail = f"\nЖурнал службы:\n{tail}" if tail else ""
                        return {
                            "ok": False,
                            "message": f"Не удалось запустить службу "
                                       f"{SERVICE_NAME}: {exc}.{detail}",
                        }
                deadline = time.time() + 20
                while time.time() < deadline:
                    current = int(win32service.QueryServiceStatus(handle)[1])
                    if current == win32service.SERVICE_RUNNING:
                        break
                    time.sleep(0.3)
            if current == win32service.SERVICE_RUNNING:
                # Служба могла сообщить о работе и сразу остановиться из-за
                # ошибки запуска — проверяем, что она действительно работает.
                time.sleep(1.0)
                current = int(win32service.QueryServiceStatus(handle)[1])
            if current != win32service.SERVICE_RUNNING:
                tail = _service_log_tail()
                detail = f"\nЖурнал службы:\n{tail}" if tail else ""
                return {
                    "ok": False,
                    "message": f"Служба {SERVICE_NAME} не запустилась за 20 с "
                               f"({_status_text(current)}). "
                               f"Причина — в logs\\web_service.log.{detail}",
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
    state_path: Path | None = None
    actions: list[str] = []
    for item in arguments:
        text = str(item)
        if text.startswith("--state="):
            state_path = Path(text[len("--state="):])
        else:
            actions.append(text.lower())
    # Настройки из профиля пользователя кладём рядом с EXE: служба
    # работает под LocalSystem и прочитает их оттуда.
    _sync_host_state(state_path)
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
                  "message": "Неизвестная команда службы: " + " ".join(actions)}
    if not result.get("ok"):
        write_service_log(
            "Ошибка служебной команды " + (" ".join(actions) or "?")
            + ": " + str(result.get("message") or "")
        )
    return (0 if result.get("ok") else 1), str(result.get("message") or "")


def install_service(host: str, port: int, cert: str = "",
                    key: str = "") -> dict:
    """Устанавливает службу с автозапуском при старте Windows."""
    check = component_status()
    if not check.get("ok"):
        return {"ok": False,
                "message": check["message"] + "\n" + check.get("hint", "")}
    try:
        save_service_settings(host, port, cert, key)
    except OSError as exc:
        return {"ok": False,
                "message": f"Не удалось сохранить настройки службы: {exc}"}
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
            write_service_log(message)

        @staticmethod
        def _child_environment(state: dict | None = None) -> dict:
            """Окружение веб-сервера: UTF-8 и профиль пользователя."""
            return service_child_environment(state)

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
                state_path, data = read_service_settings()
                command, notes = prepare_service_command(data)
                for note in notes:
                    self._write_log(note)
                cwd = str(data.get("cwd") or ROOT)
                log_path = Path(data.get("log") or LOG_FILE)
                log_path.parent.mkdir(parents=True, exist_ok=True)
                self._write_log(f"Файл настроек службы: {state_path}")
                self._write_log(f"Запуск веб-сервера: {command} (cwd={cwd})")
                with log_path.open("a", encoding="utf-8") as log:
                    self.process = subprocess.Popen(
                        command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                        env=self._child_environment(data),
                    )
                    self._write_log(
                        f"Процесс веб-сервера запущен, PID {self.process.pid}"
                    )
                    while win32event.WaitForSingleObject(
                        self.stop_event, 1000
                    ) != win32event.WAIT_OBJECT_0:
                        if self.process.poll() is not None:
                            self._write_log(
                                "Ошибка запуска службы: веб-сервер завершился "
                                f"с кодом {self.process.returncode}. "
                                f"Причина — в {log_path}."
                            )
                            break
            except Exception as exc:
                self._write_log(f"Ошибка запуска службы: {exc!r}")
                self._write_log(traceback.format_exc())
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
            write_service_log("Ошибка служебной команды: " + text)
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
        text = "Не установлен pywin32: python -m pip install pywin32"
        write_service_log("Ошибка служебной команды: " + text)
        try:
            print(text, file=sys.stderr)
        except Exception:  # noqa: BLE001 - в окне без консоли stderr нет
            pass
        return 2
    code, text = _run_elevated_action(arguments)
    if text:
        try:
            print(text)
        except Exception:  # noqa: BLE001 - в окне без консоли stdout нет
            pass
    return code


def run_service_host() -> int:
    """Запускает службу в этом процессе: вызывается SCM для `--service-run`.

    CMDB.exe сам сообщает диспетчеру служб о запуске и остановке. Рабочий
    Python и установленный pywin32 на компьютере не нужны: всё внутри EXE.
    """
    write_service_log("Запуск службы: режим --service-run")
    if CmdbWebService is None:
        write_service_log(
            "Ошибка запуска службы: не удалось загрузить pywin32 "
            "(win32service). Установите pywin32 или переустановите CMDB.exe."
        )
        return 2
    try:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(CmdbWebService)
        servicemanager.StartServiceCtrlDispatcher()
    except Exception as exc:  # noqa: BLE001 - причина важна в журнале
        write_service_log(f"Ошибка запуска службы: {exc!r}")
        write_service_log(traceback.format_exc())
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())


__all__ = [
    "SERVICE_NAME", "SERVICE_DISPLAY_NAME", "component_status",
    "service_status", "install_service", "start_service", "stop_service",
    "remove_service", "save_service_settings", "CmdbWebService", "cli",
    "run_service_host", "write_service_log", "service_child_environment",
    "ServiceSettingsError", "read_service_settings", "prepare_service_command",
]
