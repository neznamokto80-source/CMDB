"""
Проверка вложений антивирусом.

На Windows используется Microsoft Defender (`MpCmdRun.exe`), который уже есть
в системе. На Linux — ClamAV, если он установлен (сначала `clamdscan`,
затем `clamscan`). Новых обязательных зависимостей нет: без сканера файл
остаётся со статусом `pending`.

Запуск — без оболочки, с предельным временем.

Итог проверки:
  * `clean` — угроз нет;
  * `infected` — угроза найдена, файл не сохраняется;
  * `pending` — проверить нечем (сканер не найден) или ошибка запуска —
    файл остаётся, статус виден в списке вложений.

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

STATUS_PENDING = "pending"
STATUS_CLEAN = "clean"
STATUS_INFECTED = "infected"

STATUS_LABELS = {
    STATUS_PENDING: "не проверен",
    STATUS_CLEAN: "чистый",
    STATUS_INFECTED: "заражён",
}

SCAN_TIMEOUT = 60
DEFENDER_PATHS = (
    Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe"),
    Path(r"C:\Program Files (x86)\Windows Defender\MpCmdRun.exe"),
)
PLATFORM_DIR = Path(r"C:\ProgramData\Microsoft\Windows Defender\Platform")

CLAMAV_PATHS = (Path("/usr/bin"), Path("/usr/local/bin"))
CLAMAV_SCANNERS = ("clamdscan", "clamscan")


@dataclass(frozen=True)
class ScanResult:
    status: str
    details: str = ""

    @property
    def infected(self) -> bool:
        return self.status == STATUS_INFECTED


def _is_defender(scanner: Path) -> bool:
    return "mpcmdrun" in scanner.name.lower()


def _is_clamdscan(scanner: Path) -> bool:
    return "clamdscan" in scanner.name.lower()


def find_scanner() -> Path | None:
    if sys.platform == "win32":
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
        if found:
            return Path(found)
    for name in CLAMAV_SCANNERS:
        found = shutil.which(name)
        if found:
            return Path(found)
        for base in CLAMAV_PATHS:
            candidate = base / name
            if candidate.is_file():
                return candidate
    return None


def available() -> bool:
    return find_scanner() is not None


def scan(path: Path) -> ScanResult:
    scanner = find_scanner()
    if scanner is None:
        return ScanResult(STATUS_PENDING, "антивирус не найден")
    target = str(Path(path).resolve())
    name = scanner.name.lower()
    is_clam = "clam" in name
    if is_clam:
        if _is_clamdscan(scanner):
            command = [str(scanner), "--fdpass", "--no-summary", "--", target]
        elif "clamscan" in name:
            command = [str(scanner), "--no-summary", "--", target]
        else:
            return ScanResult(STATUS_PENDING, "неизвестный антивирус")
    else:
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
    is_clam = "clam" in scanner.name.lower()
    if not is_clam:
        failed = "failed with hr" in lowered or "error" in lowered
        if result.returncode == 0 or "no threats" in lowered:
            return ScanResult(STATUS_CLEAN, output or "угроз нет")
        if result.returncode == 2 and not failed:
            logger.warning("Антивирус нашёл угрозу в %s", path)
            return ScanResult(STATUS_INFECTED, output or "найдена угроза")
        logger.warning("Антивирус вернул код %s: %s", result.returncode, output)
        return ScanResult(STATUS_PENDING, f"код {result.returncode}: {output}")
    if result.returncode == 0:
        return ScanResult(STATUS_CLEAN, output or "угроз нет")
    if result.returncode == 1:
        if "FOUND" in output.upper():
            logger.warning("Антивирус нашёл угрозу в %s", path)
            return ScanResult(STATUS_INFECTED, output or "найдена угроза")
        logger.warning("Антивирус вернул код 1 без FOUND: %s", output)
        return ScanResult(STATUS_PENDING, f"код 1: {output}")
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
