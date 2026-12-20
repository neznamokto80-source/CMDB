#!/usr/bin/env bash
# Запуск CMDB (GUI) на Linux.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [ ! -x "$ROOT/.venv/bin/python" ]; then
    echo "Виртуальное окружение не найдено."
    echo "Сначала запустите: $ROOT/linux/install.sh"
    exit 1
fi

if ! "$ROOT/.venv/bin/python" -c "import PyQt5" >/dev/null 2>&1; then
    echo "Зависимости не установлены."
    echo "Сначала запустите: $ROOT/linux/install.sh"
    exit 1
fi

# Под Wayland используем X11-бэкенд Qt, если он нужен.
if [ -n "${WAYLAND_DISPLAY:-}" ] && [ -z "${QT_QPA_PLATFORM:-}" ]; then
    export QT_QPA_PLATFORM=xcb
fi

cd "$ROOT"
exec "$ROOT/.venv/bin/python" main.py "$@"