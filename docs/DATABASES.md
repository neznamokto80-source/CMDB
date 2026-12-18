# Внешние СУБД: PostgreSQL, MSSQL, Oracle

CMDB работает с SQLite (по умолчанию) и с внешними СУБД: PostgreSQL,
Microsoft SQL Server (MSSQL) и Oracle. Программа и веб-версия используют
одну и ту же базу: движок и параметры подключения задаются в `config.json`.

## 1. Настройка

В разделе `database` файла `config.json`:

```json
"database": {
  "engine": "postgresql",
  "host": "db.local",
  "port": 5432,
  "name": "cmdb",
  "user": "cmdb",
  "password": "",
  "driver": "",
  "dsn": "",
  "sslmode": "require",
  "options": ""
}
```

* `engine` — `sqlite` (по умолчанию), `postgresql`, `mssql` или `oracle`.
  Синонимы: `postgres`, `pg`, `sqlserver`, `sql server`, `oracledb`.
* `host`, `port`, `name`, `user`, `password` — параметры подключения.
  Для Oracle `name` — имя службы (например, `ORCL`), порт по умолчанию 1521.
  Для PostgreSQL порт по умолчанию 5432, для MSSQL — 1433.
* `dsn` — готовая строка подключения; если задана, перекрывает поля выше.
* `driver` — ODBC-драйвер для MSSQL. Пусто — программа сама выберет
  «ODBC Driver 18/17 for SQL Server» из установленных.
* `sslmode` — режим TLS для PostgreSQL (`disable`, `require`, `verify-full`…).
* `options` — дополнительные параметры строки подключения MSSQL.
* Пароль лучше не хранить в файле, а задать переменной окружения
  `CMDB_DB_PASSWORD` — она важнее значения из `config.json`.
* `path` при внешней СУБД остаётся локальным каталогом данных: там лежат
  вложения и архивы выгрузок.

Для SQLite остаются прежние настройки (`path`, `journal_mode`, `timeout`,
`retries`, `network_mode`, `serialize_writes`, копии).

## 2. Драйверы

Драйвер нужен только для выбранного движка:

| Движок | Пакет | Примечание |
| --- | --- | --- |
| PostgreSQL | `psycopg2-binary` (или `psycopg`) | входит в `requirements.txt` |
| MSSQL | `pyodbc` | нужен установленный ODBC Driver for SQL Server |
| Oracle | `oracledb` | тонкий режим, клиент Oracle не обязателен |

Если драйвера нет, программа покажет понятную ошибку с подсказкой, что
установить. Для SQLite драйверы внешних СУБД не требуются.

В готовой сборке `CMDB.exe` встроен только драйвер PostgreSQL. Для MSSQL и
Oracle запускайте программу из исходников (`pip install -r requirements.txt`,
затем `python run_gui.py`) или установите соответствующий драйвер в
окружение Python — в `CMDB.exe` пакеты `pyodbc` и `oracledb` не включены
из-за ограничения размера файла релиза.

## 3. Первый запуск и схема

При первом подключении к пустой внешней базе CMDB сама создаёт полную
схему (версия 25): таблицы, индексы, представления и начальные записи
справочников. Схема хранится в `db/schema_full.sql` и переводится в
диалект выбранной СУБД (`db/dialect.py`):

* автоинкремент → `IDENTITY` / `GENERATED … AS IDENTITY`;
* частичные уникальные индексы `WHERE valid_to IS NULL` → для Oracle
  функциональный индекс по `CASE WHEN valid_to IS NULL THEN … END`;
* представления → `CREATE OR REPLACE VIEW` / `CREATE OR ALTER VIEW`;
* `IFNULL`, `cf()`, `GROUP_CONCAT`, `LIMIT`, `LIKE`, `||`, `COLLATE NOCASE`
  и заполнители `?` переводятся в синтаксис СУБД.

Права пользователя БД: создание таблиц, индексов, представлений, чтение и
запись данных.

**Важно:** автоматические миграции старых версий схемы выполняются только
для SQLite. Внешняя база должна иметь схему версии 25; для старой внешней
базы программа предупредит в журнале. Резервные копии файла и архивы
(`BackupService`) доступны только для SQLite — для внешней СУБД используйте
штатное резервное копирование (pg_dump, BACKUP DATABASE, RMAN).

В PostgreSQL ID новой записи возвращается запросом `INSERT … RETURNING`
(колонка IDENTITY или `nextval`), поэтому `lastrowid` заполняется сразу после
вставки; для MSSQL и Oracle работают прежние механизмы (`SCOPE_IDENTITY`,
`RETURNING … INTO`).

## 4. Веб-версия и CLI

* Веб-сервер читает движок из `config.json`. Переменная `CMDB_WEB_DB`
  (и явный путь) по-прежнему означает SQLite.
* При запуске веб-сервера из программы для внешней СУБД `CMDB_WEB_DB`
  не задаётся: сервер сам берёт `engine` и параметры из `config.json`.
* CLI (`main_cli.py`) использует те же настройки: `init-db`, `demo`,
  `stats`, `check`, `export`, `unlock`.

## 5. Ограничения

* Проверка выполнена тестами диалектов и обёртки соединения; для реальных
  серверов PostgreSQL/MSSQL/Oracle нужна проверка на вашей инфраструктуре.
* В Oracle пустая строка равна `NULL`: колонки со значением по умолчанию
  `''` создаются без `NOT NULL`, а сравнения с `''` переводятся в
  `IS NULL` / `IS NOT NULL`. Часть запросов поиска по пустым полям может
  вести себя иначе, чем в SQLite.
* Триггеры SQLite, запрещающие правку журналов входа, во внешних СУБД не
  создаются: ограничение обеспечивает код приложения.
* Для MSSQL нужна версия 2016 SP1 и новее (`CREATE OR ALTER VIEW`,
  `STRING_AGG` — SQL Server 2017+). Для Oracle — 12c и новее
  (`IDENTITY`, `FETCH FIRST`).
