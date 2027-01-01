"""
Сборка EXE через PyInstaller (по образцу BO_API/build_exe.py).

Использование:
    python build_exe.py              # GUI + CLI, один файл
    python build_exe.py --gui        # только GUI
    python build_exe.py --cli        # только CLI
    python build_exe.py --dir        # папка с файлами (быстрый запуск)
    python build_exe.py --clean      # только очистка dist/ и build/

Ключевые моменты:
  * ezPyQt5 собирается с --collect-binaries и --collect-data, иначе
    --onefile падает с «DLL load failed»;
  * hidden-import'ы фильтруются по фактической импортируемости, поэтому
    отсутствие openpyxl или pytest не ломает сборку;
  * сборка идёт только на проверенном Python 3.11, 3.12 и 3.14: на 3.14
    PyQt5 5.15 проверена (запуск, Qt-плагин и --version работают);
  * в готовом EXE проверяется наличие плагина Qt platforms/qwindows.dll;
  * собранный CMDB.exe запускается с --version, вывод сверяется с APP_VERSION;
  * версия приложения в имя EXE не попадает: она видна только в справке
    приложения, поэтому обновление версии не меняет путь к файлу на сетевом
    диске и ярлыки пользователей продолжают работать;
  * если путь проекта или .venv содержит кириллицу (например, папка
    облачного хранилища), Qt возвращает путь к плагинам с «???» и хук PyInstaller
    не находит platforms/qwindows.dll. Тогда скрипт сам копирует проект и
    .venv во временную папку на ASCII-пути, собирает EXE там, переносит
    результат в dist проекта и удаляет временную папку. При ASCII-пути
    копирования нет.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

# На Windows консоль GitHub Actions в cp1252: русские строки без этого
# падают с UnicodeEncodeError и сборка останавливается.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent
DIST_DIR = PROJECT_ROOT / "dist"
BUILD_DIR = PROJECT_ROOT / "build"

# Версия приложения — только для отчёта о сборке, не для имени файла.
sys.path.insert(0, str(PROJECT_ROOT))
try:
    from gui.version import APP_NAME, APP_VERSION
except Exception:  # pragma: no cover - сборка не должна падать из-за версии
    APP_NAME = "CMDB"
    APP_VERSION = "0"

# Проверенные версии Python для PyQt5 5.15 (CI собирает на 3.12).
SUPPORTED_PYTHON = ((3, 11), (3, 12), (3, 14))

# Обязательные для PyQt5 модули: без них EXE не запускается.
HIDDEN_IMPORTS = [
    "PyQt5",
    "PyQt5.QtWidgets",
    "PyQt5.QtCore",
    "PyQt5.QtGui",
    "PyQt5.QtSql",
    "PyQt5.sip",
    "sqlite3",
    "sqlite3.dbapi2",
    "openpyxl",
    "openpyxl.styles",
    "openpyxl.utils",
    "logging.handlers",
    "ipaddress",
    "getpass",
    # QR-код ссылки на веб-версию: segno импортируется внутри функций utils.qr.
    "segno",
    # Веб-версия: внутренний режим --serve-web запускает uvicorn и FastAPI.
    "uvicorn",
    "fastapi",
    "starlette",
    "multipart",
    "python_multipart",
    # Служба Windows: pywin32 внутри EXE, без установленного Python на ПК.
    "web.windows_service",
    "win32service",
    "win32serviceutil",
    "servicemanager",
    "win32event",
    "win32api",
    "win32con",
    "win32timezone",
    "pywintypes",
    "pythoncom",
    "web",
    "web.main",
    "web.server",
    "web.security",
    "web.ui",
    "web.forms",
    "web.access",
    "web.db",
    # Внешние СУБД: драйверы подключаются по имени движка.
    "psycopg2",
    "psycopg",
    "pyodbc",
    "oracledb",
]

# Пакеты, у которых модули подключаются по строковым именам (uvicorn:
# циклы событий, протоколы, middleware). Собираем все их подмодули.
COLLECT_SUBMODULES = ["uvicorn", "fastapi", "starlette", "web", "segno"]

# Данные, которые нужны приложению в рантайме (схема, шаблон конфига, иконка).
DATAS = [
    (PROJECT_ROOT / "config.example.json", "."),
    (PROJECT_ROOT / "db" / "schema.sql", "db"),
    (PROJECT_ROOT / "db" / "schema_views.sql", "db"),
    (PROJECT_ROOT / "db" / "schema_full.sql", "db"),
    (PROJECT_ROOT / "assets", "assets"),
    (PROJECT_ROOT / "docs", "docs"),
    (PROJECT_ROOT / "README.md", "."),
    (PROJECT_ROOT / "ChangeLog.md", "."),
]

ICON_PATH = PROJECT_ROOT / "assets" / "cmdb.ico"

#: Параметры сборки продукта на этом ядре (меняются через configure() или
#: ключи командной строки --name, --entry, --icon, --hidden-import, --data).
GUI_NAME = "CMDB"
CLI_NAME = "CMDB_CLI"
GUI_ENTRY = "run_gui.py"
CLI_ENTRY = "main_cli.py"


def configure(name: str | None = None, entry: str | None = None,
              icon: str | Path | None = None, hidden_imports=(),
              datas=(), project_modules=(), cli_name: str | None = None,
              cli_entry: str | None = None,
              dist_dir: str | Path | None = None) -> None:
    """Задаёт параметры сборки для продукта на этом ядре.

    CMDB без вызова сохраняет прежние значения: CMDB/CMDB_CLI,
    run_gui.py/main_cli.py, assets/cmdb.ico.
    """
    global GUI_NAME, CLI_NAME, GUI_ENTRY, CLI_ENTRY, ICON_PATH, DIST_DIR
    root = Path(PROJECT_ROOT)
    if name:
        GUI_NAME = str(name)
        CLI_NAME = str(cli_name or f"{name}_CLI")
    elif cli_name:
        CLI_NAME = str(cli_name)
    if entry:
        GUI_ENTRY = str(entry)
    if cli_entry:
        CLI_ENTRY = str(cli_entry)
    if icon:
        icon_path = Path(icon)
        ICON_PATH = icon_path if icon_path.is_absolute() else root / icon_path
    if dist_dir:
        dist_path = Path(dist_dir)
        DIST_DIR = dist_path if dist_path.is_absolute() else root / dist_path
    for item in hidden_imports or ():
        text = str(item).strip()
        if text and text not in HIDDEN_IMPORTS:
            HIDDEN_IMPORTS.append(text)
    for item in datas or ():
        if isinstance(item, (tuple, list)) and len(item) == 2:
            source, destination = item
        else:
            text = str(item)
            source, _, destination = text.partition("=")
            destination = destination or "."
        source_path = Path(source)
        if not source_path.is_absolute():
            source_path = root / source_path
        DATAS.append((source_path, str(destination)))
    for item in project_modules or ():
        text = str(item).strip()
        if text and text not in PROJECT_MODULES:
            PROJECT_MODULES.append(text)

# Другие Qt-биндинги и тяжёлые библиотеки в сборку не попадают.
EXCLUDED_MODULES = [
    "PyQt6",
    "PySide2",
    "PySide6",
    "pandas",
    "numpy",
    "matplotlib",
    "tkinter",
]

# Модули проекта для проверки импортируемости перед сборкой.
PROJECT_MODULES = [
    "db.connection",
    "repositories.base",
    "repositories.workplaces",
    "repositories.users",
    "repositories.laptops",
    "repositories.phones",
    "repositories.links",
    "repositories.user_equipment",
    "repositories.statuses",
    "repositories.attributes",
    "services",
    "services.status_service",
    "ui.main_window",
    "ui.tabs.workplaces_tab",
    "ui.tabs.users_tab",
    "ui.tabs.assignments_tab",
    "ui.tabs.search_tab",
    "ui.tabs.overview_tab",
    "ui.widgets.sidebar",
    "ui.widgets.topbar",
    "ui.dialogs.card_dialog",
    "ui.dialogs.help_dialog",
    "ui.tabs.statuses_tab",
    "ui.dialogs.values_dialog",
    "ui.widgets.filter_panel",
    "ui.design",
    "ui.design.tokens",
    "ui.design.theme",
    "ui.design.qss",
    "ui.design.widgets",
    "ui.design.icons",
    "utils.validators",
    "utils.export",
    "utils.startup",
    "main",
    "main_cli",
    "web.main",
    "web.server",
    "web.windows_service",
]


# --------------------------------------------------------------------------- #
#  Путь с кириллицей: временная сборка на ASCII-пути
# --------------------------------------------------------------------------- #
STAGING_PREFIX = "cmdb_build_ascii_"
STAGING_ENV = "CMDB_BUILD_STAGED"
#: Что не копируем во временную папку: служебные и рабочие каталоги.
STAGING_SKIP = {
    ".git", ".venv", "dist", "build", "__pycache__", ".pytest_cache",
    "logs", "data", "exports", "attachments",
    "рабочий стол",
}


def is_ascii_path(path: Path | str) -> bool:
    """Путь состоит только из ASCII-символов."""
    return str(path).isascii()


def needs_ascii_staging(project_root: Path | str | None = None,
                        python_executable: Path | str | None = None,
                        prefix: Path | str | None = None) -> bool:
    """Нужна ли сборка из временной папки на ASCII-пути.

    Проверяются путь проекта и путь окружения Python (обычно .venv):
    Qt и PyInstaller не находят плагины, если в пути есть кириллица.
    """
    root = Path(project_root if project_root is not None else PROJECT_ROOT)
    exe = Path(python_executable if python_executable is not None
               else sys.executable)
    env_prefix = Path(prefix) if prefix is not None else Path(sys.prefix)
    return not (
        is_ascii_path(root)
        and is_ascii_path(exe)
        and is_ascii_path(env_prefix)
    )


def _ascii_temp_base() -> Path:
    """Папка для временной сборки, путь к которой только ASCII."""
    temp = Path(tempfile.gettempdir())
    if is_ascii_path(temp):
        return temp
    drive = Path(os.environ.get("SystemDrive", "C:") + os.sep)
    if is_ascii_path(drive) and drive.exists():
        return drive
    return temp


def _staging_ignore(directory: str, names: list[str]) -> set[str]:
    """Что не копировать из проекта во временную папку."""
    ignored = set()
    is_docs = Path(directory).name == "docs"
    for name in names:
        lower = name.lower()
        if (lower in STAGING_SKIP or lower.startswith("dist_backup")
                or lower.endswith(".spec")):
            ignored.add(name)
        elif is_docs and name == "design":
            # Незакоммиченный каталог дизайна сборке не нужен.
            ignored.add(name)
    return ignored


def prepare_ascii_build(project_root: Path | str,
                        venv_path: Path | str | None = None
                        ) -> tuple[Path, Path]:
    """Готовит временную папку на ASCII-пути.

    Копирует исходники проекта и окружение .venv. Возвращает корень
    временной папки и путь к Python из скопированного .venv.
    """
    source = Path(project_root).resolve()
    base = _ascii_temp_base()
    root = Path(tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=str(base)))
    staged_project = root / "project"
    shutil.copytree(source, staged_project, ignore=_staging_ignore)

    source_venv = Path(venv_path) if venv_path is not None else Path(sys.prefix)
    staged_venv = staged_project / ".venv"
    if source_venv.is_dir():
        shutil.copytree(
            source_venv, staged_venv,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    python_exe = staged_venv / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = staged_venv / "bin" / "python"
    if not python_exe.exists():
        python_exe = Path(sys.executable)
    return root, python_exe


def staging_env(staged_project: Path) -> dict[str, str]:
    """Окружение сборки: пути к плагинам Qt из ASCII-папки."""
    env = os.environ.copy()
    env[STAGING_ENV] = "1"
    plugins = (staged_project / ".venv" / "Lib" / "site-packages"
               / "PyQt5" / "Qt5" / "plugins")
    if plugins.is_dir():
        env["QT_PLUGIN_PATH"] = str(plugins)
        platforms = plugins / "platforms"
        if platforms.is_dir():
            env["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(platforms)
    return env


def cleanup_staging(root: Path) -> None:
    """Удаляет временную папку сборки."""
    try:
        shutil.rmtree(root, ignore_errors=True)
    except OSError:
        pass


def run_staged_build(args: list[str], project_root: Path | str = PROJECT_ROOT
                     ) -> int:
    """Собирает во временной ASCII-папке и переносит результат в dist."""
    root, python_exe = prepare_ascii_build(project_root)
    staged_project = root / "project"
    print("\n=== Путь с кириллицей: временная сборка ===")
    print(f"  Временная папка: {root}")
    print("  Скопированы: исходники проекта и .venv")
    print(f"  Python: {python_exe}")
    command = [str(python_exe), str(staged_project / "build_exe.py"), *args]
    try:
        result = subprocess.run(
            command, cwd=str(staged_project),
            env=staging_env(staged_project),
        )
        staged_dist = staged_project / "dist"
        if result.returncode == 0 and staged_dist.is_dir():
            if DIST_DIR.exists():
                shutil.rmtree(DIST_DIR)
            DIST_DIR.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(staged_dist, DIST_DIR)
            print(f"  Готовый EXE перенесён в: {DIST_DIR}")
        return result.returncode
    finally:
        cleanup_staging(root)
        print(f"  Временная папка удалена: {root}")


# --------------------------------------------------------------------------- #
#  Служебные функции
# --------------------------------------------------------------------------- #
def clean() -> None:
    """Удаляет каталоги dist/ и build/."""
    for folder in (DIST_DIR, BUILD_DIR):
        if folder.exists():
            shutil.rmtree(folder)
    for spec in PROJECT_ROOT.glob("*.spec"):
        spec.unlink()
    print("Очистка завершена: удалены dist/, build/ и *.spec")


def ensure_pyinstaller() -> None:
    """Проверяет PyInstaller и при отсутствии ставит его через pip."""
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller не установлен. Устанавливаю...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])
    import PyInstaller

    print(f"PyInstaller: {PyInstaller.__version__}")


def ensure_pyqt5() -> None:
    """Проверяет PyQt5 и при отсутствии ставит его через pip."""
    try:
        from PyQt5.QtCore import QT_VERSION_STR

        print(f"PyQt5: Qt {QT_VERSION_STR}")
    except ImportError:
        print("PyQt5 не установлен. Устанавливаю...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "PyQt5"])


def ensure_psycopg2() -> bool:
    """Проверяет psycopg2; при отсутствии пытается установить psycopg2-binary.

    Для сборки EXE драйвер PostgreSQL обязателен: он должен попасть в exe,
    иначе пользователь получит ModuleNotFoundError при подключении.
    """
    try:
        psycopg2 = importlib.import_module("psycopg2")
        print(f"psycopg2: {getattr(psycopg2, '__version__', 'установлен')}")
        return True
    except ImportError:
        print("psycopg2 не установлен. Устанавливаю psycopg2-binary...")
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "psycopg2-binary"]
            )
        except Exception as exc:  # noqa: BLE001 - показываем причину
            print(f"  [ошибка установки] {exc}")
            print("для сборки нужен psycopg2-binary")
            return False
        try:
            psycopg2 = importlib.import_module("psycopg2")
            print(f"psycopg2: {getattr(psycopg2, '__version__', 'установлен')}")
            return True
        except ImportError:
            print("для сборки нужен psycopg2-binary")
            return False


def filter_hidden_imports(hidden_imports: list[str]) -> list[str]:
    """Оставляет только реально импортируемые модули.

    Без фильтра PyInstaller падает на --hidden-import для неустановленной
    опциональной библиотеки (например, openpyxl).
    """
    kept: list[str] = []
    for name in hidden_imports:
        try:
            importlib.import_module(name)
        except (ImportError, ModuleNotFoundError):
            print(f"  [пропущен hidden-import] {name} — не установлен/не найден")
            continue
        kept.append(name)
    return kept


def check_project() -> bool:
    """Проверяет импортируемость модулей и наличие обязательных файлов."""
    print("\n=== Проверка проекта ===")
    ok = True

    for module in PROJECT_MODULES:
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001 - показываем причину
            print(f"  [ошибка импорта] {module}: {exc}")
            ok = False
    if ok:
        print(f"  модули: {len(PROJECT_MODULES)} — импортируются")

    required = [
        PROJECT_ROOT / "config.example.json",
        PROJECT_ROOT / "db" / "schema.sql",
        PROJECT_ROOT / "db" / "schema_views.sql",
        PROJECT_ROOT / "db" / "schema_full.sql",
        ICON_PATH,
        PROJECT_ROOT / GUI_ENTRY,
        PROJECT_ROOT / CLI_ENTRY,
    ]
    for path in required:
        if not path.exists():
            print(f"  [нет файла] {path}")
            ok = False
    if not ICON_PATH.exists():
        print(f"  [нет иконки] {ICON_PATH} — создайте: python tools/make_icon.py")
    print(f"  версия приложения: {APP_VERSION}")
    return ok


def _datas_existing() -> list[tuple[Path, str]]:
    """Только существующие элементы DATAS (отсутствие не ломает сборку)."""
    result = []
    for source, destination in DATAS:
        if source.exists():
            result.append((source, destination))
        else:
            print(f"  [пропущены данные] {source} — файл не найден")
    return result


def _build_command(name: str, entry: Path, windowed: bool, onefile: bool) -> list[str]:
    """Собирает командную строку PyInstaller."""
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--name",
        name,
        "--console" if not windowed else "--windowed",
        "--noconfirm",
        "--clean",
        "--distpath", str(DIST_DIR),
        "--onefile" if onefile else "--onedir",
    ]

    if ICON_PATH.exists():
        command.extend(["--icon", str(ICON_PATH)])

    # Без этих двух ключей --onefile с PyQt5 не запускается (DLL/плагины).
    command.extend(["--collect-binaries", "PyQt5"])
    command.extend(["--collect-data", "PyQt5"])

    # PostgreSQL-драйвер обязателен: собираем и его бинарники, и подмодули.
    command.extend(["--collect-binaries", "psycopg2"])
    command.extend(["--collect-submodules", "psycopg2"])
    # Остальные драйверы включаем только если они установлены в окружении.
    for driver in ("pyodbc", "oracledb", "psycopg"):
        try:
            importlib.import_module(driver)
        except (ImportError, ModuleNotFoundError):
            print(f"  [пропущен драйвер] {driver} — не установлен")
            continue
        command.extend(["--collect-binaries", driver])
        command.extend(["--collect-submodules", driver])

    for hidden in filter_hidden_imports(HIDDEN_IMPORTS):
        command.extend(["--hidden-import", hidden])

    for package in COLLECT_SUBMODULES:
        try:
            importlib.import_module(package)
        except (ImportError, ModuleNotFoundError):
            print(f"  [пропущен collect-submodules] {package} — не установлен")
            continue
        command.extend(["--collect-submodules", package])

    # DLL pywin32 (pywintypes312.dll, pythoncom312.dll) кладём в корень
    # сборки: без них импорт pywintypes падает на чистом компьютере.
    try:
        import pythoncom
        import pywintypes

        for dll in (Path(pywintypes.__file__), Path(pythoncom.__file__)):
            if dll.is_file():
                command.extend(["--add-binary", f"{dll}{os.pathsep}."])
    except ImportError:
        pass

    for module in EXCLUDED_MODULES:
        command.extend(["--exclude-module", module])

    for source, destination in _datas_existing():
        command.extend(["--add-data", f"{source}{os.pathsep}{destination}"])

    command.append(str(entry))
    return command


def _run_build(title: str, name: str, entry: Path, windowed: bool, onefile: bool) -> bool:
    """Запускает сборку одного варианта и печатает команду."""
    print(f"\n=== Сборка {title} ===")
    if not entry.exists():
        print(f"  [ошибка] нет точки входа {entry}")
        return False

    command = _build_command(name, entry, windowed, onefile)
    print("Команда: " + " ".join(command))
    result = subprocess.run(command, cwd=str(PROJECT_ROOT))
    return result.returncode == 0


def build_gui(onefile: bool = True) -> bool:
    """Собирает GUI-версию."""
    return _run_build(
        "GUI",
        GUI_NAME,
        PROJECT_ROOT / GUI_ENTRY,
        windowed=True,
        onefile=onefile,
    )


def build_cli(onefile: bool = True) -> bool:
    """Собирает CLI-версию."""
    return _run_build(
        "CLI",
        CLI_NAME,
        PROJECT_ROOT / CLI_ENTRY,
        windowed=False,
        onefile=onefile,
    )


def copy_runtime_files() -> None:
    """Кладёт рядом с EXE config.json и рабочие каталоги logs/ и data/."""
    if not DIST_DIR.exists():
        return

    targets: list[Path] = []
    for item in DIST_DIR.iterdir():
        if item.is_dir():
            targets.append(item)
    if any(item.is_file() for item in DIST_DIR.iterdir()):
        targets.append(DIST_DIR)

    for target in targets:
        config_path = target / "config.json"
        source = PROJECT_ROOT / "config.example.json"
        if source.exists() and not config_path.exists():
            shutil.copy2(source, config_path)
        (target / "logs").mkdir(exist_ok=True)
        (target / "data").mkdir(exist_ok=True)
        # Инструкция первого входа — рядом с EXE, всегда свежая.
        readme_source = PROJECT_ROOT / "README.txt"
        if readme_source.exists():
            shutil.copy2(readme_source, target / "README.txt")
        print(f"  рабочие файлы: {target}")


def check_python_version() -> bool:
    """Не позволяет собирать EXE на непроверенной версии Python."""
    current = sys.version_info[:2]
    if current not in SUPPORTED_PYTHON:
        print(
            f"  [ошибка] Python {sys.version.split()[0]} не поддерживается сборкой: "
            "нужен Python 3.11, 3.12 или 3.14."
        )
        return False
    print(f"  Python: {sys.version.split()[0]}")
    return True


def check_qt_platform(path: Path) -> tuple[bool, str]:
    """Проверяет, что в EXE попал плагин Qt platforms/qwindows.dll."""
    try:
        from PyInstaller.archive.readers import CArchiveReader

        toc = CArchiveReader(str(path)).toc
    except Exception as exc:  # noqa: BLE001 - проверка не должна скрывать причину
        return False, f"не удалось прочитать архив EXE: {exc}"
    plugin = str(
        Path("PyQt5") / "Qt5" / "plugins" / "platforms" / "qwindows.dll"
    )
    if plugin not in toc:
        return False, "в EXE нет плагина Qt platforms/qwindows.dll"
    return True, "плагин Qt platforms/qwindows.dll есть"


def _pyz_module_names(path: Path) -> list[str]:
    """Имена модулей из встроенного архива PYZ (pure-Python часть EXE)."""
    import os
    import tempfile

    from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

    reader = CArchiveReader(str(path))
    pyz_name = None
    for name in reader.toc:
        if str(name).endswith(".pyz"):
            pyz_name = name
            break
    if pyz_name is None:
        return []
    data = reader.extract(pyz_name)
    fd, temp_path = tempfile.mkstemp(suffix=".pyz")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        archive = ZlibArchiveReader(temp_path)
        return [str(name) for name in archive.toc]
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass


def check_psycopg2_driver(path: Path) -> tuple[bool, str]:
    """Проверяет, что в EXE попал драйвер PostgreSQL psycopg2."""
    try:
        from PyInstaller.archive.readers import CArchiveReader

        toc = CArchiveReader(str(path)).toc
    except Exception as exc:  # noqa: BLE001 - проверка не должна скрывать причину
        return False, f"не удалось прочитать архив EXE: {exc}"
    names = [str(name).replace("\\", "/").lower() for name in toc]
    has_binary = any(
        "psycopg2/_psycopg" in name and name.endswith(".pyd")
        for name in names
    )
    if not has_binary:
        return False, "в EXE нет psycopg2/_psycopg (pyd)"
    try:
        pyz_names = [name.lower() for name in _pyz_module_names(path)]
    except Exception as exc:  # noqa: BLE001 - проверка не должна скрывать причину
        return False, f"не удалось прочитать PYZ-архив EXE: {exc}"
    has_module = any(
        name == "psycopg2" or name.startswith("psycopg2.")
        for name in pyz_names
    )
    if not has_module:
        return False, "в EXE нет psycopg2/__init__.py"
    return True, "драйвер PostgreSQL psycopg2 есть"


# Совместимые имена для тестов и вызовов из других модулей.
check_psycopg2 = check_psycopg2_driver
check_psycopg2_in_exe = check_psycopg2_driver
check_psycopg2_in_archive = check_psycopg2_driver
check_postgres_driver = check_psycopg2_driver


def check_segno_module(path: Path) -> tuple[bool, str]:
    """Проверяет, что в EXE попала библиотека QR-кода segno."""
    try:
        pyz_names = [name.lower() for name in _pyz_module_names(path)]
    except Exception as exc:  # noqa: BLE001 - проверка не должна скрывать причину
        return False, f"не удалось прочитать PYZ-архив EXE: {exc}"
    has_module = any(
        name == "segno" or name.startswith("segno.")
        for name in pyz_names
    )
    if not has_module:
        return False, "в EXE нет библиотеки segno (QR-код недоступен)"
    return True, "библиотека QR-кода segno есть"


def check_exe_version(path: Path, timeout: int = 60) -> tuple[bool, str]:
    """Запускает EXE с --version и сверяет вывод с APP_VERSION."""
    expected = f"{APP_NAME} {APP_VERSION}"
    try:
        result = subprocess.run(
            [str(path), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"EXE не ответил на --version за {timeout} с"
    except OSError as exc:
        return False, f"не удалось запустить EXE с --version: {exc}"
    output = (result.stdout or "").strip()
    if result.returncode != 0:
        return False, (
            f"EXE --version завершился с кодом {result.returncode}: "
            f"{output or (result.stderr or '').strip()}"
        )
    if output != expected:
        return False, (
            f"версия EXE не совпадает: ожидалось «{expected}», "
            f"получено «{output}»"
        )
    return True, f"--version: {output}"


def check_exe(path: Path) -> tuple[bool, str]:
    """Проверяет, что файл — настоящий запускаемый EXE.

    Windows запускает файл только тогда, когда он начинается с «MZ» и внутри
    есть подпись PE. Битый EXE из релиза v2.2.0 начинался с заголовка HTTP
    multipart: Windows отвечал «Не удалось запустить это приложение на вашем
    ПК». Такая проверка не даёт опубликовать испорченный файл.

    Возвращает (годен, пояснение).
    """
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            header = handle.read(64)
            if header[:2] != b"MZ":
                return False, (
                    "в начале файла нет сигнатуры MZ — файл повреждён или "
                    "сохранён как текст"
                )
            if len(header) < 64:
                return False, "файл короче заголовка DOS"
            offset = struct.unpack_from("<I", header, 0x3C)[0]
            handle.seek(offset)
            if handle.read(4) != b"PE\0\0":
                return False, "нет подписи PE по смещению из заголовка DOS"
    except OSError as exc:
        return False, f"нет доступа к файлу: {exc}"
    return True, f"{size / (1024 * 1024):.1f} МБ"


def verify_dist() -> bool:
    """Проверяет все EXE в dist/. Битый файл публиковать нельзя."""
    print("\n=== Проверка файлов dist/ ===")
    if not DIST_DIR.exists():
        print("  dist/ не создан")
        return False
    files = sorted(DIST_DIR.rglob("*.exe"))
    if not files:
        print("  EXE не найдены")
        return False
    ok = True
    for item in files:
        fine, note = check_exe(item)
        print(f"  {item.relative_to(DIST_DIR)}: {'OK' if fine else 'ОШИБКА'} — {note}")
        if item.name.lower() == f"{GUI_NAME}.exe".lower() and fine:
            qt_ok, qt_note = check_qt_platform(item)
            print(f"    Qt: {'OK' if qt_ok else 'ОШИБКА'} — {qt_note}")
            fine = fine and qt_ok
            pg_ok, pg_note = check_psycopg2_driver(item)
            print(f"    PostgreSQL: {'OK' if pg_ok else 'ОШИБКА'} — {pg_note}")
            fine = fine and pg_ok
            qr_ok, qr_note = check_segno_module(item)
            print(f"    QR (segno): {'OK' if qr_ok else 'ОШИБКА'} — {qr_note}")
            fine = fine and qr_ok
            ver_ok, ver_note = check_exe_version(item)
            print(f"    Версия: {'OK' if ver_ok else 'ОШИБКА'} — {ver_note}")
            fine = fine and ver_ok
        ok = ok and fine
    return ok


def _sha256(path: Path) -> str:
    """Контрольная сумма файла."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def report() -> None:
    """Итоговый отчёт: файлы в dist/, размер и SHA-256."""
    print("\n=== Итоги ===")
    if not DIST_DIR.exists():
        print("  dist/ не создан")
        return
    for item in sorted(DIST_DIR.rglob("*")):
        if item.is_file() and item.suffix.lower() in (".exe", ""):
            size = item.stat().st_size / (1024 * 1024)
            print(f"  {item.relative_to(DIST_DIR)}  {size:.1f} МБ")
            print(f"    sha256: {_sha256(item)}")
            fine, note = check_exe(item)
            print(f"    проверка EXE: {'OK' if fine else 'ОШИБКА'} — {note}")


# --------------------------------------------------------------------------- #
#  Точка входа
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    """Разбирает аргументы и выполняет сборку."""
    raw_args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="Сборка EXE продукта на ядре CMDB")
    parser.add_argument("--gui", action="store_true", help="только GUI")
    parser.add_argument("--cli", action="store_true", help="только CLI")
    parser.add_argument("--onefile", action="store_true", help="один файл (по умолчанию)")
    parser.add_argument("--dir", action="store_true", help="папка с файлами")
    parser.add_argument("--clean", action="store_true", help="только очистка")
    parser.add_argument("--name", default="", help="имя GUI EXE (по умолчанию CMDB)")
    parser.add_argument("--cli-name", default="", help="имя CLI EXE")
    parser.add_argument("--entry", default="", help="точка входа GUI (по умолчанию run_gui.py)")
    parser.add_argument("--cli-entry", default="", help="точка входа CLI")
    parser.add_argument("--icon", default="", help="путь к иконке .ico")
    parser.add_argument("--hidden-import", action="append", default=[],
                        dest="hidden_imports", help="добавить hidden-import")
    parser.add_argument("--data", action="append", default=[],
                        metavar="SRC=DEST", help="добавить данные в сборку")
    parser.add_argument("--project-module", action="append", default=[],
                        dest="project_modules", help="добавить проверяемый модуль")
    parser.add_argument("--dist", default="", help="каталог готовой сборки")
    args = parser.parse_args(raw_args)

    if args.clean:
        clean()
        return 0

    # Кириллица в пути проекта или .venv: Qt отдаёт путь к плагинам с «???»,
    # поэтому собираем во временной папке на ASCII-пути автоматически.
    if not os.environ.get(STAGING_ENV) and needs_ascii_staging():
        print("Путь проекта или .venv содержит не-ASCII символы: "
              "собираю во временной папке на ASCII-пути.")
        return run_staged_build(raw_args, PROJECT_ROOT)

    configure(
        name=args.name or None, entry=args.entry or None,
        cli_name=args.cli_name or None, cli_entry=args.cli_entry or None,
        icon=args.icon or None, hidden_imports=args.hidden_imports,
        datas=args.data, project_modules=args.project_modules,
        dist_dir=args.dist or None,
    )

    onefile = not args.dir
    print("Режим:", "onefile" if onefile else "onedir")

    if not check_python_version():
        return 2

    ensure_pyinstaller()
    ensure_pyqt5()
    if not ensure_psycopg2():
        print("\nДля сборки нужен psycopg2-binary. Сборка остановлена.")
        return 2

    if not check_project():
        print("\nПроверка проекта выявила проблемы. Сборка остановлена.")
        return 2

    clean()
    results: list[tuple[str, bool]] = []

    if not args.cli:
        results.append(("GUI", build_gui(onefile)))
    if not args.gui:
        results.append(("CLI", build_cli(onefile)))

    copy_runtime_files()
    dist_ok = verify_dist()
    if os.environ.get(STAGING_ENV):
        print(f"  Сборка шла во временной папке ASCII: {PROJECT_ROOT}")

    print("\n=== Итоги сборки ===")
    for name, success in results:
        print(f"  {name}: {'OK' if success else 'ОШИБКА'}")
    report()

    if not dist_ok:
        print("\nФайлы в dist/ не прошли проверку: публиковать их нельзя.")
        return 1
    return 0 if all(success for _name, success in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
