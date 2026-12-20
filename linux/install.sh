#!/usr/bin/env bash
# Установка CMDB на Linux (рабочий стол).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "=== Установка CMDB на Linux ==="
echo "Каталог проекта: $ROOT"

if [ "$(id -u)" -eq 0 ]; then
    echo "Запускайте скрипт от обычного пользователя, не от root."
    echo "Для установки пакетов будет использован sudo."
    exit 1
fi

if ! command -v sudo >/dev/null 2>&1; then
    echo "Не найден sudo. Установите пакеты вручную и повторите."
    exit 1
fi

# Определяем пакетный менеджер.
if command -v apt-get >/dev/null 2>&1; then
    PKG_MANAGER="apt"
elif command -v dnf >/dev/null 2>&1; then
    PKG_MANAGER="dnf"
else
    echo "Не найден поддерживаемый пакетный менеджер (apt или dnf)."
    exit 1
fi

echo "Пакетный менеджер: $PKG_MANAGER"

install_apt() {
    sudo apt-get update
    sudo apt-get install -y \
        python3 python3-venv python3-pip \
        libxcb-xinerama0 libxkbcommon-x11-0 libegl1 \
        fonts-dejavu-core
}

install_dnf() {
    sudo dnf install -y \
        python3 python3-pip \
        libxcb libxkbcommon libEGL mesa-libGL \
        dejavu-sans-fonts dejavu-sans-mono-fonts
    # python3-venv входит в python3 на Fedora/RED ОС.
}

if [ "$PKG_MANAGER" = "apt" ]; then
    install_apt
else
    install_dnf
fi

# Проверяем Python и venv.
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 не установлен."
    exit 1
fi
if ! python3 -m venv --help >/dev/null 2>&1; then
    echo "Модуль venv недоступен. Установите python3-venv."
    exit 1
fi

# Создаём виртуальное окружение.
if [ ! -x "$ROOT/.venv/bin/python" ]; then
    echo "Создаю виртуальное окружение .venv..."
    python3 -m venv "$ROOT/.venv"
else
    echo "Виртуальное окружение .venv уже есть."
fi

echo "Обновляю pip..."
"$ROOT/.venv/bin/python" -m pip install --upgrade pip

echo "Устанавливаю зависимости из requirements-linux.txt..."
"$ROOT/.venv/bin/python" -m pip install -r "$ROOT/requirements-linux.txt"

# Устанавливаем значок и ярлык в меню приложений.
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
APP_DIR="$HOME/.local/share/applications"
mkdir -p "$ICON_DIR" "$APP_DIR"

if [ -f "$ROOT/assets/icons/light/monitor.png" ]; then
    install -Dm644 "$ROOT/assets/icons/light/monitor.png" \
        "$ICON_DIR/cmdb.png"
fi

DESKTOP_FILE="$APP_DIR/cmdb.desktop"
sed "s#__PROJECT_ROOT__#$ROOT#g" "$ROOT/linux/cmdb-linux.desktop" > "$DESKTOP_FILE"
chmod +x "$DESKTOP_FILE"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" || true
fi

# Проверяем, что всё встало.
echo "Проверяю импорт библиотек..."
"$ROOT/.venv/bin/python" - <<'PY'
import PyQt5
import cryptography
import openpyxl
import segno
import fastapi
import uvicorn
print("PyQt5, cryptography, openpyxl, segno, fastapi, uvicorn: OK")
PY

echo "=== Установка завершена ==="
echo "Запуск: $ROOT/linux/run.sh"
echo "Или из меню приложений: CMDB"