"""
Базовый репозиторий сущностей с историей SCD Type 2.

Правила записи одинаковы для всех таблиц:
  * создание — одна строка с valid_from = сейчас и valid_to = NULL;
  * изменение — в одной транзакции закрыть текущую версию и вставить новую;
  * удаление — закрыть текущую версию, новую не вставлять (soft-delete);
  * пустой diff — версия не создаётся, возвращается «без изменений».

valid_to закрываемой версии всегда равен valid_from новой: интервалы
[valid_from, valid_to) стыкуются без дыр и пересечений.

Справочные поля (kind="reference", например ответственный пользователь)
проверяются на существование актуальной версии в своей таблице.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime

from db.attrs import (
    ENTITY_TYPE,
    FIELD_ATTRS,
    REF_FIELDS,
    resolve_cartridge,
    resolve_value,
    store_record,
)
from db import keys as db_keys
from db.connection import Database
from repositories.attributes import AttributeValueRepository
from repositories.audit import AuditRepository
from repositories.statuses import allowed_codes, labels_by_code
from utils import validators
from utils.diff import diff_dicts
from utils.errors import (
    ConflictError,
    DatabaseError,
    NotFoundError,
    StaleVersionError,
    ValidationError,
)
from utils.fields import FIELDS, Field, field_map
from utils.timeutil import next_after, now_utc, to_utc_iso

logger = logging.getLogger(__name__)

#: Поля только для чтения: значение собирает представление (история связей).
READONLY_FIELDS: frozenset[str] = frozenset({"former_owner"})


class VersionedRepository:
    """Общая часть репозиториев версионных сущностей."""

    entity: str = ""
    table: str = ""
    key_field: str = ""
    label: str = "Запись"
    #: Бизнес-ключ в верхнем регистре (коды и инвентарные номера) или в нижнем (логины).
    key_upper: bool = True
    #: Префикс автоматического номера новой записи.
    key_prefix: str = "REC"
    #: Область применения статусов: у РМ и пользователей свои списки.
    STATUS_SCOPES = {"workplaces": "workplace", "users": "user"}
    #: Колонка вида устройства и его код: все виды техники лежат в devices.
    type_field: str = ""
    type_value: str = ""
    #: Таблица записи: чтение идёт из представления, запись — в таблицу.
    write_table: str = ""
    #: Колонка постоянного номера записи (device_id, user_id, workplace_id).
    entity_id_column: str = ""

    def __init__(self, database: Database, lenient_codes: bool = False):
        self.db = database
        self.lenient = bool(lenient_codes)
        self.fields: tuple[Field, ...] = FIELDS[self.entity]
        self._fields: dict[str, Field] = field_map(self.entity)
        self.columns: tuple[str, ...] = tuple(field.name for field in self.fields)
        self.reference_fields: tuple[str, ...] = tuple(
            field.name for field in self.fields if field.kind == "reference"
        )

    # ------------------------------------------------------------------ #
    #  Нормализация и проверка значений
    # ------------------------------------------------------------------ #
    def normalize_key(self, key: str) -> str:
        """Бизнес-ключ приводится к единому регистру и обрезается."""
        text = (key or "").strip()
        return text.upper() if self.key_upper else text.lower()

    def next_key(self, prefix: str | None = None) -> str:
        """Следующий свободный номер записи: префикс и число.

        prefix — префикс из настроек приложения (например, «РМ-»). Без него
        берётся key_prefix репозитория. Номер не повторяет ни одного ключа
        в таблице, даже у удалённой записи: в истории ключи остаются
        различимыми.
        """
        prefix = self.normalize_key(
            self.key_prefix if prefix is None else prefix
        ).rstrip("-_ ./")
        start = f"{prefix}-"
        numbers: list[int] = []
        for row in self.db.query(
            f"SELECT DISTINCT {self.key_field} AS key_value FROM {self.table}"
            f" WHERE {self.key_field} LIKE ?",
            (start + "%",),
        ):
            tail = str(row["key_value"])[len(start):]
            if tail.isdigit():
                numbers.append(int(tail))
        number = max(numbers, default=0) + 1
        while True:
            candidate = f"{prefix}-{number:04d}"
            used = int(
                self.db.scalar(
                    f"SELECT COUNT(*) FROM {self.table} WHERE {self.key_field} = ?",
                    (candidate,),
                    default=0,
                )
            )
            if not used:
                return candidate
            number += 1

    def clean(self, values: dict, partial: bool = False,
              draft: bool = False) -> dict:
        """Проверяет и нормализует значения полей.

        partial=True — обновление: проверяются только переданные поля,
        остальные берутся из текущей версии. draft=True — черновик:
        обязательные текстовые поля можно не заполнять.
        """
        result: dict = {}
        for name in self.columns:
            if name in READONLY_FIELDS:
                continue
            field = self._fields[name]
            if name not in values:
                if partial:
                    continue
                if name == self.key_field:
                    raise ValidationError(name, f"{field.label}: поле обязательно")
                result[name] = "active" if field.kind == "combo" else None
                continue

            raw = values[name]
            if name == self.key_field:
                result[name] = self._check_key(raw)
            elif name == "fio":
                result[name] = validators.validate_fio(raw, name)
            elif name in ("phone", "phone_number"):
                result[name] = validators.validate_phone_number(raw, name)
            elif name == "email":
                result[name] = validators.validate_email(raw, name)
            elif name == "imei":
                result[name] = validators.validate_imei(raw, name)
            elif field.kind == "combo":
                # Код проверяется по справочнику статусов из БД.
                result[name] = validators.validate_status(
                    raw, name, validators.status_codes()
                )
            elif field.kind == "ip":
                result[name] = validators.validate_ip(raw, name)
            elif field.kind == "mac":
                result[name] = validators.validate_mac(raw, name)
            elif field.kind == "date":
                result[name] = validators.normalize_date(raw, name, field.label)
            elif field.kind == "month":
                result[name] = validators.normalize_month(raw, name, field.label)
            elif field.kind == "int":
                result[name] = validators.validate_positive_int(
                    raw, name, field.label, max_value=1_000_000
                )
            elif field.kind == "float":
                result[name] = validators.validate_positive_float(
                    raw, name, field.label, max_value=10_000.0
                )
            elif field.kind == "reference":
                result[name] = validators.validate_text(raw, name, field.label,
                                                        field.max_len or 32)
            else:
                result[name] = validators.validate_text(
                    raw, name, field.label, field.max_len,
                    field.required and not draft,
                )

        if not partial and self.key_field not in result:
            raise ValidationError(
                self.key_field, f"{self._fields[self.key_field].label}: поле обязательно"
            )
        return result

    def _check_key(self, raw: str) -> str:
        """Проверка бизнес-ключа по типу сущности."""
        if self.entity == "workplaces":
            return validators.validate_workplace_code(raw, self.lenient)
        if self.entity == "users":
            return validators.validate_login(raw)
        return validators.validate_inventory_no(raw, self.lenient)

    @property
    def status_scope(self) -> str:
        """Область применения статусов для этой сущности."""
        return self.STATUS_SCOPES.get(self.entity, "equipment")

    def _validate_status(self, conn: sqlite3.Connection, values: dict) -> None:
        """Статус должен быть применим к объекту из справочника.

        «На складе» — техника, «Уволен» — сотрудник: статус не из своей
        области сохранить нельзя.
        """
        code = str(values.get("status") or "")
        if not code:
            return
        allowed = allowed_codes(conn, self.status_scope)
        if allowed is None or code in allowed:
            return
        labels = labels_by_code(conn)
        raise ValidationError(
            "status",
            f"Статус «{labels.get(code, code)}» не применим к объекту «{self.label}»."
            " Допустимые: " + ", ".join(sorted(labels.get(item, item) for item in allowed)),
        )

    def _validate_references(self, conn: sqlite3.Connection, values: dict) -> None:
        """Существование связанных записей справочников (сейчас — пользователи)."""
        for name in self.reference_fields:
            value = values.get(name)
            if not value:
                continue
            if self._fields[name].reference == "users":
                validators.validate_user_exists(conn, str(value))

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def _type_filter(self, alias: str = "") -> tuple[str, list]:
        """Условие по виду устройства (пусто, если вид не задан)."""
        if not self.type_field or not self.type_value:
            return "", []
        prefix = f"{alias}." if alias else ""
        return f" AND {prefix}{self.type_field} = ?", [self.type_value]

    def _current_row(self, conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
        extra, extra_params = self._type_filter()
        return conn.execute(
            f"SELECT * FROM {self.table} WHERE {self.key_field} = ? AND valid_to IS NULL"
            + extra,
            [key] + extra_params,
        ).fetchone()

    def get_current(self, key: str) -> dict | None:
        """Актуальная версия записи или None."""
        row = self._current_row(self.db.connection(), self.normalize_key(key))
        return dict(row) if row else None

    def get_current_by_serial(self, serial: str) -> dict | None:
        """Актуальная версия записи по серийному номеру (или None)."""
        text = str(serial or "").strip()
        if not text:
            return None
        extra, extra_params = self._type_filter()
        row = self.db.query_one(
            f"SELECT * FROM {self.table} WHERE serial_no = ? AND valid_to IS NULL"
            + extra,
            [text] + extra_params,
        )
        return dict(row) if row else None

    def get_at(self, key: str, moment: str | datetime) -> dict | None:
        """Версия, действовавшая на указанный момент (UTC)."""
        stamp = moment if isinstance(moment, str) else to_utc_iso(moment)
        extra, extra_params = self._type_filter()
        row = self.db.query_one(
            f"SELECT * FROM {self.table}"
            f" WHERE {self.key_field} = ? AND valid_from <= ?"
            " AND (valid_to IS NULL OR valid_to > ?)" + extra +
            " ORDER BY valid_from DESC LIMIT 1",
            [self.normalize_key(key), stamp, stamp] + extra_params,
        )
        return dict(row) if row else None

    def get_history(self, key: str) -> list[dict]:
        """Все версии записи, новые сверху."""
        extra, extra_params = self._type_filter()
        rows = self.db.query(
            f"SELECT * FROM {self.table} WHERE {self.key_field} = ?" + extra +
            " ORDER BY valid_from DESC",
            [self.normalize_key(key)] + extra_params,
        )
        return [dict(row) for row in rows]

    def _filter_condition(
        self, name: str, value: str, field: Field | None = None
    ) -> tuple[str, list] | None:
        """Условие фильтра по полю: текст — без учёта регистра, число — как число.

        Для числового поля можно задать оператор прямо в значении: «>5000»,
        «<1000», «>=10», «<=20», «=16». Без оператора — равно.
        """
        text = str(value or "").strip()
        if not text:
            return None
        operand = text
        operator = ""
        for candidate in (">=", "<=", ">", "<", "="):
            if text.startswith(candidate):
                operator = candidate
                operand = text[len(candidate):].strip()
                break
        numeric = bool(field is not None and field.kind in ("int", "float"))
        if numeric or operator:
            try:
                number = float(operand.replace(",", "."))
            except ValueError:
                number = None
            if number is not None:
                sql_op = operator or "="
                return (
                    f"CAST({name} AS REAL) {sql_op} ?",
                    [number],
                )
        return (
            f"cf(CAST({name} AS TEXT)) LIKE ?",
            [f"%{text.casefold()}%"],
        )

    def list_current(
        self,
        search: str = "",
        status: str = "",
        limit: int | None = None,
        filters: dict | None = None,
    ) -> list[dict]:
        """Актуальные версии с поиском по всем полям.

        filters — значения отдельных полей: {поле: значение}. Каждое условие
        сужает выборку (И): выбрали модель, затем процессор — в списке
        остаются только записи с обоими значениями. Неизвестное поле из
        фильтра игнорируется. Поиск и текстовые фильтры не зависят от
        регистра, в том числе для кириллицы.
        """
        extra, params = self._type_filter()
        # Черновики хранятся отдельно: в обычных списках их нет.
        sql = (
            f"SELECT * FROM {self.table} WHERE valid_to IS NULL"
            " AND IFNULL(is_draft, 0) = 0" + extra
        )

        text = (search or "").strip()
        if text:
            like = f"%{text.casefold()}%"
            conditions = " OR ".join(
                f"cf(CAST({name} AS TEXT)) LIKE ?" for name in self.columns
            )
            sql += f" AND ({conditions})"
            params.extend([like] * len(self.columns))

        if status:
            sql += " AND status = ?"
            params.append(status)

        for name, value in (filters or {}).items():
            if name not in self.columns:
                continue
            condition = self._filter_condition(name, value, self._fields.get(name))
            if condition is None:
                continue
            clause, values = condition
            sql += f" AND {clause}"
            params.extend(values)

        sql += f" ORDER BY {self.key_field}"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))

        return [dict(row) for row in self.db.query(sql, params)]

    def count_current(self) -> int:
        """Число актуальных записей."""
        extra, extra_params = self._type_filter()
        return int(
            self.db.scalar(
                f"SELECT COUNT(*) FROM {self.table} WHERE valid_to IS NULL"
                " AND IFNULL(is_draft, 0) = 0" + extra,
                extra_params,
                default=0,
            )
        )

    def list_keys(self) -> list[str]:
        """Ключи всех актуальных записей."""
        extra, extra_params = self._type_filter()
        rows = self.db.query(
            f"SELECT {self.key_field} FROM {self.table} WHERE valid_to IS NULL"
            " AND IFNULL(is_draft, 0) = 0"
            + extra + f" ORDER BY {self.key_field}",
            extra_params,
        )
        return [str(row[0]) for row in rows]

    def distinct_values(self, column: str, limit: int = 200,
                        filters: dict | None = None) -> list[dict]:
        """Значения поля в актуальных записях: [{value, total}].

        Нужны для выпадающих списков поиска: значения одного поля зависят
        от выбранных значений в других полях (filters), но не от выбора в
        самом этом поле. column берётся только из описания полей сущности,
        не из ввода пользователя.
        """
        if column not in self.columns:
            raise ValidationError(column, "Неизвестное поле записи")
        conditions = [
            "valid_to IS NULL",
            "IFNULL(is_draft, 0) = 0",
            f"{column} IS NOT NULL",
            f"TRIM(CAST({column} AS TEXT)) <> ''",
        ]
        extra, params = self._type_filter()
        if extra:
            conditions.append(extra.replace(" AND ", ""))
        for name, value in (filters or {}).items():
            if name not in self.columns or name == column:
                continue
            condition = self._filter_condition(name, value, self._fields.get(name))
            if condition is None:
                continue
            clause, values = condition
            conditions.append(clause)
            params.extend(values)
        params.append(int(limit))
        rows = self.db.query(
            f"SELECT {column} AS value, COUNT(*) AS total FROM {self.table}"
            f" WHERE " + " AND ".join(conditions)
            + f" GROUP BY {column} ORDER BY total DESC, value LIMIT ?",
            params,
        )
        return [
            {"value": str(row["value"]), "total": int(row["total"])}
            for row in rows
        ]

    def known_values(self, column: str, limit: int = 200,
                     filters: dict | None = None) -> list[dict]:
        """Значения поля: из записей и из справочника значений.

        Значение, добавленное кнопкой «…» и ещё нигде не использованное,
        тоже попадает в список — с числом записей 0. При заданных условиях
        (filters) списки не разбавляются: остаются только подходящие
        значения, иначе выбор вёл бы к пустой таблице.
        """
        items = self.distinct_values(column, limit, filters)
        if filters:
            return items
        seen = {item["value"] for item in items}
        extra = AttributeValueRepository(self.db).list_values(self.entity, column)
        for value in extra:
            if value in seen:
                continue
            items.append({"value": value, "total": 0})
        return items[:limit]

    def remember_value(self, column: str, value: str, user: str = "") -> bool:
        """Сохраняет значение атрибута в справочник значений."""
        if column not in self.columns:
            raise ValidationError(column, "Неизвестное поле записи")
        return AttributeValueRepository(self.db).add(
            self.entity, column, str(value), user
        )

    # ------------------------------------------------------------------ #
    #  Запись
    # ------------------------------------------------------------------ #
    def create(self, entity: dict | None = None, user: str = "",
               draft: bool = False, **values) -> int:
        """Создаёт первую версию записи. Возвращает row_id."""
        data = dict(entity or {})
        data.update(values)
        if draft and not str(data.get(self.key_field) or "").strip():
            data[self.key_field] = self.next_key()
        cleaned = self.clean(data, draft=draft)
        cleaned["is_draft"] = 1 if draft else 0
        key = cleaned[self.key_field]
        moment = now_utc()
        diff_columns = tuple(self.columns) + ("is_draft",)
        diff = diff_dicts(None, cleaned, diff_columns)

        with self.db.transaction() as conn:
            validators.validate_unique_current(
                conn,
                self.table,
                self.key_field,
                key,
                field=self.key_field,
                message=f"{self.label} «{key}» уже есть в актуальных записях",
            )
            if "serial_no" in self.columns:
                serial = str(cleaned.get("serial_no") or "").strip()
                if serial:
                    duplicate = None
                    for device in conn.execute(
                        "SELECT serial_no FROM devices WHERE valid_to IS NULL"
                    ).fetchall():
                        if str(device["serial_no"] or "").strip().casefold() == serial.casefold():
                            duplicate = device
                            break
                    if duplicate is not None:
                        raise ValidationError(
                            "serial_no",
                            f"Серийный номер «{serial}» уже используется",
                        )
            self._validate_references(conn, cleaned)
            self._validate_status(conn, cleaned)
            row_id = self._insert_version(conn, cleaned, moment, user)
            # Каждый атрибут пишется в свою таблицу attr_<код>.
            store_record(conn, self.entity, cleaned, user, moment)
            AuditRepository.write(conn, self.table, key, "CREATE", moment, user, diff)
        logger.info("Создана запись %s %s (row_id=%s)", self.table, key, row_id)
        return row_id

    def update(
        self,
        business_key: str,
        changes: dict,
        user: str = "",
        expected_valid_from: str | None = None,
        draft: bool | None = None,
    ) -> tuple[int, bool]:
        """Изменяет запись по SCD2. Возвращает (row_id, были ли изменения).

        expected_valid_from — версия, которую открыл пользователь. Сверка идёт
        внутри транзакции: если запись уже изменили, сохранение отменяется и
        правка не затирает чужую. draft=True — сохранить как черновик,
        draft=False — снять признак черновика, None — не менять его.
        """
        key = self.normalize_key(business_key)
        prepared = dict(changes)
        # Бизнес-ключ меняется не правкой, а созданием новой записи.
        prepared.pop(self.key_field, None)
        cleaned = self.clean(prepared, partial=True, draft=bool(draft))

        with self.db.transaction() as conn:
            current = self._current_row(conn, key)
            if current is None:
                raise NotFoundError(f"{self.label} «{key}» не найдена")

            if (
                expected_valid_from
                and str(current["valid_from"]) != str(expected_valid_from)
            ):
                raise StaleVersionError(
                    f"{self.label} «{key}» изменена другим пользователем после "
                    "того, как вы её открыли. Перечитайте запись и повторите правку.",
                    expected=str(expected_valid_from),
                    actual=str(current["valid_from"]),
                )

            before = dict(current)
            merged = {name: before.get(name) for name in self.columns}
            merged["is_draft"] = int(before.get("is_draft") or 0)
            merged.update(cleaned)
            if draft is not None:
                merged["is_draft"] = 1 if draft else 0

            diff_columns = tuple(self.columns) + ("is_draft",)
            diff = diff_dicts(before, merged, diff_columns)
            if not diff:
                return int(current["row_id"]), False

            self._validate_references(conn, merged)
            self._validate_status(conn, merged)
            if "serial_no" in self.columns and "serial_no" in cleaned:
                serial = str(cleaned.get("serial_no") or "").strip()
                if serial:
                    duplicate = None
                    for device in conn.execute(
                        "SELECT row_id, serial_no FROM devices WHERE valid_to IS NULL"
                    ).fetchall():
                        if int(device["row_id"]) == int(current["row_id"]):
                            continue
                        if str(device["serial_no"] or "").strip().casefold() == serial.casefold():
                            duplicate = device
                            break
                    if duplicate is not None:
                        raise ValidationError(
                            "serial_no",
                            f"Серийный номер «{serial}» уже используется",
                        )
            moment = next_after(str(current["valid_from"]))
            self._close_version(conn, int(current["row_id"]), moment)
            row_id = self._insert_version(conn, merged, moment, user)
            # Каждый атрибут пишется в свою таблицу attr_<код>.
            store_record(conn, self.entity, merged, user, moment)
            AuditRepository.write(conn, self.table, key, "UPDATE", moment, user, diff)

        logger.info("Обновлена запись %s %s: %s", self.table, key, sorted(diff))
        return row_id, True

    def mass_update(
        self,
        keys: list,
        changes: dict,
        user: str = "",
    ) -> list[tuple[str, bool]]:
        """Массовое изменение нескольких записей в одной транзакции.

        Все ключи обновляются одним полем/набором полей; если хотя бы один
        ключ не найден или новое значение конфликтует, вся транзакция
        откатывается и исключение выбрасывается. Возвращает список
        (ключ, были_ли_изменения).
        """
        result: list[tuple[str, bool]] = []
        cleaned_changes = dict(changes or {})
        cleaned_changes.pop(self.key_field, None)
        # Пустые значения не затирают текущие.
        for name in list(cleaned_changes):
            value = cleaned_changes[name]
            if value is None or str(value).strip() == "":
                del cleaned_changes[name]
        if not cleaned_changes:
            return [(str(k), False) for k in keys]

        author = user or self.user
        with self.db.transaction() as conn:
            for business_key in keys:
                key = self.normalize_key(business_key)
                current = self._current_row(conn, key)
                if current is None:
                    raise NotFoundError(f"{self.label} «{key}» не найдена")
                cleaned = self.clean(cleaned_changes, partial=True, draft=False)
                before = dict(current)
                merged = {name: before.get(name) for name in self.columns}
                merged["is_draft"] = int(before.get("is_draft") or 0)
                merged.update(cleaned)
                diff_columns = tuple(self.columns) + ("is_draft",)
                diff = diff_dicts(before, merged, diff_columns)
                if not diff:
                    result.append((key, False))
                    continue
                self._validate_references(conn, merged)
                self._validate_status(conn, merged)
                if "serial_no" in self.columns and "serial_no" in cleaned:
                    serial = str(cleaned.get("serial_no") or "").strip()
                    if serial:
                        row = conn.execute(
                            "SELECT 1 FROM devices WHERE "
                            "LOWER(TRIM(COALESCE(serial_no, ''))) = LOWER(?) "
                            "AND valid_to IS NULL AND inventory_no <> ?",
                            (serial, key),
                        ).fetchone()
                        if row is not None:
                            raise ValidationError(
                                "serial_no",
                                f"Серийный номер «{serial}» уже используется",
                            )
                moment = next_after(str(current["valid_from"]))
                self._close_version(conn, int(current["row_id"]), moment)
                row_id = self._insert_version(conn, merged, moment, author)
                store_record(conn, self.entity, merged, author, moment)
                AuditRepository.write(conn, self.table, key, "UPDATE", moment, author, diff)
                result.append((key, True))
        return result

    def soft_delete(self, business_key: str, user: str = "") -> None:
        """Удаление: статус «Удалён» и закрытие версии, без удаления строки.

        Физически запись остаётся в БД: её видно в истории и в выгрузке за
        прошлые периоды. В списках, карточках и поиске её уже нет: они читают
        только актуальные версии (valid_to IS NULL).
        """
        key = self.normalize_key(business_key)
        with self.db.transaction() as conn:
            current = self._current_row(conn, key)
            if current is None:
                raise NotFoundError(f"{self.label} «{key}» не найдена")
            moment = next_after(str(current["valid_from"]))
            conn.execute(
                f"UPDATE {self.data_table} SET valid_to = ?, status = ?"
                " WHERE row_id = ? AND valid_to IS NULL",
                (moment, validators.STATUS_DELETED, int(current["row_id"])),
            )
            AuditRepository.write(
                conn,
                self.table,
                key,
                "DELETE",
                moment,
                user,
                {"status": [current["status"], validators.STATUS_DELETED]},
            )
        logger.info("Запись %s %s помечена удалённой", self.table, key)

    # ------------------------------------------------------------------ #
    #  Служебные операции записи
    # ------------------------------------------------------------------ #
    @property
    def data_table(self) -> str:
        """Таблица для записи: у нормализованных сущностей она отдельная."""
        return self.write_table or self.table

    def _close_version(self, conn: sqlite3.Connection, row_id: int, moment: str) -> None:
        """Ставит valid_to текущей версии."""
        conn.execute(
            f"UPDATE {self.data_table} SET valid_to = ?"
            " WHERE row_id = ? AND valid_to IS NULL",
            (moment, int(row_id)),
        )

    def _entity_id(self, conn: sqlite3.Connection, values: dict) -> int:
        """Постоянный номер записи: старый для новых версий, 0 для новой.

        Ноль заменяется на row_id сразу после вставки: номер версии и есть
        номер первой версии записи.
        """
        key = values.get(self.key_field)
        if not key:
            return 0
        row = conn.execute(
            f"SELECT {self.entity_id_column} FROM {self.table}"
            f" WHERE {self.key_field} = ? LIMIT 1",
            (key,),
        ).fetchone()
        return int(row[0]) if row else 0

    def _row_values(
        self, conn: sqlite3.Connection, values: dict, moment: str, user: str
    ) -> tuple[list[str], list]:
        """Колонки и значения для записи версии.

        Текст любого справочного реквизита заменяется номером значения
        в attr-таблице, ссылка на пользователя — номером пользователя.
        """
        attr_map = FIELD_ATTRS.get(self.entity, {})
        ref_map = REF_FIELDS.get(self.entity, {})
        type_code = ENTITY_TYPE.get(self.entity, "")
        columns: list[str] = []
        params: list = []
        if self.type_field and self.type_value:
            columns.append(self.type_field)
            params.append(self.type_value)
        if self.entity_id_column:
            columns.append(self.entity_id_column)
            params.append(self._entity_id(conn, values))
        for name in self.columns:
            if name in READONLY_FIELDS:
                continue
            raw = values.get(name)
            if name in ref_map:
                # Ссылка на пользователя: хранится номер пользователя.
                columns.append(ref_map[name])
                params.append(
                    db_keys.user_id(conn, str(raw or ""), required=False)
                )
            elif name in attr_map:
                text = "" if raw is None else str(raw).strip()
                value = (
                    resolve_value(conn, attr_map[name], text, type_code, user, moment)
                    if text else None
                )
                columns.append(f"{name}_attr_id")
                params.append(value)
            elif self.entity == "printers" and name == "cartridge_model":
                # Картридж принтера хранится ссылкой на таблицу cartridges.
                text = "" if raw is None else str(raw).strip()
                columns.append("cartridge_id")
                params.append(
                    resolve_cartridge(conn, text, user, moment) if text else None
                )
            else:
                columns.append(name)
                params.append(raw)
        columns.append("is_draft")
        params.append(1 if values.get("is_draft") else 0)
        columns += ["valid_from", "valid_to", "created_by"]
        params += [moment, None, user]
        return columns, params

    def _insert_version(
        self,
        conn: sqlite3.Connection,
        values: dict,
        moment: str,
        user: str,
    ) -> int:
        """Вставляет новую версию записи."""
        columns, params = self._row_values(conn, values, moment, user)
        placeholders = ", ".join("?" for _ in columns)
        sql = (
            f"INSERT INTO {self.data_table} ({', '.join(columns)})"
            f" VALUES ({placeholders})"
        )
        try:
            cursor = conn.execute(sql, params)
        except sqlite3.IntegrityError as exc:
            raise ConflictError(self._humanize(exc, values)) from exc
        if cursor.lastrowid is None:
            raise DatabaseError(
                f"Не удалось получить ID новой записи таблицы {self.data_table}"
            )
        row_id = int(cursor.lastrowid)
        if self.entity_id_column:
            conn.execute(
                f"UPDATE {self.data_table} SET {self.entity_id_column} = ?"
                f" WHERE row_id = ? AND {self.entity_id_column} = 0",
                (row_id, row_id),
            )
        return row_id

    def _humanize(self, exc: sqlite3.IntegrityError, values: dict) -> str:
        """Технический текст ошибки SQLite → понятное сообщение."""
        text = str(exc)
        key = values.get(self.key_field, "")
        if "UNIQUE constraint failed" in text and self.table in text:
            return f"{self.label} «{key}» уже существует в актуальной версии"
        if "CHECK constraint failed" in text:
            return (
                "Нарушено ограничение данных: проверьте числа (ОЗУ, диск, "
                "диагональ) и интервал действия версии"
            )
        return f"Ошибка сохранения {self.label}: {text}"

    # ------------------------------------------------------------------ #
    #  Хелперы
    # ------------------------------------------------------------------ #
    def as_dict(self, row: sqlite3.Row | dict | None) -> dict | None:
        """Строка sqlite3 → обычный словарь."""
        if row is None:
            return None
        return dict(row)

    def escape_like(self, text: str) -> str:
        """Экранирование спецсимволов LIKE."""
        return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
