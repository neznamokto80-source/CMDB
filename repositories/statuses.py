"""
Справочник статусов.

Таблица `statuses` — не версионная: это настройка, а не данные учёта.
Строка задаёт статус: код (то, что хранится в поле `status` сущностей),
подпись для интерфейса и область применения — к какому объекту статус
относится: техника, пользователь, рабочее место или любой объект.

Код статуса менять нельзя: он записан в актуальных и исторических версиях.
Меняются подпись и область применения; удалить можно только статус, который
не используется ни в одной актуальной записи.
"""
from __future__ import annotations

import logging
import sqlite3

from db.connection import Database
from repositories.audit import AuditRepository
from utils import validators
from utils.errors import ConflictError, NotFoundError, ValidationError
from utils.fields import ENTITY_KEYS, ENTITY_LABELS, ENTITY_STATUS_SCOPE, ENTITY_TABLES
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

__all__ = [
    "STATUS_TABLES",
    "StatusRepository",
    "allowed_codes",
    "labels_by_code",
]

#: Таблицы, где хранится статус записи.
STATUS_TABLES = (
    "workplaces",
    "users",
    "computers",
    "laptops",
    "printers",
    "monitors",
    "phones",
)

def allowed_codes(conn: sqlite3.Connection, applies_to: str = "") -> set[str] | None:
    """Коды статусов, допустимые для объекта.

    None — ограничения нет: справочник пуст (старая база без заполнения),
    иначе любая запись стала бы несохраняемой.
    """
    # Служебные и удалённые статусы записям не назначаются.
    sql = "SELECT code FROM statuses WHERE is_system = 0 AND deleted = 0"
    params: list = []
    if applies_to:
        sql += " AND applies_to IN (?, 'all')"
        params.append(applies_to)
    codes = {str(row[0]) for row in conn.execute(sql, params)}
    if not codes:
        logger.warning(
            "Справочник статусов пуст для области «%s» — проверка статуса пропущена",
            applies_to or "все",
        )
        return None
    return codes


def labels_by_code(conn: sqlite3.Connection) -> dict[str, str]:
    """Подписи всех статусов из БД (для сообщений об ошибке)."""
    return {
        str(row[0]): str(row[1])
        for row in conn.execute("SELECT code, label FROM statuses")
    }


class StatusRepository:
    """Чтение и правка справочника статусов."""

    def __init__(self, database: Database):
        self.db = database

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def list_all(self) -> list[dict]:
        """Все статусы справочника с числом актуальных записей."""
        rows = [
            dict(row)
            for row in self.db.query(
                "SELECT status_id, code, label, applies_to, sort_order, comment,"
                " is_system, deleted, created_by FROM statuses"
                " WHERE deleted = 0 ORDER BY sort_order, label"
            )
        ]
        usage = {
            str(row[0]): int(row[1])
            for row in self.db.query(
                "SELECT status, COUNT(*) FROM ("
                + " UNION ALL ".join(
                    f"SELECT status FROM {table} WHERE valid_to IS NULL"
                    for table in STATUS_TABLES
                )
                + ") AS status_usage GROUP BY status"
            )
        }
        for row in rows:
            row["usage"] = usage.get(str(row["code"]), 0)
            row["scope_label"] = validators.STATUS_SCOPE_LABELS.get(
                str(row["applies_to"]), str(row["applies_to"])
            )
        return rows

    def choices(self, applies_to: str = "") -> list[tuple[str, str]]:
        """Пары (код, подпись) для выпадающих списков."""
        sql = "SELECT code, label FROM statuses WHERE deleted = 0 AND is_system = 0"
        params: list = []
        if applies_to:
            sql += " AND applies_to IN (?, 'all')"
            params.append(applies_to)
        sql += " ORDER BY sort_order, label"
        return [(str(row[0]), str(row[1])) for row in self.db.query(sql, params)]

    def usage(self, code: str) -> int:
        """Сколько актуальных записей используют этот статус."""
        sql = (
            "SELECT COUNT(*) FROM ("
            + " UNION ALL ".join(
                f"SELECT status FROM {table} WHERE valid_to IS NULL AND status = ?"
                for table in STATUS_TABLES
            )
            + ") AS status_usage"
        )
        return int(self.db.scalar(sql, (code,) * len(STATUS_TABLES), default=0))

    def conflicts(self, code: str, applies_to: str, limit: int = 20) -> list[dict]:
        """Записи, которым новый статус уже не подходит.

        Если область применения сужается (например, «На складе» было у всех,
        стало только у техники), записи других объектов остались бы с чужим
        статусом. Возвращает по строке на сущность: подпись, число записей и
        примеры ключей. Пустой список — противоречий нет.
        """
        scope = applies_to or "all"
        if scope == "all":
            return []
        result: list[dict] = []
        for entity, table in ENTITY_TABLES.items():
            if ENTITY_STATUS_SCOPE.get(entity) == scope:
                continue
            total = int(
                self.db.scalar(
                    f"SELECT COUNT(*) FROM {table}"
                    " WHERE valid_to IS NULL AND status = ?",
                    (code,),
                    default=0,
                )
            )
            if not total:
                continue
            key_column = ENTITY_KEYS[entity]
            rows = self.db.query(
                f"SELECT {key_column} AS key_value FROM {table}"
                f" WHERE valid_to IS NULL AND status = ?"
                f" ORDER BY {key_column} LIMIT ?",
                (code, limit),
            )
            result.append(
                {
                    "entity": entity,
                    "entity_label": ENTITY_LABELS[entity],
                    "total": total,
                    "keys": [str(row["key_value"]) for row in rows],
                }
            )
        return result

    @staticmethod
    def conflict_message(label: str, applies_to: str,
                         conflicts: list[dict]) -> str:
        """Текст предупреждения о записях с неподходящим статусом."""
        scope_label = validators.STATUS_SCOPE_LABELS.get(applies_to, applies_to)
        parts = [f"{item['entity_label']} — {item['total']}" for item in conflicts]
        return (
            f"Статус «{label}» станет доступен только для «{scope_label}». "
            "С этим статусом уже есть другие записи: " + ", ".join(parts) + "."
        )

    def get(self, status_id: int) -> dict | None:
        """Статус по техническому номеру."""
        row = self.db.query_one(
            "SELECT status_id, code, label, applies_to, sort_order, comment,"
            " is_system, deleted FROM statuses WHERE status_id = ?",
            (int(status_id),),
        )
        return dict(row) if row else None

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def create(self, code: str, label: str, applies_to: str, user: str = "",
               comment: str = "") -> int:
        """Добавляет статус в справочник."""
        prepared_code = self._check_code(code)
        prepared_label = self._check_label(label)
        scope = validators.validate_status_scope(applies_to)
        note = self._check_comment(comment)
        moment = now_utc()
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT status_id, deleted FROM statuses WHERE code = ?",
                (prepared_code,),
            ).fetchone()
            if existing is not None and not int(existing["deleted"]):
                raise ConflictError(f"Статус «{prepared_code}» уже есть в справочнике")
            if existing is not None:
                # Строка была помечена удалённой — возвращаем её в справочник.
                logger.info("Справочник статусов: %s возвращён", prepared_code)
                conn.execute(
                    "UPDATE statuses SET label = ?, applies_to = ?, comment = ?,"
                    " deleted = 0 WHERE status_id = ?",
                    (prepared_label, scope, note, int(existing["status_id"])),
                )
                status_id = int(existing["status_id"])
            else:
                next_order = int(
                    conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM statuses")
                    .fetchone()[0]
                ) + 10
                result = conn.execute(
                    "INSERT INTO statuses"
                    "(code, label, applies_to, sort_order, comment, created_by)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (prepared_code, prepared_label, scope, next_order, note, user),
                )
                status_id = int(result.lastrowid)
            AuditRepository.write(
                conn, "statuses", prepared_code, "CREATE", moment, user,
                {name: [None, value] for name, value in (
                    ("code", prepared_code), ("label", prepared_label),
                    ("applies_to", scope), ("comment", note),
                )},
            )
        logger.info("Справочник статусов: добавлен %s (%s)", prepared_code, scope)
        return status_id

    def update(self, status_id: int, label: str, applies_to: str,
               user: str = "", force: bool = False, comment: str = "") -> bool:
        """Меняет подпись и область применения. False — без изменений.

        Если новая область сужается и уже есть записи с этим статусом у
        других объектов, без force изменения не будет: сначала пользователь
        должен увидеть предупреждение.
        """
        current = self.get(status_id)
        if current is None:
            raise NotFoundError("Статус не найден в справочнике")
        if current.get("is_system"):
            raise ValidationError(
                "label", "Служебный статус менять нельзя: его ставит удаление записи"
            )
        prepared_label = self._check_label(label)
        scope = validators.validate_status_scope(applies_to)
        note = self._check_comment(comment)
        if (
            prepared_label == current["label"]
            and scope == current["applies_to"]
            and note == (current.get("comment") or None)
        ):
            return False
        if not force:
            conflicts = self.conflicts(str(current["code"]), scope)
            if conflicts:
                raise ConflictError(
                    self.conflict_message(prepared_label, scope, conflicts)
                )
        moment = now_utc()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE statuses SET label = ?, applies_to = ?, comment = ?"
                " WHERE status_id = ?",
                (prepared_label, scope, note, int(status_id)),
            )
            AuditRepository.write(
                conn, "statuses", str(current["code"]), "UPDATE", moment, user,
                {
                    "label": [current["label"], prepared_label],
                    "applies_to": [current["applies_to"], scope],
                    "comment": [current.get("comment"), note],
                },
            )
        logger.info(
            "Справочник статусов: изменён %s → «%s» (%s)",
            current["code"], prepared_label, scope,
        )
        return True

    def delete(self, status_id: int, user: str = "") -> None:
        """Удаляет статус; занятый в данных статус удалить нельзя."""
        current = self.get(status_id)
        if current is None:
            raise NotFoundError("Статус не найден в справочнике")
        if current.get("is_system"):
            raise ValidationError(
                "label", "Служебный статус удалить нельзя: он нужен для удаления записей"
            )
        used = self.usage(str(current["code"]))
        if used:
            raise ConflictError(
                f"Статус «{current['label']}» используется в {used} актуальных"
                " записях. Сначала смените статус у этих записей."
            )
        moment = now_utc()
        with self.db.transaction() as conn:
            # Физически строка остаётся: пометка не даёт ей появиться в GUI.
            conn.execute(
                "UPDATE statuses SET deleted = 1 WHERE status_id = ?",
                (int(status_id),),
            )
            AuditRepository.write(
                conn, "statuses", str(current["code"]), "DELETE", moment, user,
                {"deleted": [False, True]},
            )
        logger.info("Справочник статусов: помечен удалённым %s", current["code"])

    # ------------------------------------------------------------------ #
    #  Проверки
    # ------------------------------------------------------------------ #
    @staticmethod
    def _check_code(code: str) -> str:
        """Код статуса: латиница в нижнем регистре, цифры, `-` и `_`."""
        return validators.validate_status_code(code)

    @staticmethod
    def _check_comment(comment: str) -> str | None:
        """Комментарий статуса: до 200 символов, пустой — NULL."""
        text = str(comment or "").strip()
        if not text:
            return None
        if len(text) > 200:
            raise ValidationError("comment", "Комментарий: не длиннее 200 символов")
        return text

    @staticmethod
    def _check_label(label: str) -> str:
        """Подпись статуса: 1–60 символов."""
        text = (label or "").strip()
        if not text:
            raise ValidationError("label", "Название статуса обязательно")
        if len(text) > 60:
            raise ValidationError("label", "Название статуса: не длиннее 60 символов")
        return text
