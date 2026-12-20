# CMDB на Linux

CMDB можно запускать на Linux как desktop-приложение через PyQt5.
Веб-версия, Windows-версия и Android-сканер при этом не меняются.

## Способ 1. Astra Linux или закрытая сеть (системные пакеты)

Установка без интернета и без pip, из пакетов Astra/Debian:

```bash
bash linux/install.sh --system
```

На Astra Linux 1.8.6 скрипт определяется автоматически по
`/etc/astra_version`. Устанавливаются системные пакеты `python3-pyqt5`,
`python3-cryptography`, `python3-openpyxl`, `python3-segno`,
`python3-fastapi`, `python3-uvicorn` и библиотеки PyQt5.

## Способ 2. Обычный Linux с интернетом (.venv и pip)

```bash
bash linux/install.sh
```

Скрипт создаёт `.venv` в корне проекта и ставит зависимости из
`requirements-linux.txt`.

## Запуск

```bash
bash linux/run.sh
```

Или выберите «CMDB» в меню приложений. Ярлык использует
`linux/cmdb-launch.sh`, который сам выбирает `.venv` или системный
Python 3.

## Что недоступно на Linux

- Служба Windows с автозапуском.
- Запуск сервера на другом компьютере через WMI.
- Автозапуск через реестр Windows.
- Проверка вложений антивирусом Windows.
- Сборка EXE.