"""
Публикация EXE в GitHub Releases.

Загрузка идёт только через `gh release upload`: утилита сама собирает
правильный multipart-запрос. В релизе v2.2.0 файл загрузили вручную, и в него
попали HTTP-заголовки multipart — файл начинался не с «MZ», и Windows
отвечал «Не удалось запустить это приложение на вашем ПК».

Что делает скрипт:
  1. находит dist/CMDB.exe и проверяет, что это настоящий EXE (MZ + PE);
  2. создаёт релиз, если его ещё нет;
  3. загружает файл с заменой;
  4. скачивает файл обратно и сверяет SHA-256 и заголовок MZ.

Использование:
    python tools/publish_release.py --tag v2.3.0
    python tools/publish_release.py --tag v2.3.0 --notes ChangeLog.md
    python tools/publish_release.py --tag v2.2.0 --check   # только проверка
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from build_exe import DIST_DIR, check_exe  # noqa: E402 - нужен путь проекта


def _sha256(path: Path) -> str:
    """Контрольная сумма файла."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _run(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    """Запускает команду и печатает её."""
    print("+ " + " ".join(args))
    result = subprocess.run(
        args,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip()
        if check:
            raise SystemExit(f"Команда не выполнена: {message}")
        print(message)
    return result


def ensure_gh() -> None:
    """Проверяет, что GitHub CLI установлен и авторизован."""
    if shutil.which("gh") is None:
        raise SystemExit(
            "Не найден GitHub CLI (gh). Установите его и выполните `gh auth login`.\n"
            "Загружать файл вручную через браузер нельзя: так и появился битый\n"
            "EXE в релизе v2.2.0."
        )
    _run(["gh", "auth", "status"], check=False)


def release_exists(tag: str) -> bool:
    """Есть ли релиз с таким тегом."""
    return _run(["gh", "release", "view", tag], check=False).returncode == 0


def download_and_verify(tag: str, name: str, expected: Path) -> bool:
    """Скачивает файл из релиза и сверяет его с локальным."""
    with tempfile.TemporaryDirectory() as folder:
        result = _run(
            ["gh", "release", "download", tag, "--pattern", name, "--dir", folder],
            check=False,
        )
        if result.returncode != 0:
            print("  [ошибка] не удалось скачать файл из релиза")
            return False
        target = Path(folder) / name
        if not target.exists():
            print("  [ошибка] файл не найден после скачивания")
            return False
        fine, note = check_exe(target)
        print(f"  проверка EXE: {'OK' if fine else 'ОШИБКА'} — {note}")
        if not fine:
            return False
        remote_hash = _sha256(target)
        local_hash = _sha256(expected)
        print(f"  sha256 в релизе: {remote_hash}")
        print(f"  sha256 локально: {local_hash}")
        return remote_hash == local_hash


def main(argv: list[str] | None = None) -> int:
    """Собирает релиз из dist/CMDB.exe с проверкой результата."""
    parser = argparse.ArgumentParser(description="Публикация CMDB.exe в релиз")
    parser.add_argument("--tag", required=True, help="тег релиза, например v2.3.0")
    parser.add_argument("--file", default="", help="путь к EXE (по умолчанию dist/CMDB.exe)")
    parser.add_argument("--notes", default="", help="файл с текстом описания релиза")
    parser.add_argument("--check", action="store_true", help="только проверить релиз")
    args = parser.parse_args(argv)

    executable = Path(args.file) if args.file else DIST_DIR / "CMDB.exe"
    tag = args.tag

    ensure_gh()

    if args.check:
        print(f"\n=== Проверка релиза {tag} ===")
        return 0 if download_and_verify(tag, executable.name, executable) else 1

    if not executable.exists():
        raise SystemExit(
            f"Нет файла {executable}. Сначала выполните: python build_exe.py --gui"
        )
    fine, note = check_exe(executable)
    print(f"Локальный файл: {note}")
    if not fine:
        raise SystemExit(f"{executable} не является EXE: {note}")

    if release_exists(tag):
        print(f"Релиз {tag} уже есть: файл будет заменён.")
    else:
        command = ["gh", "release", "create", tag, "--title", f"CMDB {tag}"]
        if args.notes:
            command += ["--notes-file", args.notes]
        else:
            command += ["--notes", f"CMDB {tag}"]
        _run(command)

    _run(["gh", "release", "upload", tag, str(executable), "--clobber"])

    print(f"\n=== Проверка загруженного файла ({tag}) ===")
    if not download_and_verify(tag, executable.name, executable):
        print("Проверка не прошла: в релизе лежит не тот файл.")
        return 1
    print(f"\nГотово: {executable.name} опубликован в {tag} и совпадает побайтно.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
