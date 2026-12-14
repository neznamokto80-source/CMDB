"""
Проверка вложений антивирусом Windows.

Новых программ не ставим: используется Microsoft Defender, который уже есть
в Windows. Запуск — `MpCmdRun.exe` без оболочки, с предельным временем.

Итог проверки:
  * `clean` — угроз нет;
  * `infected` — угроза найдена, файл не сохраняется;
  * `pending` — проверить нечем (не Windows, Defender выключен) — файл
    остаётся, статус виден в списке вложений.

Проверка не должна мешать работе: ошибка запуска — это `pending`, а не
отказ загрузки.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

#: Статусы проверки.
STATUS_PENDING = "pending"
STATUS_CLEAN = "clean"
STATUS_INFECTED = "infected"

#: Подписи для интерфейса.
STATUS_LABELS = {
    STATUS_PENDING: "не проверен",
    STATUS_CLEAN: "чистый",
    STATUS_INFECTED: "заражён",
}

#: Сколько ждать проверки одного файла, секунд.
SCAN_TIMEOUT = 60
#: Где обычно лежит MpCmdRun.exe.
DEFENDER_PATHS = (
    Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe"),
    Path(r"C:\Program Files (x86)\Windows Defender\MpCmdRun.exe"),
)
PLATFORM_DIR = Path(r"C:\ProgramData\Microsoft\Windows Defender\Platform")


@dataclass(frozen=True)
class ScanResult:
    """Итог проверки файла."""

    status: str
    details: str = ""

    @property
    def infected(self) -> bool:
        return self.status == STATUS_INFECTED


def find_scanner() -> Path | None:
    """Путь к MpCmdRun.exe или None, если его нет."""
    if sys.platform != "win32":
        return None
    for path in DEFENDER_PATHS:
        if path.is_file():
            return path
    if PLATFORM_DIR.is_dir():
        versions = sorted(
            (item for item in PLATFORM_DIR.iterdir() if item.is_dir()),
            key=lambda item: item.name, reverse=True,
        )
        for folder in versions:
            candidate = folder / "MpCmdRun.exe"
            if candidate.is_file():
                return candidate
    found = shutil.which("MpCmdRun.exe")
    return Path(found) if found else None


def available() -> bool:
    """Можно ли проверить файл антивирусом."""
    return find_scanner() is not None


def scan(path: Path) -> ScanResult:
    """Проверяет файл. Ошибка запуска — статус `pending`."""
    scanner = find_scanner()
    if scanner is None:
        return ScanResult(STATUS_PENDING, "антивирус Windows не найден")
    # Путь только в виде Windows: MpCmdRun не понимает пути Git Bash.
    target = str(Path(path).resolve())
    command = [
        str(scanner), "-Scan", "-ScanType", "3", "-File", target,
        "-DisableRemediation",
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=SCAN_TIMEOUT,
            shell=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("Проверка антивирусом не выполнена: %s", exc)
        return ScanResult(STATUS_PENDING, f"проверка не выполнена: {exc}")
    output = " ".join(
        part.strip() for part in (result.stdout or "", result.stderr or "")
        if part and part.strip()
    )[:500]
    lowered = output.lower()
    # Ошибка проверки — не угроза. Иначе чистый файл будет удалён зря.
    failed = "failed with hr" in lowered or "error" in lowered
    if result.returncode == 0 or "no threats" in lowered:
        return ScanResult(STATUS_CLEAN, output or "угроз нет")
    if result.returncode == 2 and not failed:
        logger.warning("Антивирус нашёл угрозу в %s", path)
        return ScanResult(STATUS_INFECTED, output or "найдена угроза")
    logger.warning("Антивирус вернул код %s: %s", result.returncode, output)
    return ScanResult(STATUS_PENDING, f"код {result.returncode}: {output}")


__all__ = [
    "SCAN_TIMEOUT",
    "STATUS_CLEAN",
    "STATUS_INFECTED",
    "STATUS_LABELS",
    "STATUS_PENDING",
    "ScanResult",
    "available",
    "find_scanner",
    "scan",
]
