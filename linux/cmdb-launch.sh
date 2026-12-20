#!/usr/bin/env bash
# Запуск CMDB: сначала .venv, иначе системный Python 3.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [ -x "$ROOT/.venv/bin/python" ]; then
    PYTHON="$ROOT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1 && python3 -c "import PyQt5" >/dev/null 2>&1; then
    PYTHON="$(command -v python3)"
else
    echo "Не найден Python с PyQt5."
    echo "Установите CMDB: $ROOT/linux/install.sh"
    exit 1
fi

cd "$ROOT"
exec "$PYTHON" main.py "$@"