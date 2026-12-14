"""
Выгрузка журнала изменений в файл JSON Lines с цепочкой хешей.

Каждая строка — одно событие. В строке есть хеш прошлой строки и свой хеш,
поэтому пропуск, вставка или правка строки видны при проверке.

Состояние выгрузки (последний номер и последний хеш) лежит в
`exports/audit/state.json`. Файлы: `audit_ГГГГММДД_ЧЧММСС.jsonl`.

Выгрузка идёт раз в сутки: при запуске программы и по таймеру.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from db.connection import Database
from utils.timeutil import now_utc, parse_iso

logger = logging.getLogger(__name__)

#: Через сколько часов выгружать снова.
EXPORT_HOURS = 24


def _hash(previous: str, payload: str) -> str:
    return hashlib.sha256((previous + payload).encode("utf-8")).hexdigest()


class AuditExportService:
    """Выгрузка журнала изменений с цепочкой хешей."""

    def __init__(self, database: Database, folder: Path | None = None,
                 hours: int = EXPORT_HOURS):
        self.db = database
        self.folder = Path(folder) if folder else (
            database.path.parent / "exports" / "audit"
        )
        self.hours = max(1, int(hours or EXPORT_HOURS))
        self.state_path = self.folder / "state.json"

    # ------------------------------------------------------------------ #
    #  Состояние
    # ------------------------------------------------------------------ #
    def state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self, data: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def last(self) -> dict:
        """Сведения о последней выгрузке."""
        state = self.state()
        return {
            "exported_at": state.get("exported_at", ""),
            "last_id": int(state.get("last_id") or 0),
            "last_hash": str(state.get("last_hash") or ""),
            "file": str(state.get("file") or ""),
        }

    def is_due(self) -> bool:
        """Пора ли выгружать: прошло больше суток или выгрузки не было."""
        moment = str(self.state().get("exported_at") or "")
        if not moment:
            return True
        try:
            last = parse_iso(moment)
        except (ValueError, TypeError):
            return True
        return (datetime.now(timezone.utc) - last).total_seconds() >= self.hours * 3600

    # ------------------------------------------------------------------ #
    #  Выгрузка
    # ------------------------------------------------------------------ #
    def export(self, force: bool = False) -> dict:
        """Пишет новые строки журнала. Возвращает счётчики."""
        state = self.state()
        last_id = int(state.get("last_id") or 0)
        previous = str(state.get("last_hash") or "")
        rows = self.db.query(
            "SELECT id, table_name, business_key, action, changed_at,"
            " changed_by, details FROM audit_log WHERE id > ? ORDER BY id",
            (last_id,),
        )
        if not rows:
            return {"exported": 0, "file": "", "last_hash": previous}
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self.folder / f"audit_{stamp}.jsonl"
        seq = int(state.get("seq") or 0)
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                seq += 1
                record = {
                    "id": int(row["id"]),
                    "table": str(row["table_name"]),
                    "key": str(row["business_key"]),
                    "action": str(row["action"]),
                    "changed_at": str(row["changed_at"]),
                    "changed_by": str(row["changed_by"]),
                    "details": str(row["details"] or ""),
                }
                payload = json.dumps(record, ensure_ascii=False, sort_keys=True)
                digest = _hash(previous, payload)
                line = {
                    "seq": seq,
                    "prev_hash": previous,
                    "hash": digest,
                    "record": record,
                }
                handle.write(json.dumps(line, ensure_ascii=False) + "\n")
                previous = digest
                last_id = int(row["id"])
        self._save_state({
            "exported_at": now_utc(),
            "last_id": last_id,
            "last_hash": previous,
            "seq": seq,
            "file": path.name,
        })
        logger.info("Журнал выгружен: %s строк, файл %s", len(rows), path.name)
        return {"exported": len(rows), "file": str(path),
                "last_hash": previous}

    def maybe_daily(self) -> dict:
        """Выгружает, если прошло больше суток."""
        if not self.is_due():
            return {"exported": 0, "file": "", "skipped": True}
        return self.export()

    def verify(self, path: Path, start_hash: str = "") -> bool:
        """Проверяет цепочку хешей в файле выгрузки.

        start_hash — хеш последней строки прошлого файла: выгрузка
        продолжает цепочку, а не начинает новую.
        """
        previous = str(start_hash or "")
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        except OSError:
            return False
        for line in lines:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError:
                return False
            payload = json.dumps(item["record"], ensure_ascii=False,
                                 sort_keys=True)
            if item.get("prev_hash") != previous:
                return False
            if item.get("hash") != _hash(previous, payload):
                return False
            previous = str(item["hash"])
        return True


__all__ = ["AuditExportService", "EXPORT_HOURS"]
