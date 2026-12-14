"""
Вложения записей: скан акта, фото, паспорт техники.

Файлы лежат в каталоге `attachments` рядом с файлом базы. В базе хранится
только имя файла и подпись, поэтому копия базы остаётся небольшой, а сами
документы можно открыть и без программы.

Имена файлов делаются уникальными: два «акт.pdf» в разных записях не
затрут друг друга.
"""
from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path

from db.connection import Database
from utils.errors import NotFoundError, ValidationError
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

#: Что можно приложить к записи.
ALLOWED_SUFFIXES = (
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff",
    ".doc", ".docx", ".xls", ".xlsx", ".ods", ".txt", ".zip", ".rar",
)
#: Предельный размер одного файла, байт.
MAX_FILE_BYTES = 50 * 1024 * 1024

#: Ожидаемые первые байты файла: расширение не важнее содержимого.
#: Файл с расширением .jpg и содержимым программы отклоняется.
SIGNATURES: tuple[tuple[bytes, tuple[str, ...]], ...] = (
    (b"%PDF-", (".pdf",)),
    (b"\x89PNG\r\n\x1a\n", (".png",)),
    (b"\xff\xd8\xff", (".jpg", ".jpeg")),
    (b"GIF87a", (".gif",)),
    (b"GIF89a", (".gif",)),
    (b"BM", (".bmp",)),
    (b"II*\x00", (".tif", ".tiff")),
    (b"MM\x00*", (".tif", ".tiff")),
    (b"PK\x03\x04", (".docx", ".xlsx", ".ods", ".zip")),
    (b"Rar!\x1a\x07", (".rar",)),
    (b"\xd0\xcf\x11\xe0", (".doc", ".xls")),
)
#: Что отдаётся браузеру как скачиваемый файл: тип — из списка, не из файла.
MEDIA_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".txt": "text/plain",
    ".zip": "application/zip",
    ".rar": "application/vnd.rar",
}
#: Текстовые файлы: у них нет сигнатуры, допустим любой читаемый текст.
TEXT_SUFFIXES = (".txt",)


def sniff_suffixes(head: bytes) -> tuple[str, ...]:
    """Содержимое по первым байтам: какие расширения ему соответствуют."""
    data = bytes(head or b"")
    for signature, suffixes in SIGNATURES:
        if data.startswith(signature):
            return suffixes
    return ()


def check_content(path: Path, suffix: str) -> None:
    """Проверяет содержимое файла по первым байтам.

    Расширение .jpg с содержимым программы — ошибка. Текстовый файл с
    двоичными байтами — тоже. Пропуск сомнительного файла нельзя.
    """
    source = Path(path)
    try:
        with source.open("rb") as handle:
            head = handle.read(1024)
    except OSError as exc:
        raise ValidationError("file", f"Файл не прочитан: {exc}") from exc
    suffix = str(suffix or source.suffix).lower()
    if suffix in TEXT_SUFFIXES:
        if b"\x00" in head:
            raise ValidationError(
                "file", "Текстовый файл содержит двоичные данные — отказано",
            )
        try:
            head.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError(
                "file", "Текстовый файл не в UTF-8 — отказано",
            ) from exc
        return
    allowed = sniff_suffixes(head)
    if not allowed:
        raise ValidationError(
            "file", "Содержимое файла не совпадает с расширением — отказано",
        )
    if suffix not in allowed:
        raise ValidationError(
            "file",
            f"Содержимое файла — {', '.join(allowed)}, а расширение {suffix} — "
            "отказано",
        )


def media_type(suffix: str) -> str:
    """Тип для скачивания: из списка разрешённых или без типа."""
    return MEDIA_TYPES.get(str(suffix).lower(), "application/octet-stream")


class AttachmentService:
    """Вложения к записям любой сущности."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"

    @property
    def folder(self) -> Path:
        """Каталог файлов рядом с базой."""
        folder = self.db.path.parent / "attachments"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def list(self, entity: str, key: str) -> list[dict]:
        """Вложения записи, свежие сверху."""
        rows = self.db.query(
            "SELECT attachment_id, entity, entity_key, file_name, stored_name,"
            " caption, size, created_at, created_by FROM attachments"
            " WHERE entity = ? AND entity_key = ?"
            " ORDER BY created_at DESC, attachment_id DESC",
            (str(entity), str(key).strip().upper()),
        )
        return [dict(row) for row in rows]

    def count(self, entity: str, key: str) -> int:
        return len(self.list(entity, key))

    def add(self, entity: str, key: str, source, caption: str = "",
            user: str | None = None) -> int:
        """Копирует файл в каталог вложений и пишет строку в базу."""
        text_key = str(key or "").strip().upper()
        if not text_key:
            raise ValidationError("key", "Вложение без записи не сохраняется")
        source = Path(source)
        if not source.is_file():
            raise ValidationError("file", f"Файл не найден: {source}")
        if source.suffix.lower() not in ALLOWED_SUFFIXES:
            raise ValidationError(
                "file",
                "Такой файл приложить нельзя. Разрешены: "
                + ", ".join(sorted({item.lstrip('.') for item in ALLOWED_SUFFIXES})),
            )
        size = source.stat().st_size
        if size > MAX_FILE_BYTES:
            raise ValidationError(
                "file",
                f"Файл больше {MAX_FILE_BYTES // (1024 * 1024)} МБ",
            )
        if size <= 0:
            raise ValidationError("file", "Пустой файл приложить нельзя")
        # Содержимое важнее расширения: подмена *.exe на *.jpg не пройдёт.
        check_content(source, source.suffix.lower())

        stored = f"{uuid.uuid4().hex}{source.suffix.lower()}"
        target = self.folder / stored
        try:
            shutil.copy2(source, target)
        except OSError as exc:
            raise ValidationError("file", f"Не удалось скопировать файл: {exc}") from exc

        author = user or self.user
        try:
            with self.db.transaction() as conn:
                cursor = conn.execute(
                    "INSERT INTO attachments(entity, entity_key, file_name,"
                    " stored_name, caption, size, created_at, created_by)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (
                        str(entity),
                        text_key,
                        source.name,
                        stored,
                        (caption or "").strip()[:200] or None,
                        int(size),
                        now_utc(),
                        author,
                    ),
                )
                attachment_id = int(cursor.lastrowid)
        except Exception:
            # Строки в базе нет — файл в каталоге не нужен.
            try:
                target.unlink()
            except OSError:  # pragma: no cover
                pass
            raise
        logger.info("Вложение %s к %s %s: %s", attachment_id, entity, text_key,
                    source.name)
        return attachment_id

    def path(self, attachment_id: int) -> Path:
        """Путь к файлу вложения."""
        row = self.db.query_one(
            "SELECT stored_name, file_name FROM attachments WHERE attachment_id = ?",
            (int(attachment_id),),
        )
        if row is None:
            raise NotFoundError("Вложение не найдено")
        path = self.folder / str(row["stored_name"])
        if not path.exists():
            raise NotFoundError(
                f"Файл вложения «{row['file_name']}» отсутствует в каталоге "
                f"{self.folder}"
            )
        return path

    def remove(self, attachment_id: int) -> None:
        """Удаляет вложение: строку в базе и файл."""
        row = self.db.query_one(
            "SELECT stored_name FROM attachments WHERE attachment_id = ?",
            (int(attachment_id),),
        )
        if row is None:
            raise NotFoundError("Вложение не найдено")
        self.db.execute(
            "DELETE FROM attachments WHERE attachment_id = ?", (int(attachment_id),)
        )
        try:
            (self.folder / str(row["stored_name"])).unlink()
        except OSError:  # pragma: no cover - файл уже удалён
            logger.warning("Файл вложения %s не удалён", attachment_id)


__all__ = [
    "AttachmentService",
    "ALLOWED_SUFFIXES",
    "MAX_FILE_BYTES",
    "MEDIA_TYPES",
    "SIGNATURES",
    "check_content",
    "media_type",
    "sniff_suffixes",
]
