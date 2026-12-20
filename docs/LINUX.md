# CMDB на Linux

CMDB можно запускать на Linux как desktop-приложение через PyQt5.
Веб-версия, Windows-версия и Android-сканер при этом не меняются.

## Установка

```bash
bash linux/install.sh
```

Скрипт определяет пакетный менеджер (apt для Ubuntu/Debian/Astra,
dnf для РЕД ОС/Альт/Fedora), ставит Python 3, venv, pip и библиотеки
для PyQt5, создаёт `.venv` и ставит зависимости из
`requirements-linux.txt`. Также устанавливается ярлык в меню приложений.

## Запуск

```bash
bash linux/run.sh
```

## Что недоступно на Linux

- Служба Windows с автозапуском.
- Запуск сервера на другом компьютере через WMI.
- Автозапуск через реестр Windows.
- Проверка вложений антивирусом Windows.
- Сборка EXE.