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
  * сборка идёт только на проверенном Python 3.11–3.12: на Python 3.14
    PyQt5 5.15 даёт сбои запуска и плагина Qt (инцидент v3.14.0);
  * в готовом EXE проверяется наличие плагина Qt platforms/qwindows.dll;
  * собранный CMDB.exe запускается с --version, вывод сверяется с APP_VERSION;
  * версия приложения в имя EXE не попадает: она видна только в справке
    приложения, поэтому обновление версии не меняет путь к файлу на сетевом
    диске и ярлыки пользователей продолжают работать.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import shutil
import struct
import subprocess
import sys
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
SUPPORTED_PYTHON = ((3, 11), (3, 12))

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
    # Веб-версия: внутренний режим --serve-web запускает uvicorn и FastAPI.
    "uvicorn",
    "fastapi",
    "starlette",
    "multipart",
    "python_multipart",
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
]

# Пакеты, у которых модули подключаются по строковым именам (uvicorn:
# циклы событий, протоколы, middleware). Собираем все их подмодули.
COLLECT_SUBMODULES = ["uvicorn", "fastapi", "starlette", "web"]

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

# Другие Qt-биндинги и тяжёлые библиотеки в сборку не попадают.
EXCLUDED_MODULES = [
    "PyQt6",
    "PySide2",
    "PySide6",
    "pandas",
    "numpy",
    "matplotlib",
    # oracledb тяжёлый: для Oracle запускайте из исходников с установленным
    # пакетом oracledb (см. docs/DATABASES.md); сборка остаётся < 100 МБ.
    "oracledb",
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
]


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
        PROJECT_ROOT / "assets" / "cmdb.ico",
        PROJECT_ROOT / "main.py",
        PROJECT_ROOT / "run_gui.py",
        PROJECT_ROOT / "main_cli.py",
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
        "--onefile" if onefile else "--onedir",
    ]

    if ICON_PATH.exists():
        command.extend(["--icon", str(ICON_PATH)])

    # Без этих двух ключей --onefile с PyQt5 не запускается (DLL/плагины).
    command.extend(["--collect-binaries", "PyQt5"])
    command.extend(["--collect-data", "PyQt5"])

    for hidden in filter_hidden_imports(HIDDEN_IMPORTS):
        command.extend(["--hidden-import", hidden])

    for package in COLLECT_SUBMODULES:
        try:
            importlib.import_module(package)
        except (ImportError, ModuleNotFoundError):
            print(f"  [пропущен collect-submodules] {package} — не установлен")
            continue
        command.extend(["--collect-submodules", package])

    for module in EXCLUDED_MODULES:
        command.extend(["--exclude-module", module])

    import os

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
        "CMDB",
        PROJECT_ROOT / "run_gui.py",
        windowed=True,
        onefile=onefile,
    )


def build_cli(onefile: bool = True) -> bool:
    """Собирает CLI-версию."""
    return _run_build(
        "CLI",
        "CMDB_CLI",
        PROJECT_ROOT / "main_cli.py",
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
            "нужен Python 3.11 или 3.12 (на 3.14 ломается запуск PyQt5/Qt)."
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
        if item.name.lower() == "cmdb.exe" and fine:
            qt_ok, qt_note = check_qt_platform(item)
            print(f"    Qt: {'OK' if qt_ok else 'ОШИБКА'} — {qt_note}")
            fine = fine and qt_ok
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
    parser = argparse.ArgumentParser(description="Сборка EXE для CMDB")
    parser.add_argument("--gui", action="store_true", help="только GUI")
    parser.add_argument("--cli", action="store_true", help="только CLI")
    parser.add_argument("--onefile", action="store_true", help="один файл (по умолчанию)")
    parser.add_argument("--dir", action="store_true", help="папка с файлами")
    parser.add_argument("--clean", action="store_true", help="только очистка")
    args = parser.parse_args(argv)

    if args.clean:
        clean()
        return 0

    onefile = not args.dir
    print("Режим:", "onefile" if onefile else "onedir")

    if not check_python_version():
        return 2

    ensure_pyinstaller()
    ensure_pyqt5()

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
