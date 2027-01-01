# Живая проверка PostgreSQL, MSSQL и Oracle (ветка 3.26.2)

Дата проверки PostgreSQL и MSSQL: 30.12.2026. Дата проверки Oracle:
01.01.2027. Проверялась версия 3.26.2 (схема v39) из ветки
`fix/external-db-live-3.26.2`, Oracle — в ветке `fix/oracle-live-3.26.2`.
Рабочий профиль, служба CMDBWeb (порт 8000), сертификаты и рабочие базы не
затрагивались: использовались временный профиль (`CMDB_DATA_DIR`), тестовые
базы и порт веба 8100.

## Стенд

| Контейнер | Образ | Адрес и порт | База и пользователь |
| --- | --- | --- | --- |
| `cmdb-live-pg` | `postgres:16` | `127.0.0.1:55432` | `cmdb_live`, `cmdb` |
| `cmdb-live-mssql` | `mcr.microsoft.com/mssql/server:2022-latest` | `127.0.0.1:51433` | `cmdb_live`, `sa` |
| `cmdb-live-oracle` | `gvenzl/oracle-free:23-slim` | `127.0.0.1:51521` | служба `FREEPDB1`, `cmdb` |

Драйверы: `psycopg2-binary 2.9.13`, `pyodbc 5.5.0` + ODBC Driver 18 for SQL
Server (64-bit), `oracledb 26.2.0` (тонкий режим, без клиента Oracle).
Серверы и веб поднимались на временных данных, повторно пересоздавались
скриптами живой проверки.

## Что проверено

На обеих СУБД (PostgreSQL 16 и SQL Server 2022) пройдено:

1. **Подключение**: `config.json` (`engine`, `host`, `port`, `name`, `user`,
   пароль через `password_ref: env:CMDB_DB_PASSWORD`), прямая строка DSN,
   веб-страница «Настройки → База данных» (сохранение формы, пароль остаётся
   ссылкой на переменную окружения).
2. **Схема и миграции**: создание с нуля через `ensure_database`, повторный
   запуск (`ensure_database` дважды), версия схемы 39.
3. **Основные операции**: пользователи и роли, вход и блокировка,
   справочники значений и статусы, модели, техника (создание, правка,
   удаление), рабочие места и связи, аудит, поиск, импорт XLSX и CSV,
   отчёты (все 10), массовые операции и массовая правка, согласованность.
4. **ИТСМ**: создание заявки (HD/INC), комментарий, смена статуса, возврат в
   работу, вложения, SLA-поля, счётчики номеров.
5. **Веб и портал** (uvicorn на `127.0.0.1:8100`, временный профиль):
   `/health` (аноним и админ), вход, 20 основных страниц (реестр, отчёты,
   журнал, настройки, учётные записи, статусы, справочники, ИТСМ, портал,
   сервер), создание техники через форму, заявка через `/api/tickets`,
   портал заявителя (`/portal`, `/portal/tickets`, `/api/portal/tickets`),
   запрет реестра и настроек для роли «Заявитель», запрет прав для
   `viewer` (страницы и запись), CSRF и чужой Origin, анонимная запись.
6. **Негативные сценарии**: неверный пароль БД, недоступный порт, неверный
   пароль веб-входа, ошибка прав, SQL-инъекция в поиске (`' OR 1=1 --`,
   `%`).
7. **SQL-диалект**: `LIMIT/OFFSET`, `LIKE`/`ILIKE` с кириллицей,
   `GROUP_CONCAT`/`STRING_AGG`, автоинкремент (`IDENTITY`),
   `ON CONFLICT`/`ON DUPLICATE`, транзакции и откат, подзапросы с
   псевдонимами, `GROUP BY`.

## Найденные и исправленные ошибки

| № | Где | Что было | Воспроизведение | Исправление |
| --- | --- | --- | --- | --- |
| 1 | `db/dialect.py` | `DEFAULT (datetime('now'))` в DDL не переводился | Создание схемы: PG `function datetime(unknown) does not exist`, MSSQL `'datetime' is not a recognized built-in function name (195)` | Замена `datetime('now')` на `timestamp_now()` до разбора колонок |
| 2 | `db/schema_full.sql` | Схема была v37 вместо v39, без TOTP-полей `app_users` | Вход: PG `column "totp_enabled" does not exist`, MSSQL `Invalid column name 'totp_enabled'` | Схема перегенерирована `tools/make_external_schema.py` |
| 3 | `tools/make_external_schema.py` | Seed вставлял `status_id`/`type_id` явно при `IDENTITY` | Добавление статуса: PG `duplicate key ... statuses_pkey`, MSSQL тот же конфликт | Автоинкрементные колонки исключены из seed, схема перегенерирована |
| 4 | `services/search_service.py` | Псевдоним `devices` в `WHERE` подзапроса | Поиск по рабочим местам: PG `column "devices" does not exist`, MSSQL `Invalid column name 'devices'` | Запрос через производную таблицу `AS w_all` |
| 5 | `services/report_service.py` | `GROUP BY 1` и неполный `GROUP BY u.login` | Отчёты: MSSQL `Each GROUP BY expression must contain at least one column`, PG ошибка группировки | Группировка по выражениям и полному набору колонок |
| 6 | `services/consistency_service.py` | Склейка числовых id без `CAST` | Проверка согласованности: MSSQL `Conversion failed when converting the varchar value ' / ' to data type int (245)` | `CAST(... AS TEXT)` для id и ключей |
| 7 | `services/itsm_service.py` | `PRAGMA table_info` для проверки колонок | Создание/правка заявки: PG `current transaction is aborted` | `db.introspect.table_columns` |
| 8 | `services/itsm_service.py` | `created_by` попадал в `INSERT` дважды | Создание заявки: PG `column "created_by" specified more than once` | `created_by` исключён из общего списка колонок |
| 9 | `services/itsm_service.py` | `ON CONFLICT ... DO UPDATE` в `add_member` и `_next_number` | Участник группы и номер заявки: MSSQL `Incorrect syntax near the keyword 'ON'` | Портативный upsert: `UPDATE`, при 0 строк — `INSERT` |
| 10 | `services/itsm_service.py` | Повторный `CREATE TABLE IF NOT EXISTS` статистики | Заявка пропадала: MSSQL ошибка 2714 делала транзакцию неоткатываемой | Проверка `table_exists` перед `CREATE`, `PRIMARY KEY` отдельной строкой |
| 11 | `repositories/statuses.py` | Подзапрос `COUNT(*) FROM (SELECT ... UNION ALL ...)` без псевдонима | Удаление статуса/проверка использования: MSSQL `Incorrect syntax near ')'` | Псевдоним `AS status_usage` |
| 12 | `web/main.py` | `state.db_path` для внешней СУБД был строкой-целью, а не путём; веб пытался мигрировать `itsm.db` из внешней базы | Веб: падение `current_account` (`db_path.name`), `/health` (`db_path.parent`), ошибка миграции ITSM | `db_path` всегда путь локального профиля, внешняя цель — в `db_target`; для внешней СУБД таблицы ИТСМ в той же базе, отдельный `itsm.db` не создаётся |

Новых зависимостей и изменений CI нет. Архитектура не переписывалась.

## Проверка Oracle (01.01.2027)

Стенд: `gvenzl/oracle-free:23-slim`, служба `FREEPDB1` на
`127.0.0.1:51521`, пользователь `cmdb`, драйвер `oracledb 26.2.0` в тонком
режиме. Временный профиль `CMDB_DATA_DIR`, порт веба 8100.

Пройдено 25 проверок ядра и 16 проверок веба/портала:
подключение по параметрам, `config.json` (`password_ref: env:CMDB_DB_PASSWORD`)
и DSN; создание схемы с нуля и повторный запуск (v39, 73 таблицы,
35 представлений); учётные записи, вход и блокировка; справочники значений и
статусы; подразделения, кабинеты, модели; пользователи, РМ, техника, связи и
SCD2; поиск (техника, ФИО, рабочие места, кириллица); SQL-инъекции; журнал
действий; все 10 отчётов; импорт CSV и XLSX; массовые операции (правка и
bulk); согласованность; ИТСМ (заявки, комментарии, статусы, SLA-пауза,
правила SLA, участники); вложения; SQL-диалект (LIMIT → FETCH FIRST,
LISTAGG, LIKE с кириллицей, откат транзакции); автоинкремент IDENTITY;
веб и портал (20 страниц, форма техники, `/api/tickets`, портал заявителя,
роли admin/editor/viewer/requester, CSRF и чужой Origin, `/health`).

Найденные и исправленные ошибки Oracle:

| № | Где | Что было | Воспроизведение | Исправление |
| --- | --- | --- | --- | --- |
| 1 | `db/dialect.py` | `NOT NULL DEFAULT ...` не принимается Oracle | Создание схемы: `ORA-03076: unexpected item DEFAULT` | `oracle_default_before_not_null`: `DEFAULT ... NOT NULL` |
| 2 | `db/dialect.py` | Колонки `comment` и `size` — зарезервированные слова Oracle | Создание схемы/запросы: `ORA-03050: invalid identifier` | `OracleDialect.reserved_columns` и `quote_columns`: `"comment"`, `"size"` в DDL и запросах |
| 3 | `db/dialect.py` | `AS` перед псевдонимом подзапроса/таблицы | Поиск по РМ: `ORA-03048: SQL reserved word 'AS'` | Удаление `AS` после `)` в runtime SQL Oracle |
| 4 | `db/dialect.py` | `"app_users"` в кавычках создавалась в нижнем регистре | Представление `tickets`: `ORA-00942: table APP_USERS does not exist` | В Oracle DDL имя таблицы без кавычек |
| 5 | `db/external.py` | `RETURNING ... INTO` при многострочном `INSERT` (seed) | Создание схемы: `ORA-63809` | `_is_multi_row_insert`: `RETURNING` только для однострочных вставок |
| 6 | `db/external.py` | `out_var.get_value()` в oracledb 26 отсутствует | `lastrowid = None` при INSERT, падение сервисов | `getvalue()` с запасным `get_value()` |
| 7 | `db/external.py` | Имена колонок Oracle в верхнем регистре, `dict(row)` давал ключи `CODE`… | `KeyError: 'code'` в справочниках, входе, ИТСМ, вложениях | Приведение имён колонок к нижнему регистру в `ExternalCursor` |
| 8 | `db/external.py` | `list_tables`/`list_views`/`schema_objects` в верхнем регистре | Проверка схемы: «отсутствуют объекты» | Имена объектов приводятся к нижнему регистру |
| 9 | `db/dialect.py` | `ORA-00942` считалась ошибкой «уже существует» | Ошибки создания представлений молча пропускались | `ORA-00942` убрана из `is_exists_error` |
| 10 | `db/schema_docs.py` | Пустая строка в `column_name` (PK) в Oracle — `NULL` | `ORA-01400: cannot insert NULL into SCHEMA_DOCS.COLUMN_NAME` | Для Oracle пустое имя колонки хранится как пробел |
| 11 | `tools/make_external_schema.py` | В `schema_full.sql` не было начальных SLA, типов связей КЕ и шаблонов портала | Создание заявки: «Нет действующего правила SLA» | В сид добавлены `sla_rules`, `ci_relation_types`, `service_catalog_items`; сид построчный |
| 12 | `services/itsm_service.py` | `user_stats_list` читал таблицу `people` (есть только в отдельном `itsm.db`) | Веб `/itsm/user-stats`: `ORA-00942: table PEOPLE does not exist` | При отсутствии `people` читается представление `users` |

Новых зависимостей и изменений CI нет. Архитектура не переписывалась.

## Ограничения и что осталось

* **Oracle** проверен вживую на Oracle Free 23 (контейнер
  `gvenzl/oracle-free:23-slim`, служба `FREEPDB1`). Для Oracle 12c–19c
  отдельно не проверялся.
* **Импорт `.xls`**: старый формат не читается — импортёр явно отвечает
  «Старый формат .xls не поддержан. Сохраните файл как .xlsx, .ods или
  CSV.». Поддержаны `.xlsx`, `.xlsm`, `.ods`, `.csv`, `.txt`. Живой импорт
  XLSX и CSV на внешних СУБД пройден.
* **Вложения** хранятся в файловой папке профиля, не в СУБД: при переносе на
  внешнюю СУБД папку `attachments/` нужно перенести отдельно.
* **Резервное копирование** для внешних СУБД — средствами самой СУБД
  (`pg_dump`, `BACKUP DATABASE`); встроенная копия файла для них не
  применяется.
* **MSSQL и pytest**: под pytest 9 соединение через ODBC Driver 18 в том же
  процессе может давать `The driver did not supply an error!`. В обычном
  процессе (программа, веб, живые скрипты) и через драйвер `SQL Server`
  подключение работает. В `tests/test_external_live.py` добавлена
  необязательная переменная `CMDB_TEST_MSSQL_DRIVER`.
* Предупреждение при запуске с внешним движком по-прежнему просит сначала
  проверить копию базы: это поведение оставлено без изменений.
* `tests/test_web_local_http.py::test_start_local_without_cert_on_local_host`
  для `127.0.0.1` и `localhost` падает в этом окружении, потому что порт
  8000 занят рабочей службой CMDBWeb; к правкам ветки это не относится.

## Результаты проверок

| Проверка | PostgreSQL 16 | SQL Server 2022 | Oracle Free 23 |
| --- | --- | --- | --- |
| Живой прогон ядра | 32 PASS / 0 FAIL | 32 PASS / 0 FAIL | 25 PASS / 0 FAIL |
| Живой прогон веба и портала | 14 PASS / 0 FAIL | 14 PASS / 0 FAIL | 16 PASS / 0 FAIL |
| `tests/test_external_live.py` | 2 PASS | 1 PASS (с `CMDB_TEST_MSSQL_DRIVER="SQL Server"`) | 1 PASS (с `CMDB_TEST_ORACLE_*`) |

`pytest` по затронутым тестам: `tests/test_external_db_fixes_3_26_2.py`,
`tests/test_dialects.py`, `tests/test_statuses.py`, `tests/test_importer.py`,
`tests/test_no_sql_concat.py`, `tests/test_pr5_postgres_docs.py` — 54 PASS.
Дополнительно `test_web.py`, `test_web_local_http.py` (кроме занятого порта
8000), `test_web_itsm_split.py`, `test_itsm_return_3_26_1.py`,
`test_schema.py`, `test_mass_ops.py` (Qt — пропуск без графического сеанса).
