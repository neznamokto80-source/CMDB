"""
Точка входа GUI-приложения CMDB.

Порядок: конфиг → логи → перехват падений → QApplication → стартовые проверки
БД (с диалогами «создать?», «открыть лог / другой путь / выход») → окно.
Каждый этап пишется в журнал. Необработанные исключения попадают в лог и в
диалог, а жёсткие падения — в cmdb_crash_YYYYMMDD.log.
"""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import traceback
from pathlib import Path

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox

from gui.version import APP_NAME, APP_VERSION
from services import AppServices
from services.auth_service import AuthService
from ui import style
from ui.dialogs.login_dialog import LoginDialog, force_password_change
from ui.main_window import MainWindow
from utils.config import load_config, validate_config
from utils.demo import seed_demo
from utils.folders import check_folders
from utils.logging import (
    enable_crash_log,
    log_environment,
    log_file_path,
    setup_logging,
)
from utils.paths import app_dir, data_dir, has_legacy_data, has_profile_data, migrate_legacy_data, user_data_dir
from utils.db_warning import take_warning
from utils.startup import ask_move_plaintext_password, open_log, prepare_database

logger = logging.getLogger(__name__)


def _run_audit_export_timer(services) -> None:
    """Тик таймера выгрузки журнала: ошибки не роняют программу."""
    try:
        result = services.audit_export.maybe_daily()
        if isinstance(result, dict) and result.get("exported"):
            logger.info("Журнал выгружен: %s строк", result["exported"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Журнал не выгружен: %s", exc)


def run_daily_tasks(services) -> None:
    """Копия базы с вложениями и выгрузка журнала: раз в сутки.

    Ошибка не мешает работе: причина пишется в журнал.
    """
    def make_backup() -> None:
        try:
            if services.backup.is_due():
                result = services.backup.create("daily")
                logger.info("Копия создана: %s", result.get("path"))
        except Exception as exc:  # noqa: BLE001 - копия не должна мешать
            logger.warning("Копия не создана: %s", exc, exc_info=True)

    # Архив базы и вложений — в отдельном потоке: окно не ждёт.
    threading.Thread(target=make_backup, name="cmdb-backup",
                     daemon=True).start()
    try:
        result = services.audit_export.maybe_daily()
        if result.get("exported"):
            logger.info("Журнал выгружен: %s строк", result["exported"])
    except Exception as exc:  # noqa: BLE001 - выгрузка не должна мешать
        logger.warning("Журнал не выгружен: %s", exc, exc_info=True)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Аргументы командной строки (разбираются до создания QApplication)."""
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="Учёт рабочих мест и техники с историей изменений",
    )
    parser.add_argument(
        "--db",
        metavar="ПУТЬ",
        help="путь к файлу БД (переопределяет config.json)",
    )
    parser.add_argument(
        "--seed-demo",
        type=int,
        default=0,
        metavar="N",
        help="создать N демонстрационных рабочих мест (например, 500)",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="показать версию и выйти (без окна и без базы)",
    )
    parser.add_argument(
        "--check-drivers",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    # Внутренний режим: собранный EXE запускает веб-сервер сам, без окна.
    parser.add_argument(
        "--serve-web",
        action="store_true",
        help="запустить веб-сервер без окна (внутренний режим)",
    )
    parser.add_argument(
        "--host",
        metavar="HOST",
        help="адрес веб-сервера (для --serve-web)",
    )
    parser.add_argument(
        "--port",
        type=int,
        metavar="PORT",
        help="порт веб-сервера (для --serve-web)",
    )
    parser.add_argument(
        "--ssl-certfile",
        metavar="FILE",
        default="",
        help="сертификат TLS для веб-сервера",
    )
    parser.add_argument(
        "--ssl-keyfile",
        metavar="FILE",
        default="",
        help="ключ TLS для веб-сервера",
    )
    args = parser.parse_args(argv)
    if args.serve_web:
        if not args.host or not str(args.host).strip():
            parser.error("--serve-web требует --host")
        if args.port is None:
            parser.error("--serve-web требует --port")
        if not 1 <= args.port <= 65535:
            parser.error("--port должен быть числом от 1 до 65535")
        if bool(args.ssl_certfile) != bool(args.ssl_keyfile):
            parser.error("--ssl-certfile и --ssl-keyfile задаются вместе")
    return args


def serve_web(args: argparse.Namespace) -> int:
    """Внутренний режим: запускает uvicorn с приложением web.main:app.

    Так собранный EXE запускает веб-версию: sys.executable — это сам
    CMDB.exe, поэтому `-m uvicorn` не подходит.
    """
    from utils.config import load_config
    from utils.access import can_admin as _can_admin

    # Запуск веб-сервера разрешён только администратору. Не-админ не
    # получает работающий сервер и слушающий порт — проверка на уровне кода.
    try:
        config = load_config()
    except Exception as exc:  # noqa: BLE001 - причина важнее типа
        print(f"Веб-сервер не запущен: {exc}", file=sys.stderr)
        return 2
    role = getattr(config, "role", "admin")
    login = ""
    try:
        login = str(getattr(config, "current_user", "") or "").strip()
    except Exception:  # noqa: BLE001
        login = ""
    if login:
        try:
            from db.connection import Database

            db = Database(config.db_path)
            try:
                row = db.query_one(
                    "SELECT role FROM app_users WHERE login = ? AND is_active = 1",
                    (login.lower(),),
                )
                if row is not None:
                    role = str(row["role"])
            finally:
                db.close()
        except Exception:  # noqa: BLE001
            pass
    if not _can_admin(str(role)):
        print(
            "Веб-сервер не запущен: запускать веб-сервер может только "
            "администратор.",
            file=sys.stderr,
        )
        return 1

    try:
        import uvicorn
    except ModuleNotFoundError:
        from web.install import ensure_web_dependencies

        _installed, _detail = ensure_web_dependencies()
        if not _installed:
            print(_detail, file=sys.stderr)
            return 2
        import uvicorn

    from web.main import app as web_app
    from web.security import load_settings

    # Ключ и настройки читаются так же, как при `python -m uvicorn`.
    try:
        load_settings(config)
    except Exception as exc:  # noqa: BLE001 - причина важнее типа
        print(f"Веб-сервер не запущен: {exc}", file=sys.stderr)
        return 2
    options: dict = {}
    if args.ssl_certfile:
        options["ssl_certfile"] = args.ssl_certfile
    if args.ssl_keyfile:
        options["ssl_keyfile"] = args.ssl_keyfile
    print(f"Веб-сервер CMDB: {args.host}:{args.port}")
    uvicorn.run(web_app, host=args.host, port=int(args.port), **options)
    return 0


def install_excepthook() -> None:
    """Необработанная ошибка: пишем трассировку в лог и показываем диалог."""

    def hook(exc_type, exc, tb) -> None:
        logger.critical("Необработанная ошибка: %s", exc, exc_info=(exc_type, exc, tb))
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        app = QApplication.instance()
        if app is not None:
            box = QMessageBox()
            box.setIcon(QMessageBox.Critical)
            box.setWindowTitle("Внутренняя ошибка")
            box.setText(str(exc) or exc_type.__name__)
            box.setInformativeText(f"Подробности в журнале:\n{log_file_path()}")
            box.setDetailedText(text)
            box.exec_()

    sys.excepthook = hook


def install_qt_message_handler() -> None:
    """Пишет сообщения Qt (предупреждения и ошибки) в общий журнал."""
    from PyQt5.QtCore import qInstallMessageHandler

    levels = {
        0: logging.DEBUG,
        1: logging.WARNING,
        2: logging.ERROR,
        3: logging.CRITICAL,
    }

    seen: set[str] = set()

    def handler(mode, context, message) -> None:
        text = str(message)
        level = levels.get(mode, logging.INFO)
        # Одинаковые сообщения Qt пишем подробно один раз, дальше — в DEBUG.
        # Иначе одно предупреждение о шрифтах забивает весь журнал.
        if text in seen:
            level = logging.DEBUG
        else:
            seen.add(text)
        logging.getLogger("qt").log(level, "%s", text)

    qInstallMessageHandler(handler)


def show_startup_error(exc: BaseException) -> None:
    """Показывает ошибку запуска; сам не должен падать."""
    try:
        box = QMessageBox()
        box.setIcon(QMessageBox.Critical)
        box.setWindowTitle("Не удалось запустить приложение")
        box.setText(str(exc) or exc.__class__.__name__)
        box.setInformativeText(
            "Подробности в журнале:\n"
            f"{log_file_path()}\n\n"
            "Открыть журнал можно кнопкой ниже."
        )
        log_button = box.addButton("Открыть лог", QMessageBox.ActionRole)
        box.addButton("Выход", QMessageBox.RejectRole)
        box.exec_()
        if box.clickedButton() is log_button:
            open_log()
    except Exception:  # noqa: BLE001 - диалог не должен скрывать причину
        logger.exception("Не удалось показать окно ошибки запуска")


def main(argv: list[str] | None = None) -> int:
    """Запуск приложения. Возвращает код выхода."""
    raw_args = list(argv if argv is not None else sys.argv[1:])
    # Режим самой службы Windows: SCM запускает CMDB.exe --service-run.
    if raw_args[:1] == ["--service-run"]:
        from web.windows_service import run_service_host

        return run_service_host()
    # Служебный режим для собранного EXE: команды службы Windows без окна.
    if raw_args[:1] == ["--service-command"]:
        from web.windows_service import cli as service_cli

        return service_cli(raw_args[1:])
    args = parse_args(raw_args)

    # Версия: печатаем и выходим до конфига, журналов, Qt и базы.
    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0

    if args.check_drivers:
        import importlib.util

        for name in ("psycopg2", "psycopg", "pyodbc", "oracledb"):
            spec = importlib.util.find_spec(name)
            status = "доступен" if spec is not None else "не установлен"
            print(f"{name}: {status}")
        return 0

    # Внутренний режим веб-сервера: без окна, конфига приложения и Qt.
    if args.serve_web:
        return serve_web(args)

    # Однократный перенос данных из папки программы в профиль пользователя.
    try:
        from PyQt5.QtWidgets import QApplication, QMessageBox
        _old_root = app_dir()
        _new_root = user_data_dir()
        if not has_profile_data(_new_root) and has_legacy_data(_old_root):
            _app = QApplication.instance() or QApplication(sys.argv[:1])
            _box = QMessageBox()
            _box.setWindowTitle("Найдены данные старой версии")
            _box.setText(
                "Найдены данные старой версии в папке программы.\n"
                f"Путь: {_old_root}\n\nПеренести их в профиль пользователя?"
            )
            _box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            _yes = _box.button(QMessageBox.Yes)
            _no = _box.button(QMessageBox.No)
            if _yes is not None:
                _yes.setText("Перенести в профиль")
            if _no is not None:
                _no.setText("Не переносить, начать с чистой базы")
            if _box.exec_() == QMessageBox.Yes:
                migrate_legacy_data(_old_root, _new_root)
        elif has_profile_data(_new_root) and has_legacy_data(_old_root):
            _app = QApplication.instance() or QApplication(sys.argv[:1])
            QMessageBox.warning(
                None,
                "Старые файлы не используются",
                "Старые файлы в папке программы не используются.\n"
                f"Путь: {_old_root}"
            )
    except Exception as exc:  # noqa: BLE001 - диалог не должен ломать старт
        print(f"Миграция данных: {exc}", file=sys.stderr)

    # Конфиг читаем до логирования: из него берётся каталог журналов.
    try:
        config = load_config()
    except Exception as exc:  # noqa: BLE001 - без конфига нет и каталога логов
        print(f"Не удалось прочитать config.json: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 2

    if args.db:
        config.set("database", "path", args.db)
        try:
            config.save()
        except OSError as exc:
            print(f"Не удалось сохранить config.json: {exc}", file=sys.stderr)

    problems = validate_config(config)
    if problems:
        text = ("Файл config.json содержит ошибки. Исправьте его и запустите "
                "программу снова:\n\n- " + "\n- ".join(problems) +
                f"\n\nФайл: {config.path}")
        print(text, file=sys.stderr)
        app = QApplication.instance() or QApplication(sys.argv[:1])
        QMessageBox.critical(None, "Ошибка config.json", text)
        return 2

    try:
        setup_logging(
            config.log_dir,
            str(config.value("logging", "level", "INFO")),
            int(config.value("logging", "max_bytes", 2 * 1024 * 1024)),
            int(config.value("logging", "backup_count", 5)),
        )
    except Exception as exc:  # noqa: BLE001 - лог не должен мешать запуску
        print(f"Не удалось настроить журнал: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 2

    enable_crash_log(config.log_dir)
    log_environment()
    logger.info("Старт %s v%s (Python %s)", APP_NAME, APP_VERSION, sys.version.split()[0])
    logger.info("Файл БД по конфигу: %s", config.db_path)

    exit_code = 1
    splash = None
    try:
        logger.info("Создаю QApplication")
        app = QApplication(sys.argv[:1])
        from ui.design.dialogs import install_dialog_filter

        install_dialog_filter(app)
        app.setApplicationName(APP_NAME)
        app.setApplicationVersion(APP_VERSION)
        install_excepthook()
        install_qt_message_handler()

        logger.info("Применяю тему: %s", config.theme)
        style.set_app_icon(app)
        style.apply_theme(app, config.theme)

        # Внешняя СУБД: одно короткое предупреждение за сеанс, без запрета работы.
        engine_warning = take_warning(
            config.value("database", "engine", "sqlite"), "gui"
        )
        if engine_warning:
            logger.warning("%s", engine_warning)
            QMessageBox.information(None, "Внешняя СУБД", engine_warning)

        # Открытый пароль БД в config.json: предупредить и предложить перенос.
        ask_move_plaintext_password(config)

        # Пароль внешней СУБД: если password_ref не расшифровался, спросить один раз.
        if config.db_is_external and not str(config.db_settings.get("password") or "").strip():
            from PyQt5.QtWidgets import QInputDialog, QLineEdit, QMessageBox
            from db.external import connect_external
            from utils import secrets_store

            text, ok = QInputDialog.getText(
                None, "Введите пароль СУБД", "Пароль:", QLineEdit.Password
            )
            if not ok or not str(text or "").strip():
                logger.warning("Пароль СУБД не введён, запуск остановлен")
                return 1
            password = str(text)
            settings = dict(config.db_settings)
            settings["password"] = password
            try:
                conn = connect_external(config.db_engine, settings, config.timeout)
                conn.close()
            except Exception as exc:  # noqa: BLE001
                logger.exception("Не удалось подключиться к СУБД")
                QMessageBox.critical(None, "Ошибка подключения", str(exc))
                return 1
            try:
                ref = secrets_store.store_password(password)
                config.set("database", "password_ref", ref)
                config.set("database", "password", "")
                config.save()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось сохранить пароль: %s", exc)

        # Права папок: база, программа, конфиг и ключ копий.
        key_setting = str(config.value("security", "backup_key_file", "") or "")
        key_path = (Path(key_setting) if key_setting
                    else config.db_path.parent / "backup.key")
        folders = check_folders(
            app_dir(), config.db_path,
            require_readonly_app=bool(
                config.value("security", "require_readonly_app_dir", False)
            ),
            config_path=config.path,
            key_path=key_path,
        )
        if not folders["ok"]:
            logger.error("Права папок не подходят: %s", folders["problems"])
            QMessageBox.critical(
                None, "Права папок", "\n".join(folders["problems"])
            )
            return 1

        logger.info("Проверяю базу данных")
        while True:
            database = prepare_database(config)
            if database is None:
                logger.warning("Запуск остановлен на этапе проверки БД")
                return 1

            # Вход по логину и паролю: роль берётся из таблицы app_users.
            # Число повторов хеша — из настроек: поднять можно без сброса паролей.
            auth = AuthService(
                database,
                iterations=int(config.value("web", "password_iterations", 600000)
                               or 600000),
            )
            if auth.ensure_bootstrap():
                logger.warning("Создана первая учётная запись администратора")
            login = LoginDialog(auth, config=config)
            result = login.exec_()
            if login.database_changed:
                logger.info("База данных изменена на этапе входа")
                database.close()
                config = load_config()
                continue
            if result != QDialog.Accepted or not login.user:
                logger.info("Вход не выполнен, приложение закрыто")
                database.close()
                return 1
            break
        # Первый вход и сброс пароля: без своей смены пароля работа закрыта.
        if not force_password_change(auth, login.user):
            logger.info("Пароль не сменён, приложение закрыто")
            database.close()
            return 1
        current_user = str(login.user["login"])
        role = str(login.user["role"])
        logger.info("Пользователь: %s, роль %s", current_user, role)

        # Строка состояния запуска — только после входа в систему.
        # Главное окно откроется после заполнения полосы.
        from ui.startup_splash import StartupSplash

        splash = StartupSplash(APP_NAME)
        splash.show_centered()
        splash.set_step(20, "Подготовка данных…")

        if args.seed_demo > 0:
            created = seed_demo(database, current_user, args.seed_demo)
            logger.info("Демо-данные: %s", created)

        # Миграция ITSM-таблиц в отдельную базу itsm.db (разовая, повторяемая).
        try:
            from db.itsm_migration import migrate_itsm
            from db.connection import Database as _Db

            itsm_path = config.itsm_db_path
            migrate_itsm(config.db_path, itsm_path)
            itsm_database = _Db(itsm_path)
        except Exception as exc:  # noqa: BLE001 - портал не должен ломать запуск
            logger.warning("Миграция ITSM не выполнена: %s", exc)
            itsm_database = database

        services = AppServices(
            database,
            user=current_user,
            lenient_codes=config.lenient_codes,
            table_limit=config.table_limit,
            config=config,
            role=role,
            itsm_database=itsm_database,
        )

        splash.set_step(55, "Загрузка разделов…")
        logger.info("Создаю главное окно")
        splash.set_step(80, "Создание окна…")
        window = MainWindow(services, config)
        # Сначала показываем готовое главное окно, затем закрываем окно
        # запуска: между ними нет пустого промежутка и мелькания.
        window.show()
        QApplication.processEvents()
        splash.finish()
        logger.info("Окно открыто: %s", config.db_path)
        # Напоминания о сроках — после открытия окна: диалог не задерживает
        # запуск и не мешает, если сроков нет.
        QTimer.singleShot(900, window.show_reminders)
        # Копия базы с вложениями и выгрузка журнала: раз в сутки.
        QTimer.singleShot(2500, lambda: run_daily_tasks(services))

        # Фоновый таймер выгрузки журнала (не чаще security.audit_export_hours).
        audit_timer = QTimer()
        audit_timer.setInterval(60 * 60 * 1000)
        audit_timer.timeout.connect(
            lambda: _run_audit_export_timer(services)
        )
        audit_timer.start()

        exit_code = app.exec_()
        database.close()
        logger.info("Завершение работы, код %s", exit_code)
    except Exception as exc:  # noqa: BLE001 - показываем причину, а не молчим
        logger.exception("Ошибка запуска приложения: %s", exc)
        if splash is not None:
            try:
                splash.close()
            except Exception:  # noqa: BLE001 - окно запуска могло закрыться
                pass
        show_startup_error(exc)
        exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
