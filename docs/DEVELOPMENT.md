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
python -m compileall -q .
python -m pytest -q
python -u tools/smoke_gui.py
python build_exe.py --gui
```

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
