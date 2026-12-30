# CMDB на Linux (рабочий стол)

Программа работает как обычное desktop-приложение на Linux. Веб-версия
и Windows-версия не меняются.

## Способ 1. Astra Linux или закрытая сеть

Без интернета и без pip, из системных пакетов:

```bash
cd /путь/к/CMDB
bash linux/install.sh --system
```

На Astra Linux 1.8.6 режим включается автоматически. Ставятся пакеты
`python3-pyqt5`, `python3-cryptography`, `python3-openpyxl`,
`python3-segno`, `python3-fastapi`, `python3-uvicorn` и библиотеки
PyQt5 (`libgl1`, `libxcb-xinerama0` и другие). В этом режиме `.venv`
не создаётся, поэтому запускайте `linux/cmdb-launch.sh`.

## Способ 2. Обычный Linux с интернетом

```bash
cd /путь/к/CMDB
bash linux/install.sh
```

Скрипт сам определяет пакетный менеджер (apt или dnf), ставит Python 3,
venv, pip и библиотеки для PyQt5, создаёт `.venv` в корне проекта и
ставит зависимости из `requirements-linux.txt`.

## Запуск

После системной установки (`--system`) или из меню приложений:

```bash
bash linux/cmdb-launch.sh
```

Скрипт сам выбирает `.venv` или системный Python 3 с PyQt5.

После обычной установки с `.venv` можно запускать и его:

```bash
bash linux/run.sh
```

Или выберите «CMDB» в меню приложений. Ярлык использует
`linux/cmdb-launch.sh`.

## Что работает

- Основной интерфейс и база данных (SQLite, PostgreSQL, Oracle).
- Экспорт и импорт, отчёты, вложения, акты приёма-передачи.
- Веб-версия на этом компьютере и на другом компьютере (через HTTP/HTTPS).

## Что недоступно на Linux

- Служба Windows с автозапуском.
- Запуск сервера на другом компьютере через WMI (Windows).
- Автозапуск через реестр Windows.
- Проверка вложений антивирусом Windows (статус «не проверен»).
- Сборка EXE (только для Windows).