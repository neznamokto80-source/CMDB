# Руководство разработчика

## Карта модулей

| Каталог | Назначение |
| --- | --- |
| `main.py`, `run_gui.py`, `main_cli.py` | точки входа |
| `db/` | подключение, схема, миграции, представления |
| `repositories/` | SQL к версионным таблицам, SCD2 |
| `services/` | бизнес-правила, поиск, проверки |
| `ui/tabs/` | разделы главного окна |
| `ui/dialogs/` | формы, карточка, справка, смена БД |
| `ui/models/` | модели таблиц для QTableView |
| `ui/widgets/` | общие виджеты: вкладки, поиск, статус-бар |
| `utils/` | валидаторы, поля, конфиг, логи, экспорт, демо-данные |
| `tests/` | pytest |
| `tools/` | тестовая БД, снимки, иконка |
| `docs/` | документация |

Поток данных: вкладка → сервис → репозиторий → SQLite. UI не пишет SQL.

## Добавить сущность

1. Таблица в `db/schema.sql`, представления в `db/schema_views.sql`,
   шаг миграции в `db/migrations/__init__.py`.
2. Поля и подписи — `utils/fields.py` (`FIELDS`, `ENTITY_LABELS`, ключи).
3. Валидаторы — `utils/validators.py`.
4. Репозиторий — `repositories/<имя>.py` на базе `VersionedRepository`.
5. Сервис — `services/<имя>_service.py`.
6. Подключить в `services/__init__.py` (`AppServices`).
7. Модель таблицы — `ui/models`, вкладка — `ui/tabs`.
8. Запись в боковом меню `ui/main_window.py`.
9. Тесты — `tests/test_<имя>.py`.

## Правила кода

* Python 3, PyQt5, только `sqlite3`.
* Только параметризованные запросы; имена таблиц — из констант.
* Комментарии и тексты интерфейса — на русском.
* Без заглушек и «TODO» в рабочем коде.
* UI не содержит бизнес-логики и SQL.
* Даты — `utils/timeutil.py`; локальное время только для показа.

## Проверки перед сдачей

```bash
python -m pip install -r requirements-dev.txt   # ruff, bandit, pip-audit, coverage
python -m ruff check .
python -m bandit -q -c pyproject.toml -r db services repositories utils web tools main.py main_cli.py
python -m pip_audit -r requirements.txt -s osv
python -m compileall -q .
python -m pytest -q
python -u tools/smoke_gui.py
python build_exe.py --gui
```

Версии зависимостей для CI закреплены в `constraints.txt`:
`python -m pip install -r requirements.txt -c constraints.txt`.

## CI и релизы

* `tests.yml` — на push в main и на pull request: ruff, bandit, pip-audit,
  pytest с покрытием (без порога, отчёт в логе).
* `build.yml` — на тег `v*`: тесты, сборка EXE, проверка `MZ`, затем
  `tools/publish_release.py`: загрузка, сверка SHA-256 и `MZ`/`PE`, удаление
  самых старых релизов свыше пяти (правило из `AGENTS.md`).
* `ui/` пока исключён из ruff в `pyproject.toml`: там идут активные правки.
* Аудит `pip-audit` ходит в OSV; при недоступности сети шаг упадёт — это
  повод повторить запуск, а не отключать проверку.

Смоук делает снимки в `%TEMP%\cmdb_shots`: главное окно, карточка, справка.

## Сборка EXE

```bash
python build_exe.py --gui     # один файл dist/CMDB.exe
python build_exe.py --dir     # папка с файлами
python build_exe.py --clean   # очистка
```

Обязательны `--collect-binaries PyQt5` и `--collect-data PyQt5`, иначе
`--onefile` не запускается. Имя EXE без версии.

## Checklist выпуска

1. Версия в `gui/version.py`.
2. Запись в `ChangeLog.md`.
3. `compileall`, `pytest`, `smoke`.
4. Сборка EXE.
5. Запуск EXE на копии старой БД (проверка миграции).
6. Коммит и пуш.
7. Релиз на GitHub с файлом `CMDB.exe`.

## Тесты

* `tests/test_schema.py` — схема, представления.
* `tests/test_migration_v1.py` — обновление старой БД, прерванная миграция.
* `tests/test_scd2.py` — версии, интервалы, журнал.
* `tests/test_service.py`, `test_v2.py` — связи, пользователи, выдача.
* `tests/test_validators.py` — правила полей.
* `tests/test_testdb.py` — тестовая БД.
* `tests/test_ui.py` — UI-тесты (нужен `pytest-qt`).
* `tests/test_migration_v17.py` — миграция безопасности, копии базы.
* `tests/test_password_policy.py` — правила пароля, повтор, хеш.
* `tests/test_login_lockout.py` — блокировка и разблокировка.
* `tests/test_web_sessions.py` — сеансы, сроки, отзыв, ключ подписи.
* `tests/test_web_csrf.py` — номер формы и Origin.
* `tests/test_security_headers.py` — заголовки и CSP.
* `tests/test_attachments_security.py` — содержимое, размер, скачивание.
* `tests/test_access_matrix.py` — роль × объект × действие.
* `tests/test_no_sql_concat.py` — SQL не собирается из данных.
* `tests/test_backup_service.py` — архив копий, сумма, шифрование, хранение.
* `tests/test_audit_export.py` — JSON Lines и цепочка хешей.
* `tests/test_antivirus.py` — проверка вложений антивирусом.
* `tests/test_attachments_quota.py` — квота папки и `/health`.
* `tests/test_folder_permissions.py` — права папок при старте.
