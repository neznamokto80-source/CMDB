"""Скрипты Linux (3.26.1): LF, права запуска и правильный запуск.

Bash не запускает файл с CRLF (`set -o pipefail\\r`, `bash\\r`).
Режим --system ставит пакеты, но не создаёт .venv: запускать нужно
cmdb-launch.sh, а не run.sh. Перед apt-cache show нужен apt-get update.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ("install.sh", "run.sh", "cmdb-launch.sh")


def test_linux_scripts_use_lf_and_have_shebang():
    for name in SCRIPTS:
        path = ROOT / "linux" / name
        data = path.read_bytes()
        assert b"\r" not in data, name
        assert data.startswith(b"#!/usr/bin/env bash\n"), name


def test_gitattributes_keeps_shell_scripts_lf():
    text = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.sh" in text
    assert "eol=lf" in text


def test_launch_scripts_are_executable_in_git():
    result = subprocess.run(
        ["git", "ls-files", "--stage", *[f"linux/{n}" for n in SCRIPTS]],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    modes = {}
    for line in result.stdout.splitlines():
        meta, path = line.split("\t", 1)
        modes[Path(path).name] = meta.split()[0]
    for name in SCRIPTS:
        assert modes.get(name) == "100755", name


def test_system_mode_updates_apt_before_apt_cache_and_uses_launcher():
    text = (ROOT / "linux" / "install.sh").read_text(encoding="utf-8")
    assert text.index("apt-get update") < text.index("apt-cache show")
    system_block = text.split('if [ "$MODE" = "system" ]; then', 1)[1]
    system_block = system_block.split("#  Обычный режим", 1)[0]
    assert "linux/cmdb-launch.sh" in system_block
    assert "linux/run.sh" not in system_block
    assert "sudo apt-get update || true" in system_block


def test_readme_points_system_mode_to_cmdb_launch():
    text = (ROOT / "linux" / "README.md").read_text(encoding="utf-8")
    assert "bash linux/cmdb-launch.sh" in text
    assert "linux/run.sh" in text
    assert "не создаётся" in text
