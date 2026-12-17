"""
Копии базы и вложений одним архивом.

Копия файла базы без папки вложений неполная: документы останутся без
записей. Поэтому архив содержит и базу, и файлы вложений, и опись.

Что делает сервис:
  * снимает копию базы средствами SQLite (без остановки работы);
  * складывает в zip базу, вложения и `manifest.json`;
  * считает SHA-256 архива и пишет его рядом;
  * шифрует архив AES-256-GCM переносимым ключом (файл или окружение);
  * по настройке шифрует ключом Windows (DPAPI);
  * хранит 30 ежедневных копий и 5 копий перед обновлением.

Копия с AES переносима: её можно расшифровать на другой машине и в
контейнере тем же ключом. DPAPI остаётся вариантом для совместимости, но
его копию нельзя восстановить на другом компьютере.
"""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from db.connection import Database
from utils import backup_crypto, dpapi
from utils.errors import DatabaseError
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

#: Сколько хранить ежедневных копий.
KEEP_DAILY = 30
#: Сколько хранить копий перед обновлением.
KEEP_UPDATE = 5
#: Виды копий.
KINDS = ("daily", "update")
#: Способы шифрования: aes — переносимый, dpapi — только Windows, none — без.
ENCRYPTION_MODES = ("aes", "dpapi", "none")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def sha256_of(path: Path) -> str:
    """Контрольная сумма файла."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class BackupService:
    """Архивные копии: база, вложения, опись, сумма и шифрование."""

    def __init__(self, database: Database, folder: Path | None = None,
                 keep_daily: int = KEEP_DAILY, keep_update: int = KEEP_UPDATE,
                 encrypt: bool = True, encryption: str = "aes",
                 key_file: Path | None = None):
        self.db = database
        self.folder = Path(folder) if folder else (
            database.path.parent / "backup" / "archives"
        )
        self.keep_daily = max(1, int(keep_daily or KEEP_DAILY))
        self.keep_update = max(1, int(keep_update or KEEP_UPDATE))
        self.encrypt = bool(encrypt)
        mode = str(encryption or "aes").strip().lower()
        self.encryption = mode if mode in ENCRYPTION_MODES else "aes"
        if not self.encrypt:
            self.encryption = "none"
        self.key_file = Path(key_file) if key_file else (
            database.path.parent / backup_crypto.KEY_FILE
        )

    # ------------------------------------------------------------------ #
    #  Создание
    # ------------------------------------------------------------------ #
    def create(self, kind: str = "daily") -> dict:
        """Создаёт архив и возвращает сведения о нём."""
        if getattr(self.db, "is_external", False):
            raise DatabaseError(
                "Архивная копия файла доступна только для SQLite. "
                "Для внешней СУБД используйте её штатное резервное копирование."
            )
        kind = kind if kind in KINDS else "daily"
        self.folder.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="cmdb_backup_"))
        try:
            db_copy = work / "cmdb.db"
            # Отдельное соединение: копию можно снимать из другого потока,
            # не занимая интерфейс на время архива.
            source = sqlite3.connect(str(self.db.path), timeout=10)
            target = sqlite3.connect(str(db_copy))
            try:
                source.backup(target)
                try:
                    version = int(
                        source.execute(
                            "SELECT MAX(version) FROM schema_version"
                        ).fetchone()[0] or 0
                    )
                except (sqlite3.Error, TypeError):
                    version = 0
            finally:
                target.close()
                source.close()

            attachments = self.db.path.parent / "attachments"
            files = 0
            size = 0
            if attachments.is_dir():
                for item in attachments.iterdir():
                    if item.is_file():
                        files += 1
                        size += item.stat().st_size

            manifest = {
                "created_at": now_utc(),
                "kind": kind,
                "schema_version": version,
                "database": self.db.path.name,
                "attachments": {"files": files, "bytes": size},
            }
            name = f"cmdb_{_stamp()}_{kind}"
            # Две копии в одну секунду не должны затереть друг друга.
            counter = 1
            while ((self.folder / f"{name}.zip").exists()
                   or (self.folder / f"{name}.zip.enc").exists()):
                name = f"cmdb_{_stamp()}_{kind}_{counter}"
                counter += 1
            archive = work / f"{name}.zip"
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as box:
                box.write(db_copy, "cmdb.db")
                box.writestr(
                    "manifest.json",
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                )
                if attachments.is_dir():
                    for item in sorted(attachments.iterdir()):
                        if item.is_file():
                            box.write(item, f"attachments/{item.name}")

            result = {
                "kind": kind,
                "created_at": manifest["created_at"],
                "files": files,
                "bytes": size,
                "encrypted": False,
                "encryption": "none",
            }
            if self.encryption == "dpapi":
                if dpapi.available():
                    data = dpapi.protect(archive.read_bytes())
                    final = self.folder / f"{name}.zip.enc"
                    final.write_bytes(data)
                    archive.unlink()
                    result["encrypted"] = True
                    result["encryption"] = "dpapi"
                else:
                    logger.warning(
                        "DPAPI доступен только в Windows: копия сохранена "
                        "без шифрования"
                    )
                    final = self.folder / archive.name
                    shutil.move(str(archive), str(final))
            elif self.encryption == "aes":
                key = backup_crypto.load_key(self.key_file)
                data = backup_crypto.encrypt(archive.read_bytes(), key)
                final = self.folder / f"{name}.zip.enc"
                final.write_bytes(data)
                archive.unlink()
                result["encrypted"] = True
                result["encryption"] = "aes"
            else:
                final = self.folder / archive.name
                shutil.move(str(archive), str(final))

            checksum = sha256_of(final)
            (self.folder / f"{final.name}.sha256").write_text(
                f"{checksum}  {final.name}\n", encoding="utf-8"
            )
            result.update({
                "path": str(final),
                "size": final.stat().st_size,
                "sha256": checksum,
            })
            self.rotate()
            logger.info("Копия создана: %s (%s байт)", final, result["size"])
            return result
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # ------------------------------------------------------------------ #
    #  Хранение
    # ------------------------------------------------------------------ #
    def archives(self, kind: str = "") -> list[Path]:
        """Архивы, свежие сверху."""
        if not self.folder.is_dir():
            return []
        items = [
            item for item in self.folder.iterdir()
            if item.is_file() and (item.suffix in (".zip", ".enc"))
        ]
        if kind:
            items = [item for item in items if f"_{kind}" in item.name]
        return sorted(items, key=lambda item: item.stat().st_mtime, reverse=True)

    def rotate(self) -> list[str]:
        """Удаляет старые копии: 30 ежедневных и 5 перед обновлением."""
        removed: list[str] = []
        for kind, keep in (("daily", self.keep_daily),
                           ("update", self.keep_update)):
            for old in self.archives(kind)[keep:]:
                for path in (old, old.with_name(f"{old.name}.sha256")):
                    try:
                        path.unlink()
                        removed.append(path.name)
                    except OSError:  # pragma: no cover - занятый файл
                        logger.warning("Старая копия не удалена: %s", path)
        return removed

    def decrypt(self, archive: Path, dest: Path | None = None) -> Path:
        """Расшифровывает копию AES в zip. DPAPI здесь не поддерживается."""
        source = Path(archive)
        data = source.read_bytes()
        if not backup_crypto.is_encrypted(data):
            raise ValueError("Файл не зашифрован AES: расшифровка не нужна")
        key = backup_crypto.load_key(self.key_file)
        target = Path(dest) if dest else source.with_suffix("")
        target.write_bytes(backup_crypto.decrypt(data, key))
        return target

    def last(self) -> dict | None:
        """Сведения о последней копии."""
        items = self.archives()
        if not items:
            return None
        newest = items[0]
        moment = datetime.fromtimestamp(
            newest.stat().st_mtime, tz=timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return {
            "path": str(newest),
            "name": newest.name,
            "created_at": moment,
            "size": newest.stat().st_size,
            "encrypted": newest.suffix == ".enc",
        }

    def is_due(self, hours: int = 24) -> bool:
        """Пора ли делать ежедневную копию."""
        if getattr(self.db, "is_external", False):
            return False
        last = self.last()
        if last is None:
            return True
        try:
            from utils.timeutil import parse_iso

            moment = parse_iso(str(last["created_at"]))
        except (ValueError, TypeError):
            return True
        return (datetime.now(timezone.utc) - moment).total_seconds() >= hours * 3600


__all__ = [
    "BackupService",
    "ENCRYPTION_MODES",
    "KEEP_DAILY",
    "KEEP_UPDATE",
    "KINDS",
    "sha256_of",
]
