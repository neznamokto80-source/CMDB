#!/usr/bin/env bash
# Установка CMDB на Linux (рабочий стол).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

MODE="auto"
if [ -f /etc/astra_version ]; then
    MODE="system"
fi

for arg in "$@"; do
    case "$arg" in
        --system) MODE="system" ;;
        --venv) MODE="venv" ;;
        --help|-h)
            echo "Использование: $0 [--system|--venv]"
            echo "  --system  установка из системных пакетов (Astra, без интернета)"
            echo "  --venv    установка в .venv через pip (нужен интернет)"
            exit 0
            ;;
        *)
            echo "Неизвестный аргумент: $arg"
            exit 1
            ;;
    esac
done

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

# Пакеты для apt: общий список.
APT_COMMON="libgl1 libxcb-xinerama0 libxkbcommon-x11-0 libegl1 fonts-dejavu-core"

install_apt_packages() {
    # $1 = список пакетов
    sudo apt-get install -y $1
}

verify_imports() {
    # $1 = python
    "$1" - <<'PY'
import PyQt5
import cryptography
import openpyxl
import segno
import fastapi
import uvicorn
print("PyQt5, cryptography, openpyxl, segno, fastapi, uvicorn: OK")
PY
}

# ------------------------------------------------------------------ #
#  Режим системных пакетов (Astra Linux, закрытая сеть)
# ------------------------------------------------------------------ #
if [ "$MODE" = "system" ]; then
    if ! command -v apt-get >/dev/null 2>&1; then
        echo "Режим --system требует apt (Debian/Astra)."
        exit 1
    fi

    echo "Режим: системные пакеты (Astra/закрытая сеть)."

    REQUIRED_PACKAGES="python3 python3-pyqt5 python3-cryptography python3-openpyxl python3-segno python3-fastapi python3-uvicorn libgl1 libxcb-xinerama0 libxkbcommon-x11-0 libegl1 fonts-dejavu-core"
    OPTIONAL_PACKAGES="python3-pip"

    echo "Обновляю список пакетов..."
    sudo apt-get update || true

    echo "Проверяю наличие пакетов в репозитории..."
    MISSING=""
    for pkg in $REQUIRED_PACKAGES; do
        if ! apt-cache show "$pkg" >/dev/null 2>&1; then
            MISSING="$MISSING $pkg"
        fi
    done

    if [ -n "$MISSING" ]; then
        echo "В репозитории нет обязательных пакетов:$MISSING"
        echo "На Astra установите их из локального репозитория или используйте"
        echo "обычный режим с интернетом: $ROOT/linux/install.sh --venv"
        exit 1
    fi

    echo "Устанавливаю системные пакеты..."
    sudo apt-get install -y $REQUIRED_PACKAGES

    for pkg in $OPTIONAL_PACKAGES; do
        if apt-cache show "$pkg" >/dev/null 2>&1; then
            sudo apt-get install -y "$pkg" || true
        else
            echo "Необязательный пакет $pkg отсутствует в репозитории — пропускаю."
        fi
    done

    echo "Проверяю импорты системным Python 3..."
    verify_imports /usr/bin/python3

    # Ярлык и значок.
    ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
    APP_DIR="$HOME/.local/share/applications"
    mkdir -p "$ICON_DIR" "$APP_DIR"
    if [ -f "$ROOT/assets/icons/light/monitor.png" ]; then
        install -Dm644 "$ROOT/assets/icons/light/monitor.png" "$ICON_DIR/cmdb.png"
    fi
    sed "s#__PROJECT_ROOT__#$ROOT#g" "$ROOT/linux/cmdb-linux.desktop" \
        > "$APP_DIR/cmdb.desktop"
    chmod +x "$APP_DIR/cmdb.desktop"
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$APP_DIR" || true
    fi

    echo "=== Установка завершена (системные пакеты) ==="
    echo "Запуск: $ROOT/linux/cmdb-launch.sh"
    exit 0
fi

# ------------------------------------------------------------------ #
#  Обычный режим: .venv и pip (нужен интернет)
# ------------------------------------------------------------------ #
if command -v apt-get >/dev/null 2>&1; then
    PKG_MANAGER="apt"
elif command -v dnf >/dev/null 2>&1; then
    PKG_MANAGER="dnf"
else
    echo "Не найден поддерживаемый пакетный менеджер (apt или dnf)."
    exit 1
fi

echo "Пакетный менеджер: $PKG_MANAGER"

if [ "$PKG_MANAGER" = "apt" ]; then
    sudo apt-get update
    sudo apt-get install -y python3 python3-venv python3-pip $APT_COMMON
else
    sudo dnf install -y python3 python3-pip libxcb libxkbcommon libEGL mesa-libGL libgl1 dejavu-sans-fonts dejavu-sans-mono-fonts
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 не установлен."
    exit 1
fi
if ! python3 -m venv --help >/dev/null 2>&1; then
    echo "Модуль venv недоступен. Установите python3-venv."
    exit 1
fi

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

ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
APP_DIR="$HOME/.local/share/applications"
mkdir -p "$ICON_DIR" "$APP_DIR"

if [ -f "$ROOT/assets/icons/light/monitor.png" ]; then
    install -Dm644 "$ROOT/assets/icons/light/monitor.png" "$ICON_DIR/cmdb.png"
fi

sed "s#__PROJECT_ROOT__#$ROOT#g" "$ROOT/linux/cmdb-linux.desktop" \
    > "$APP_DIR/cmdb.desktop"
chmod +x "$APP_DIR/cmdb.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" || true
fi

echo "Проверяю импорт библиотек..."
verify_imports "$ROOT/.venv/bin/python"

echo "=== Установка завершена ==="
echo "Запуск: $ROOT/linux/run.sh"