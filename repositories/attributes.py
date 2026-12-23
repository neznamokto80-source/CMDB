"""
Справочники атрибутов: одна общая таблица на атрибут.

Модель, серийный номер, кабинет и другие значения лежат в таблицах
`attr_<код>` (см. `db/attrs.py`). Таблица общая для всех типов сущностей:
модель ПК и модель принтера — значения одного справочника. Применимость
значения к типу сущности хранится в `attr_applies`, поэтому форма ПК
показывает только значения, применимые к ПК.

Класс повторяет прежний интерфейс AttributeValueRepository, поэтому формы,
фильтры и раздел «Значения» работают без правок.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from db.attrs import (
    ATTR_EXTRA_COLUMNS,
    ATTRS,
    ENTITY_TYPE,
    FIELD_ATTRS,
    applies_types,
    attr_table,
    code_for,
    current_values,
    entities_for,
    link_value,
    resolve_value,
    values_for,
)
from db.connection import Database
from repositories.audit import AuditRepository
from utils.errors import ValidationError
from utils.fields import FIELDS, field_map
from utils.timeutil import ISO_FORMAT, now_utc, parse_iso

logger = logging.getLogger(__name__)


def _closing_moment(now: str, valid_from: str) -> str:
    """valid_to для закрытия версии: max(now, valid_from + 1 микросекунда)."""
    moment = parse_iso(now)
    try:
        base = parse_iso(valid_from)
    except ValueError:
        return moment.strftime(ISO_FORMAT)
    if moment <= base:
        moment = base + timedelta(microseconds=1)
    return moment.strftime(ISO_FORMAT)

__all__ = ["AttributeValueRepository"]


class AttributeValueRepository:
    """Чтение и правка общего справочника атрибута."""

    def __init__(self, database: Database):
        self.db = database

    # ------------------------------------------------------------------ #
    #  Служебное
    # ------------------------------------------------------------------ #
    def _code(self, entity: str, field: str) -> str:
        """Код атрибута для поля сущности."""
        code = code_for(str(entity), str(field))
        if not code:
            raise ValidationError(
                "field", f"У поля {entity}.{field} нет общего справочника"
            )
        return code

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def list_values(self, entity: str, field: str) -> list[str]:
        """Значения атрибута, применимые к типу сущности.

        У полей без общего справочника (числа, даты, комментарии, ссылки)
        списка значений нет — это не ошибка.
        """
        code = code_for(str(entity), str(field))
        if not code:
            return []
        try:
            entity_type = ENTITY_TYPE.get(str(entity), "")
            return values_for(self.db.connection(), code, entity_type)
        except Exception as exc:  # noqa: BLE001 - справочник не должен ломать форму
            logger.debug(
                "Справочник %s.%s не прочитан: %s", entity, field, exc
            )
            return []

    def list_all(self) -> list[dict]:
        """Все актуальные значения всех атрибутов."""
        result: list[dict] = []
        conn = self.db.connection()
        for code, title in ATTRS.items():
            entities = entities_for(code)
            entity = entities[0] if entities else ""
            field = ""
            if entity:
                mapping = {value: key for key, value in
                           _field_map(entity).items()}
                field = mapping.get(code, "")
            for attr_id, value in current_values(conn, code):
                result.append(
                    {
                        "value_id": attr_id,
                        "code": code,
                        "title": title,
                        "entity": entity,
                        "field": field,
                        "value": value,
                        "table": attr_table(code),
                        "applies": applies_types(conn, code, attr_id),
                    }
                )
        return result

    def registry(self) -> list[dict]:
        """Справочники атрибутов: таблица и подпись."""
        return [
            {
                "dict_id": index,
                "entity": (entities_for(code) or [""])[0],
                "field": code,
                "table_name": attr_table(code),
                "title": title,
            }
            for index, (code, title) in enumerate(ATTRS.items(), start=1)
        ]

    def get(self, value_id: int) -> dict | None:
        """Значение по номеру записи справочника."""
        for item in self.list_all():
            if int(item["value_id"]) == int(value_id):
                return item
        return None

    def items_by_code(self, code: str) -> list[dict]:
        """Актуальные значения одного справочника с дополнительными полями."""
        if code not in ATTRS:
            raise ValidationError("code", f"Неизвестный справочник: {code}")
        conn = self.db.connection()
        table = attr_table(code)
        from db.introspect import table_columns

        columns = table_columns(conn, table)
        extras = [
            column for column in
            ("comment", "manufacturer", "operator", "ownership_type")
            if column in columns
        ]
        select = "id, value_text" + "".join(f", {name}" for name in extras)
        rows = conn.execute(
            f"SELECT {select} FROM {table}"  # sql-safe: колонки из схемы
            " WHERE valid_to IS NULL ORDER BY value_text"
        ).fetchall()
        result: list[dict] = []
        for row in rows:
            item = {
                "value_id": int(row["id"]),
                "code": code,
                "title": ATTRS.get(code, code),
                "value": str(row["value_text"]),
                "applies": applies_types(conn, code, int(row["id"])),
            }
            for name in extras:
                item[name] = str(row[name] or "")
            result.append(item)
        return result

    def _repoint_records(
        self, conn, code: str, old_id: int, new_id: int
    ) -> int:
        """Переводит актуальные записи со старого номера значения на новый."""
        moved = 0
        for entity, mapping in FIELD_ATTRS.items():
            fields = [name for name, value in mapping.items() if value == code]
            if not fields:
                continue
            if entity == "workplaces":
                table, extra = "workplaces_data", ""
            elif entity == "users":
                table, extra = "users_data", ""
            else:
                table = "devices_data"
                extra = f" AND device_type = '{ENTITY_TYPE.get(entity, '')}'"
            for field in fields:
                column = f"{field}_attr_id"
                cursor = conn.execute(
                    f"UPDATE {table} SET {column} = ?"
                    f" WHERE {column} = ? AND valid_to IS NULL" + extra,
                    (int(new_id), int(old_id)),
                )
                moved += int(cursor.rowcount or 0)
        return moved

    def _set_applies(
        self, conn, code: str, attr_id: int, types: list[str] | None
    ) -> None:
        """Записывает применимость значения к типам сущностей."""
        table = attr_table(code)
        conn.execute(
            "DELETE FROM attr_applies WHERE attr_table = ? AND attr_id = ?",
            (table, int(attr_id)),
        )
        for entity_type in types or []:
            link_value(conn, code, int(attr_id), str(entity_type))

    def _write_details(
        self, conn, table: str, attr_id: int, details: dict | None
    ) -> None:
        """Пишет дополнительные поля значения: комментарий, производитель…"""
        if not details:
            return
        from db.introspect import table_columns

        existing = table_columns(conn, table)
        updates = [
            column for column in ATTR_EXTRA_COLUMNS
            if column in details and column in existing
        ]
        if not updates:
            return
        values = [str(details.get(column) or "").strip()[:300] or None
                  for column in updates]
        conn.execute(
            f"UPDATE {table} SET "
            + ", ".join(f"{column} = ?" for column in updates)
            + " WHERE id = ?",
            (*values, int(attr_id)),
        )

    def add_code(self, code: str, value: str,
                 applies: list[str] | None = None,
                 user: str = "", details: dict | None = None) -> tuple[int, bool]:
        """Добавляет значение в справочник. Возвращает (id, создано ли)."""
        if code not in ATTRS:
            raise ValidationError("code", f"Неизвестный справочник: {code}")
        text = str(value or "").strip()
        if not text:
            raise ValidationError("value", "Значение не может быть пустым")
        table = attr_table(code)
        moment = now_utc()
        with self.db.transaction() as conn:
            existing_rows = conn.execute(
                f"SELECT id, value_text FROM {table} WHERE valid_to IS NULL"
            ).fetchall()
            row = None
            for existing in existing_rows:
                if str(existing["value_text"] or "").strip().casefold() == text.casefold():
                    row = existing
                    break
            if row is not None:
                attr_id = int(row[0])
                if applies is not None:
                    self._set_applies(conn, code, attr_id, applies)
                self._write_details(conn, table, attr_id, details)
                return attr_id, False
            columns = ["value_text", "valid_from", "created_by"]
            params: list = [text, moment, user or None]
            from db.introspect import table_columns

            existing = table_columns(conn, table)
            if details:
                for column in ATTR_EXTRA_COLUMNS:
                    if column in details and column in existing:
                        columns.append(column)
                        params.append(str(details.get(column) or "").strip()[:300] or None)
            cursor = conn.execute(
                f"INSERT INTO {table}({', '.join(columns)})"
                f" VALUES ({', '.join('?' for _ in columns)})",
                params,
            )
            attr_id = int(cursor.lastrowid)
            self._set_applies(conn, code, attr_id, applies)
            AuditRepository.write(
                conn, table, code, "CREATE", moment, user,
                {"value": [None, text]},
            )
        return attr_id, True

    def update_code(self, code: str, attr_id: int, value: str,
                    applies: list[str] | None = None,
                    user: str = "", details: dict | None = None) -> bool:
        """Меняет текст, применимость и дополнительные поля значения."""
        if code not in ATTRS:
            raise ValidationError("code", f"Неизвестный справочник: {code}")
        text = str(value or "").strip()
        if not text:
            raise ValidationError("value", "Значение не может быть пустым")
        table = attr_table(code)
        moment = now_utc()
        with self.db.transaction() as conn:
            from db.introspect import table_columns

            columns = table_columns(conn, table)
            extras = [c for c in ATTR_EXTRA_COLUMNS if c in columns]
            select = "id, value_text, valid_from" + "".join(f", {c}" for c in extras)
            row = conn.execute(
                f"SELECT {select} FROM {table}"  # sql-safe: колонки из схемы
                " WHERE id = ? AND valid_to IS NULL",
                (int(attr_id),),
            ).fetchone()
            if row is None:
                return False
            old_text = str(row["value_text"])
            old_types = applies_types(conn, code, int(attr_id))
            new_types = old_types if applies is None else list(applies)
            old_details = {c: str(row[c] or "") for c in extras}
            new_details = dict(old_details)
            if details:
                for column in extras:
                    if column in details:
                        new_details[column] = str(details.get(column) or "").strip()[:300]
            details_changed = new_details != old_details
            if old_text == text:
                if (applies is None or sorted(new_types) == sorted(old_types)) and not details_changed:
                    return False
                if details_changed:
                    self._write_details(conn, table, int(attr_id), new_details)
                if applies is not None and sorted(new_types) != sorted(old_types):
                    self._set_applies(conn, code, int(attr_id), new_types)
                changes: dict = {}
                if sorted(new_types) != sorted(old_types):
                    changes["applies"] = [old_types, new_types]
                if details_changed:
                    changes["details"] = [old_details, new_details]
                AuditRepository.write(
                    conn, table, code, "UPDATE", moment, user, changes,
                )
                return True
            duplicate = None
            for existing in conn.execute(
                f"SELECT id, value_text FROM {table} WHERE valid_to IS NULL"
            ).fetchall():
                if int(existing["id"]) == int(attr_id):
                    continue
                if str(existing["value_text"] or "").strip().casefold() == text.casefold():
                    duplicate = existing
                    break
            if duplicate is not None:
                raise ValidationError("value", "Такое значение уже есть в справочнике")
            update_columns = ["value_text = ?"] + [
                f"{column} = ?" for column in extras
            ]
            update_params: list = [text] + [
                new_details.get(column) or None for column in extras
            ] + [int(attr_id)]
            conn.execute(
                f"UPDATE {table} SET {', '.join(update_columns)} "
                f"WHERE id = ? AND valid_to IS NULL",
                update_params,
            )
            if applies is not None and sorted(new_types) != sorted(old_types):
                self._set_applies(conn, code, int(attr_id), new_types)
            changes: dict = {"value": [old_text, text]}
            if sorted(new_types) != sorted(old_types):
                changes["applies"] = [old_types, new_types]
            if details_changed:
                changes["details"] = [old_details, new_details]
            AuditRepository.write(
                conn, table, code, "UPDATE", moment, user, changes,
            )
        logger.info("Справочник %s: %s → %s", code, old_text, text)
        return True

    def delete_code_by_id(self, code: str, attr_id: int,
                          user: str = "") -> bool:
        """Мягкое удаление значения: версия закрывается, строка остаётся."""
        if code not in ATTRS:
            raise ValidationError("code", f"Неизвестный справочник: {code}")
        table = attr_table(code)
        moment = now_utc()
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT id, value_text, valid_from FROM {table}"
                " WHERE id = ? AND valid_to IS NULL",
                (int(attr_id),),
            ).fetchone()
            if row is None:
                return False
            conn.execute(
                f"UPDATE {table} SET valid_to = ? WHERE id = ?",
                (_closing_moment(moment, str(row["valid_from"])), int(attr_id)),
            )
            self._set_applies(conn, code, int(attr_id), [])
            AuditRepository.write(
                conn, table, code, "DELETE", moment, user,
                {"value": [str(row["value_text"]), None]},
            )
        return True

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def add(self, entity: str, field: str, value: str, user: str = "") -> bool:
        """Добавляет значение. False — значение уже есть в справочнике."""
        code = self._code(entity, field)
        text = str(value or "").strip()
        if not text:
            raise ValidationError("value", "Значение не может быть пустым")
        entity_type = ENTITY_TYPE.get(str(entity), "")
        moment = now_utc()
        with self.db.transaction() as conn:
            exists = conn.execute(
                f"SELECT id FROM {attr_table(code)}"
                " WHERE value_text = ? AND valid_to IS NULL",
                (text,),
            ).fetchone()
            attr_id = resolve_value(conn, code, text, entity_type, user, moment)
            if exists is None:
                AuditRepository.write(
                    conn,
                    attr_table(code),
                    code,
                    "CREATE",
                    moment,
                    user,
                    {"value": [None, text]},
                )
        return exists is None

    def rename(self, old: str, new: str, entity: str, field: str,
               user: str = "") -> bool:
        """Переименовывает значение: старая версия закрывается, новая — текущая."""
        code = self._code(entity, field)
        text_old = str(old or "").strip()
        text_new = str(new or "").strip()
        if not text_new:
            raise ValidationError("value", "Значение не может быть пустым")
        if text_old == text_new:
            return False
        table = attr_table(code)
        moment = now_utc()
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT id FROM {table} WHERE value_text = ? AND valid_to IS NULL",
                (text_old,),
            ).fetchone()
            if row is None:
                return False
            attr_id = int(row[0])
            types = applies_types(conn, code, attr_id)
            conn.execute(
                f"UPDATE {table} SET valid_to = ? WHERE id = ?", (moment, attr_id)
            )
            conn.execute(
                "DELETE FROM attr_applies WHERE attr_table = ? AND attr_id = ?",
                (table, attr_id),
            )
            new_id = resolve_value(conn, code, text_new, "", user, moment)
            for entity_type in types:
                link_value(conn, code, new_id, entity_type)
            AuditRepository.write(
                conn, table, code, "UPDATE", moment, user,
                {"value": [text_old, text_new]},
            )
        logger.info("Справочник %s: %s → %s", code, text_old, text_new)
        return True

    def delete(self, entity: str, field: str, value: str, user: str = "") -> bool:
        """Закрывает версию значения: запись остаётся в истории."""
        code = self._code(entity, field)
        text = str(value or "").strip()
        table = attr_table(code)
        moment = now_utc()
        with self.db.transaction() as conn:
            existing_rows = conn.execute(
                f"SELECT id, value_text FROM {table} WHERE valid_to IS NULL"
            ).fetchall()
            row = None
            for existing in existing_rows:
                if str(existing["value_text"] or "").strip().casefold() == text.casefold():
                    row = existing
                    break
            if row is None:
                return False
            attr_id = int(row[0])
            conn.execute(
                f"UPDATE {table} SET valid_to = ? WHERE id = ?", (moment, attr_id)
            )
            conn.execute(
                "DELETE FROM attr_applies WHERE attr_table = ? AND attr_id = ?",
                (table, attr_id),
            )
            AuditRepository.write(
                conn, table, code, "DELETE", moment, user,
                {"value": [text, None]},
            )
        return True


def _field_map(entity: str) -> dict[str, str]:
    """Поле сущности → код атрибута (только известные поля)."""
    from db.attrs import FIELD_ATTRS

    known = field_map(entity) if entity in FIELDS else {}
    return {
        field: code
        for field, code in FIELD_ATTRS.get(entity, {}).items()
        if field in known
    }
