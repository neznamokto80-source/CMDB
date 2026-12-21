"""
Стартовые проверки с диалогами.

Порядок: драйвер sqlite3 → файл БД (нет/повреждён) → создание схемы →
проверка объектов схемы → резервная копия. Ошибки не «глотаются»: окно
предлагает открыть лог, выбрать другой путь или выйти.
"""
from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from PyQt5.QtCore import QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QFileDialog, QMessageBox

from db.connection import (Database, ensure_database, file_state, verify_schema,
                           app_version_newer, stored_app_version)
from utils import secrets_store
from utils.config import AppConfig
from utils.errors import DatabaseError
from utils.logging import log_file_path

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5


def open_log(parent=None) -> None:
    """Открывает текущий файл журнала системным просмотрщиком."""
    path = log_file_path()
    if path and Path(path).exists():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
    elif parent is not None:
        QMessageBox.information(parent, "Журнал", "Файл журнала ещё не создан.")


def choose_db_path(cfg: AppConfig, parent=None) -> bool:
    """Диалог выбора БД и настроек подключения; сохраняет config.json."""
    from PyQt5.QtWidgets import QDialog
    from ui.dialogs.database_dialog import DatabaseDialog
    dialog = DatabaseDialog(cfg, parent)
    if dialog.exec_() != QDialog.Accepted:
        return False
    logger.info("Выбрана новая БД: %s", cfg.db_target)
    return True


def ask_create_database(path: Path, parent=None) -> bool:
    """«БД не найдена. Создать новую?» — Да/Нет/Указать другой путь."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle("База данных не найдена")
    box.setText(f"Файл базы данных не найден:\n{path}")
    box.setInformativeText("Создать новую базу с полной схемой?")
    yes = box.addButton("Создать", QMessageBox.AcceptRole)
    choose = box.addButton("Указать другой путь", QMessageBox.ActionRole)
    box.addButton("Выход", QMessageBox.RejectRole)
    box.setDefaultButton(yes)
    box.exec_()

    clicked = box.clickedButton()
    if clicked is yes:
        return True
    if clicked is choose:
        raise _ChooseAnother()
    raise _UserExit()


class _ChooseAnother(Exception):
    """Пользователь хочет указать другой файл БД."""


class _UserExit(Exception):
    """Пользователь отказался продолжать работу."""


def show_db_error(title: str, text: str, cfg: AppConfig, parent=None) -> str:
    """Критическая ошибка БД: Открыть лог / Другой путь / Выход."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Critical)
    box.setWindowTitle(title)
    box.setText(text)
    box.setInformativeText(f"База данных: {cfg.db_target}\nЖурнал: {log_file_path()}")
    log_button = box.addButton("Открыть лог", QMessageBox.ActionRole)
    path_button = box.addButton("Настроить базу данных…", QMessageBox.ActionRole)
    exit_button = box.addButton("Выход", QMessageBox.RejectRole)
    box.setDefaultButton(exit_button)
    box.exec_()

    clicked = box.clickedButton()
    if clicked is log_button:
        return "log"
    if clicked is path_button:
        return "path"
    return "exit"


def ask_move_plaintext_password(cfg: AppConfig, parent=None) -> bool:
    """Предупреждает об открытом пароле БД и предлагает перенести его.

    Возвращает True, если пароль перенесён в хранилище.
    """
    section = cfg.section("database")
    if not secrets_store.has_plaintext(section):
        return False
    password = str(section.get("password") or "")
    secrets_store.log_plaintext_warning(cfg, logger)
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle("Пароль базы данных")
    box.setText(secrets_store.PLAINTEXT_WARNING)
    box.setInformativeText(
        "Перенести пароль в защищённое хранилище и убрать его из config.json?"
    )
    move = box.addButton("Перенести в хранилище", QMessageBox.AcceptRole)
    keep = box.addButton("Оставить", QMessageBox.RejectRole)
    box.setDefaultButton(move)
    box.exec_()
    if box.clickedButton() is not move:
        logger.warning("Пароль СУБД оставлен в config.json открытым текстом")
        return False
    try:
        secrets_store.move_plaintext_password(cfg)
    except Exception as exc:  # noqa: BLE001 - показать причину без пароля
        text = secrets_store.sanitize(str(exc), [password])
        logger.error("Не удалось перенести пароль СУБД: %s", text)
        QMessageBox.warning(parent, "Пароль базы данных",
                            f"Не удалось перенести пароль:\n{text}")
        return False
    logger.info("Пароль СУБД перенесён в защищённое хранилище")
    return True


def prepare_database(cfg: AppConfig, parent=None) -> Database | None:
    """Проверяет и готовит БД, показывая диалоги при проблемах.

    Возвращает Database или None, если пользователь решил выйти.
    """
    logger.info("Подготовка БД: %s", cfg.db_target)
    # Внешняя СУБД: файла нет, схема создаётся в самой СУБД.
    # При ошибке можно открыть меню выбора БД и настроек подключения.
    while cfg.db_is_external:
        try:
            from db.external import connect_external
            from gui.version import APP_VERSION
            _conn = connect_external(cfg.db_engine, cfg.db_settings, cfg.timeout)
            _stored = stored_app_version(_conn)
            _conn.close()
            if app_version_newer(_stored, APP_VERSION):
                QMessageBox.critical(
                    parent,
                    "База новее программы",
                    "База данных записана более новой версией приложения.\n"
                    f"Версия базы: {_stored}, текущая: {APP_VERSION}.\n"
                    "Откройте её более новой версией программы."
                )
                return None
        except Exception:  # noqa: BLE001
            pass
        try:
            ensure_database(
                cfg.db_path,
                timeout=cfg.timeout,
                engine=cfg.db_engine,
                settings=cfg.db_settings,
            )
        except (DatabaseError, ValueError) as exc:
            logger.exception("Не удалось подготовить внешнюю БД %s", cfg.db_target)
            answer = show_db_error("Ошибка базы данных", str(exc), cfg, parent)
            if answer == "log":
                open_log(parent)
                continue
            if answer == "path" and choose_db_path(cfg, parent):
                continue
            return None
        database = Database(
            cfg.db_path,
            timeout=cfg.timeout,
            retries=cfg.retries,
            engine=cfg.db_engine,
            settings=cfg.db_settings,
        )
        missing = verify_schema(database.connection())
        if missing:
            logger.error("В схеме внешней БД %s не хватает объектов: %s",
                         cfg.db_target, missing)
            database.close()
            answer = show_db_error(
                "Схема неполная",
                "Не хватает объектов: " + ", ".join(missing),
                cfg,
                parent,
            )
            if answer == "log":
                open_log(parent)
                continue
            if answer == "path" and choose_db_path(cfg, parent):
                continue
            return None
        logger.info("БД готова к работе: %s", cfg.db_target)
        return database

    # 1. Драйвер sqlite3 (встроен в Python, но в урезанных сборках бывает нет).
    try:
        sqlite3.connect(":memory:").close()
    except sqlite3.Error as exc:  # pragma: no cover - экзотика
        QMessageBox.critical(
            parent,
            "Драйвер SQLite недоступен",
            f"Модуль sqlite3 не работает: {exc}\nПереустановите Python.",
        )
        return None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        path = cfg.db_path
        state = file_state(path)
        logger.info("Проверка БД (попытка %s/%s): %s, состояние %s",
                    attempt, MAX_ATTEMPTS, path, state)

        # 2. Файла нет — спрашиваем разрешение на создание.
        if state in ("missing", "empty"):
            try:
                if not ask_create_database(path, parent):
                    logger.warning("Пользователь отказался создавать БД: %s", path)
                    return None
            except _ChooseAnother:
                if not choose_db_path(cfg, parent):
                    return None
                continue
            except _UserExit:
                return None

        # 3. Повреждённый файл — не перезаписываем, предлагаем выбор.
        if state == "corrupt":
            answer = show_db_error(
                "Файл БД повреждён",
                "Файл не является базой SQLite или повреждён.\n"
                "Приложение не будет его изменять.",
                cfg,
                parent,
            )
            if answer == "log":
                open_log(parent)
                continue
            if answer == "path":
                if not choose_db_path(cfg, parent):
                    return None
                continue
            return None

        # 3.1. База от более новой версии приложения — не открываем.
        if state not in ("missing", "empty", "corrupt"):
            try:
                _conn = sqlite3.connect(str(path))
                _stored = stored_app_version(_conn)
                _conn.close()
                from gui.version import APP_VERSION
                if app_version_newer(_stored, APP_VERSION):
                    QMessageBox.critical(
                        parent,
                        "База новее программы",
                        "База данных записана более новой версией приложения.\n"
                        f"Версия базы: {_stored}, текущая: {APP_VERSION}.\n"
                        "Откройте её более новой версией программы."
                    )
                    return None
            except Exception:  # noqa: BLE001
                pass

        # 4. Создание/доводка схемы.
        try:
            created = ensure_database(path)
        except DatabaseError as exc:
            logger.exception("Не удалось подготовить БД %s", path)
            answer = show_db_error("Ошибка базы данных", str(exc), cfg, parent)
            if answer == "log":
                open_log(parent)
                continue
            if answer == "path":
                if not choose_db_path(cfg, parent):
                    return None
                continue
            return None

        database = Database(
            path,
            timeout=cfg.timeout,
            journal_mode=cfg.journal_mode,
            busy_timeout_ms=cfg.busy_timeout_ms,
            retries=cfg.retries,
            serialize_writes=cfg.serialize_writes,
        )

        # 5. Проверка объектов схемы после открытия.
        missing = verify_schema(database.connection())
        if missing:
            logger.error("В схеме БД %s не хватает объектов: %s", path, missing)
            database.close()
            answer = show_db_error(
                "Схема неполная",
                "Не хватает объектов: " + ", ".join(missing),
                cfg,
                parent,
            )
            if answer == "path" and choose_db_path(cfg, parent):
                continue
            return None

        # 6. Резервная копия существующей БД.
        if cfg.backup_on_start and not created:
            try:
                database.backup(cfg.db_path.parent / "backup", cfg.backup_keep)
            except Exception as exc:  # noqa: BLE001 - бэкап не должен мешать работе
                logger.warning("Резервная копия не создана: %s", exc, exc_info=True)

        logger.info("БД готова к работе: %s", path)
        return database

    QMessageBox.critical(
        parent, "Не удалось открыть БД", "Слишком много попыток. Смотрите журнал."
    )
    return None
