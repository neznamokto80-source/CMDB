"""
Справочник моделей техники.

Модель хранит тип раздела и характеристики, которые одинаковы у всех
устройств этой модели: диагональ, процессор, диск, дату производства и срок
гарантии. Дата гарантии не хранится отдельно: она считается как дата
производства плюс срок в месяцах.

Справочник меняет администратор. Заполнение уже созданных устройств
доступно тем, кто может менять технику: пустые поля карточки заполняются из
справочника, заполненные значения не затираются. Каждое устройство
обновляется через репозиторий SCD2: остаются история версий и аудит.
"""
from __future__ import annotations

import logging

from db.connection import Database
from repositories.audit import AuditRepository
from utils import validators
from utils.access import can_admin, can_edit
from utils.errors import AccessDeniedError, CmdbError, NotFoundError, ValidationError
from utils.fields import ENTITY_EQUIPMENT_TYPE
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

#: Поля устройства, которые заполняются из справочника моделей.
FILL_FIELDS: tuple[str, ...] = (
    "diagonal",
    "cpu",
    "disk_gb",
    "manufacture_date",
    "warranty_until",
)

#: Сущность раздела → тип оборудования.
DEVICE_TYPES: dict[str, str] = dict(ENTITY_EQUIPMENT_TYPE)

#: Тип оборудования → сущность раздела.
ENTITY_BY_TYPE: dict[str, str] = {
    value: key for key, value in DEVICE_TYPES.items()
}

#: Все разделы техники в порядке меню.
EQUIPMENT_ENTITIES: tuple[str, ...] = (
    "computers",
    "laptops",
    "printers",
    "monitors",
    "phones",
)


def _is_empty(value) -> bool:
    """Пустое ли значение поля устройства."""
    if value is None:
        return True
    return str(value).strip() == ""


class ModelService:
    """Справочник моделей и заполнение устройств по моделям."""

    def __init__(self, database: Database, user: str = "",
                 role: str | None = None):
        self.db = database
        self.user = user or "system"
        self._role = role

    # ------------------------------------------------------------------ #
    #  Права
    # ------------------------------------------------------------------ #
    def _role_value(self) -> str:
        """Роль пользователя; для сервисных вызовов без роли — админ."""
        return self._role if self._role is not None else "admin"

    def _require_admin(self) -> None:
        """Правка справочника моделей — только администратор."""
        if not can_admin(self._role_value()):
            raise AccessDeniedError(
                "Недостаточно прав: справочник моделей меняет только администратор"
            )

    def _require_edit(self) -> None:
        """Заполнение устройств — тот, кто может менять технику."""
        if not can_edit(self._role_value()):
            raise AccessDeniedError(
                "Недостаточно прав: роль не разрешает менять технику"
            )

    # ------------------------------------------------------------------ #
    #  Проверка полей
    # ------------------------------------------------------------------ #
    @staticmethod
    def _clean_model(value) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValidationError("model", "Модель: поле обязательно")
        if len(text) > 100:
            raise ValidationError("model", "Модель: не длиннее 100 символов")
        if any(ord(char) < 32 and char not in "\t\n\r" for char in text):
            raise ValidationError("model", "Модель: недопустимые символы")
        return text

    @staticmethod
    def _clean_type(value) -> str:
        return validators.validate_equipment_type(value)

    @staticmethod
    def _clean_months(value) -> int:
        if value is None or str(value).strip() == "":
            return 12
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                "warranty_months", "Срок гарантии: нужно целое число месяцев"
            ) from exc
        if number < 0:
            raise ValidationError(
                "warranty_months", "Срок гарантии: число месяцев не может быть меньше нуля"
            )
        if number > 600:
            raise ValidationError(
                "warranty_months", "Срок гарантии: слишком большое число месяцев"
            )
        return number

    @classmethod
    def _clean_fields(cls, values: dict) -> dict:
        """Проверяет и нормализует поля модели."""
        model = cls._clean_model(values.get("model"))
        device_type = cls._clean_type(values.get("device_type"))
        diagonal = validators.validate_positive_float(
            values.get("diagonal"), "diagonal", "Диагональ", max_value=1000.0
        )
        cpu = validators.validate_text(
            values.get("cpu"), "cpu", "Процессор", 100
        )
        disk_gb = validators.validate_positive_int(
            values.get("disk_gb"), "disk_gb", "Диск, ГБ", max_value=1_000_000
        )
        manufacture_date = validators.normalize_month(
            values.get("manufacture_date"), "manufacture_date", "Дата производства"
        )
        warranty_months = cls._clean_months(values.get("warranty_months"))
        comment = validators.validate_text(
            values.get("comment"), "comment", "Комментарий", 300
        )
        return {
            "model": model,
            "device_type": device_type,
            "diagonal": diagonal,
            "cpu": cpu,
            "disk_gb": disk_gb,
            "manufacture_date": manufacture_date,
            "warranty_months": warranty_months,
            "comment": comment,
        }

    # ------------------------------------------------------------------ #
    #  Чтение
    # ------------------------------------------------------------------ #
    def _cartridge_names(self, conn, model_id: int) -> list[str]:
        """Модели картриджей, совместимых с моделью принтера."""
        rows = conn.execute(
            "SELECT c.model FROM device_model_cartridges dc"
            " JOIN cartridges c ON c.cartridge_id = dc.cartridge_id"
            " WHERE dc.model_id = ? AND c.deleted = 0"
            " ORDER BY c.model",
            (int(model_id),),
        ).fetchall()
        return [str(row[0]) for row in rows]

    def _all_cartridges(self, conn) -> dict[int, list[str]]:
        rows = conn.execute(
            "SELECT dc.model_id, c.model"
            " FROM device_model_cartridges dc"
            " JOIN cartridges c ON c.cartridge_id = dc.cartridge_id"
            " WHERE c.deleted = 0"
            " ORDER BY c.model"
        ).fetchall()
        result: dict[int, list[str]] = {}
        for row in rows:
            result.setdefault(int(row[0]), []).append(str(row[1]))
        return result

    def _row_to_dict(self, row, cartridges: list[str]) -> dict:
        item = dict(row)
        item["warranty_until"] = validators.warranty_until_from(
            item.get("manufacture_date"), item.get("warranty_months")
        )
        item["type_label"] = validators.EQUIPMENT_LABELS.get(
            str(item.get("device_type") or ""), str(item.get("device_type") or "")
        )
        item["cartridges"] = list(cartridges)
        item["cartridges_text"] = ", ".join(cartridges)
        return item

    def list_models(self, device_type: str = "", search: str = "") -> list[dict]:
        """Активные модели справочника с вычисленной датой гарантии."""
        sql = "SELECT * FROM device_models WHERE deleted = 0"
        params: list = []
        text_type = str(device_type or "").strip().lower()
        if text_type:
            sql += " AND device_type = ?"
            params.append(self._clean_type(text_type))
        query = str(search or "").strip().casefold()
        sql += " ORDER BY model"
        conn = self.db.connection()
        cartridges = self._all_cartridges(conn)
        rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = self._row_to_dict(row, cartridges.get(int(row["model_id"]), []))
            if query:
                haystack = " ".join(
                    str(item.get(key) or "")
                    for key in (
                        "model", "type_label", "cpu", "manufacture_date",
                        "cartridges_text", "comment",
                    )
                ).casefold()
                if query not in haystack:
                    continue
            result.append(item)
        return result

    def get_model(self, model_id: int) -> dict | None:
        """Модель по номеру или None."""
        conn = self.db.connection()
        row = conn.execute(
            "SELECT * FROM device_models WHERE model_id = ? AND deleted = 0",
            (int(model_id),),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_dict(row, self._cartridge_names(conn, int(model_id)))

    def find_model(self, model: str, device_type: str = "") -> dict | None:
        """Активная модель по названию (без учёта регистра)."""
        text = str(model or "").strip()
        if not text:
            return None
        conn = self.db.connection()
        row = conn.execute(
            "SELECT * FROM device_models WHERE deleted = 0 AND cf(model) = ?"
            " ORDER BY model_id LIMIT 1",
            (text.casefold(),),
        ).fetchone()
        if row is None:
            return None
        if device_type:
            expected = self._clean_type(device_type)
            if str(row["device_type"]) != expected:
                return None
        return self._row_to_dict(
            row, self._cartridge_names(conn, int(row["model_id"]))
        )

    def model_names(self, entity_or_type: str = "") -> list[str]:
        """Названия моделей для подсказок в форме устройства."""
        code = str(entity_or_type or "").strip()
        if not code:
            return [item["model"] for item in self.list_models()]
        device_type = DEVICE_TYPES.get(code, code)
        try:
            items = self.list_models(device_type)
        except ValidationError:
            return []
        return [str(item["model"]) for item in items]

    def compatible_cartridges(self, model_id: int) -> list[str]:
        """Список совместимых картриджей модели принтера."""
        return self._cartridge_names(self.db.connection(), int(model_id))

    def compatible_cartridges_for_model(self, model: str,
                                        device_type: str = "printer") -> list[str]:
        item = self.find_model(model, device_type)
        if item is None:
            return []
        return list(item.get("cartridges") or [])

    # ------------------------------------------------------------------ #
    #  Запись справочника
    # ------------------------------------------------------------------ #
    def _check_unique(self, conn, model: str, exclude_id: int | None = None) -> None:
        rows = conn.execute(
            "SELECT model_id FROM device_models WHERE deleted = 0 AND cf(model) = ?",
            (model.casefold(),),
        ).fetchall()
        for row in rows:
            if exclude_id is None or int(row[0]) != int(exclude_id):
                raise ValidationError(
                    "model", f"Модель «{model}» уже есть в справочнике"
                )

    def _resolve_cartridge_ids(self, conn, names, user: str, moment: str) -> list[int]:
        """Номера моделей картриджей; отсутствующая модель создаётся."""
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in names or []:
            text = str(raw or "").strip()[:100]
            if not text or text.casefold() in seen:
                continue
            seen.add(text.casefold())
            cleaned.append(text)
        ids: list[int] = []
        for name in cleaned:
            row = conn.execute(
                "SELECT cartridge_id FROM cartridges"
                " WHERE deleted = 0 AND cf(model) = ? ORDER BY cartridge_id LIMIT 1",
                (name.casefold(),),
            ).fetchone()
            if row is not None:
                cartridge_id = int(row[0])
            else:
                cursor = conn.execute(
                    "INSERT INTO cartridges(model, printer_model, comment,"
                    " created_at, created_by, deleted) VALUES (?, '', '', ?, ?, 0)",
                    (name, moment, user),
                )
                cartridge_id = int(cursor.lastrowid)
            if cartridge_id not in ids:
                ids.append(cartridge_id)
        return ids

    def _store_model_cartridges(
        self, conn, model_id: int, names, user: str, moment: str
    ) -> list[int]:
        cartridge_ids = self._resolve_cartridge_ids(conn, names, user, moment)
        conn.execute(
            "DELETE FROM device_model_cartridges WHERE model_id = ?",
            (int(model_id),),
        )
        for cartridge_id in cartridge_ids:
            conn.execute(
                "INSERT OR IGNORE INTO device_model_cartridges"
                " (model_id, cartridge_id, created_at, created_by)"
                " VALUES (?, ?, ?, ?)",
                (int(model_id), int(cartridge_id), moment, user),
            )
        return cartridge_ids

    def _propagate_to_printers(
        self, conn, model: str, cartridge_ids: list[int], user: str, moment: str
    ) -> int:
        """Добавляет совместимые картриджи уже существующим принтерам модели."""
        if not cartridge_ids:
            return 0
        printers = conn.execute(
            "SELECT d.device_id FROM devices_data d"
            " JOIN attr_model m ON m.id = d.model_attr_id"
            " WHERE d.device_type = 'printer' AND d.valid_to IS NULL"
            " AND m.valid_to IS NULL AND cf(m.value_text) = ?",
            (str(model or "").strip().casefold(),),
        ).fetchall()
        added = 0
        for printer in printers:
            device_id = int(printer[0])
            for cartridge_id in cartridge_ids:
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO printer_cartridges"
                    " (device_id, cartridge_id, created_at, created_by)"
                    " VALUES (?, ?, ?, ?)",
                    (device_id, int(cartridge_id), moment, user),
                )
                added += max(0, int(cursor.rowcount or 0))
        return added

    def add_model(
        self,
        model: str,
        device_type: str,
        diagonal=None,
        cpu: str = "",
        disk_gb=None,
        manufacture_date: str = "",
        warranty_months=12,
        cartridges: list[str] | None = None,
        comment: str = "",
        user: str | None = None,
    ) -> int:
        """Добавляет модель в справочник. Возвращает номер модели."""
        self._require_admin()
        author = user or self.user
        cleaned = self._clean_fields({
            "model": model,
            "device_type": device_type,
            "diagonal": diagonal,
            "cpu": cpu,
            "disk_gb": disk_gb,
            "manufacture_date": manufacture_date,
            "warranty_months": warranty_months,
            "comment": comment,
        })
        moment = now_utc()
        with self.db.transaction() as conn:
            self._check_unique(conn, cleaned["model"])
            cursor = conn.execute(
                "INSERT INTO device_models"
                " (model, device_type, diagonal, cpu, disk_gb, manufacture_date,"
                "  warranty_months, comment, created_at, created_by, deleted)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (
                    cleaned["model"],
                    cleaned["device_type"],
                    cleaned["diagonal"],
                    cleaned["cpu"],
                    cleaned["disk_gb"],
                    cleaned["manufacture_date"],
                    cleaned["warranty_months"],
                    cleaned["comment"],
                    moment,
                    author,
                ),
            )
            model_id = int(cursor.lastrowid)
            cartridge_ids: list[int] = []
            if cartridges is not None and cleaned["device_type"] == "printer":
                cartridge_ids = self._store_model_cartridges(
                    conn, model_id, cartridges, author, moment
                )
            if cleaned["device_type"] == "printer" and cartridge_ids:
                self._propagate_to_printers(
                    conn, cleaned["model"], cartridge_ids, author, moment
                )
            AuditRepository.write(
                conn, "device_models", str(model_id), "CREATE", moment, author,
                {
                    "model": [None, cleaned["model"]],
                    "device_type": [None, cleaned["device_type"]],
                    "warranty_months": [None, cleaned["warranty_months"]],
                },
            )
        logger.info("Добавлена модель справочника: %s", cleaned["model"])
        return model_id

    def update_model(
        self,
        model_id: int,
        model: str,
        device_type: str,
        diagonal=None,
        cpu: str = "",
        disk_gb=None,
        manufacture_date: str = "",
        warranty_months=12,
        cartridges: list[str] | None = None,
        comment: str = "",
        user: str | None = None,
    ) -> bool:
        """Меняет модель справочника. cartridges=None — связи не трогать."""
        self._require_admin()
        author = user or self.user
        cleaned = self._clean_fields({
            "model": model,
            "device_type": device_type,
            "diagonal": diagonal,
            "cpu": cpu,
            "disk_gb": disk_gb,
            "manufacture_date": manufacture_date,
            "warranty_months": warranty_months,
            "comment": comment,
        })
        moment = now_utc()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM device_models"
                " WHERE model_id = ? AND deleted = 0",
                (int(model_id),),
            ).fetchone()
            if row is None:
                raise NotFoundError("Модель не найдена в справочнике")
            old = dict(row)
            self._check_unique(conn, cleaned["model"], int(model_id))
            conn.execute(
                "UPDATE device_models SET model = ?, device_type = ?,"
                " diagonal = ?, cpu = ?, disk_gb = ?, manufacture_date = ?,"
                " warranty_months = ?, comment = ?"
                " WHERE model_id = ? AND deleted = 0",
                (
                    cleaned["model"],
                    cleaned["device_type"],
                    cleaned["diagonal"],
                    cleaned["cpu"],
                    cleaned["disk_gb"],
                    cleaned["manufacture_date"],
                    cleaned["warranty_months"],
                    cleaned["comment"],
                    int(model_id),
                ),
            )
            cartridge_ids: list[int] = []
            if cartridges is not None:
                if cleaned["device_type"] == "printer":
                    cartridge_ids = self._store_model_cartridges(
                        conn, int(model_id), cartridges, author, moment
                    )
                else:
                    conn.execute(
                        "DELETE FROM device_model_cartridges WHERE model_id = ?",
                        (int(model_id),),
                    )
            else:
                cartridge_ids = [
                    int(item[0]) for item in conn.execute(
                        "SELECT cartridge_id FROM device_model_cartridges"
                        " WHERE model_id = ?",
                        (int(model_id),),
                    ).fetchall()
                ]
            if cleaned["device_type"] == "printer" and cartridge_ids:
                self._propagate_to_printers(
                    conn, cleaned["model"], cartridge_ids, author, moment
                )
            changes = {}
            for key in (
                "model", "device_type", "diagonal", "cpu", "disk_gb",
                "manufacture_date", "warranty_months", "comment",
            ):
                if old.get(key) != cleaned[key]:
                    changes[key] = [old.get(key), cleaned[key]]
            if cartridges is not None:
                changes["cartridges"] = [
                    None, self._cartridge_names(conn, int(model_id))
                ]
            if changes:
                AuditRepository.write(
                    conn, "device_models", str(model_id), "UPDATE", moment,
                    author, changes,
                )
        logger.info("Обновлена модель справочника: %s", cleaned["model"])
        return True

    def set_compatible_cartridges(
        self, model_id: int, cartridges: list[str], user: str | None = None
    ) -> list[str]:
        """Задаёт список совместимых картриджей модели принтера."""
        self._require_admin()
        author = user or self.user
        moment = now_utc()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT model, device_type FROM device_models"
                " WHERE model_id = ? AND deleted = 0",
                (int(model_id),),
            ).fetchone()
            if row is None:
                raise NotFoundError("Модель не найдена в справочнике")
            if str(row[1]) != "printer":
                raise ValidationError(
                    "device_type",
                    "Совместимые картриджи задаются только для модели принтера",
                )
            old_names = self._cartridge_names(conn, int(model_id))
            cartridge_ids = self._store_model_cartridges(
                conn, int(model_id), cartridges, author, moment
            )
            self._propagate_to_printers(
                conn, str(row[0]), cartridge_ids, author, moment
            )
            names = self._cartridge_names(conn, int(model_id))
            if old_names != names:
                AuditRepository.write(
                    conn, "device_models", str(model_id), "UPDATE", moment,
                    author, {"cartridges": [old_names, names]},
                )
        return names

    def delete_model(self, model_id: int, user: str | None = None) -> bool:
        """Мягкое удаление модели: запись остаётся, но скрыта."""
        self._require_admin()
        author = user or self.user
        moment = now_utc()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT model FROM device_models"
                " WHERE model_id = ? AND deleted = 0",
                (int(model_id),),
            ).fetchone()
            cursor = conn.execute(
                "UPDATE device_models SET deleted = 1"
                " WHERE model_id = ? AND deleted = 0",
                (int(model_id),),
            )
            deleted = (cursor.rowcount or 0) > 0
            if deleted:
                AuditRepository.write(
                    conn, "device_models", str(model_id), "DELETE", moment,
                    author, {"model": [str(row[0]) if row else None, None]},
                )
            return deleted

    # ------------------------------------------------------------------ #
    #  Заполнение устройств
    # ------------------------------------------------------------------ #
    @staticmethod
    def device_changes(model: dict, device: dict, columns) -> dict:
        """Поля устройства, которые можно заполнить из модели.

        Берутся только пустые поля устройства. Заполненные значения
        остаются как есть. Дата гарантии считается от даты производства
        устройства (если она уже есть) или от даты производства модели.
        """
        changes: dict = {}
        allowed = set(columns)
        for name in ("diagonal", "cpu", "disk_gb", "manufacture_date"):
            if name not in allowed:
                continue
            value = model.get(name)
            if _is_empty(value):
                continue
            if _is_empty(device.get(name)):
                changes[name] = value
        if "warranty_until" in allowed and _is_empty(device.get("warranty_until")):
            manufacture = device.get("manufacture_date")
            if _is_empty(manufacture):
                manufacture = changes.get(
                    "manufacture_date", model.get("manufacture_date")
                )
            warranty = validators.warranty_until_from(
                manufacture, model.get("warranty_months", 12)
            )
            if warranty:
                changes["warranty_until"] = warranty
        return changes

    def _repository(self, entity: str):
        """Репозиторий раздела техники (без импорта сервисов по кругу)."""
        from repositories.computers import ComputerRepository
        from repositories.laptops import LaptopRepository
        from repositories.monitors import MonitorRepository
        from repositories.phones import PhoneRepository
        from repositories.printers import PrinterRepository

        mapping = {
            "computers": ComputerRepository,
            "laptops": LaptopRepository,
            "printers": PrinterRepository,
            "monitors": MonitorRepository,
            "phones": PhoneRepository,
        }
        return mapping[entity](self.db)

    def fill_devices_from_models(
        self,
        entities: list[str] | None = None,
        user: str | None = None,
    ) -> dict:
        """Заполняет пустые поля уже созданных устройств по справочнику.

        Возвращает отчёт: сколько устройств обновлено и какие поля
        заполнены. Каждое изменение проходит через репозиторий SCD2,
        поэтому сохраняются история версий и журнал действий.
        """
        self._require_edit()
        author = user or self.user
        selected = list(entities or EQUIPMENT_ENTITIES)
        models = {
            str(item["model"]).strip().casefold(): item
            for item in self.list_models()
        }
        report: dict = {
            "checked": 0,
            "updated": 0,
            "fields": {},
            "rows": [],
            "errors": [],
        }
        for entity in selected:
            if entity not in DEVICE_TYPES:
                continue
            device_type = DEVICE_TYPES[entity]
            repo = self._repository(entity)
            for row in repo.list_current("", "", None):
                model_name = str(row.get("model") or "").strip()
                if not model_name:
                    continue
                report["checked"] += 1
                catalog = models.get(model_name.casefold())
                if catalog is None or str(catalog.get("device_type")) != device_type:
                    continue
                changes = self.device_changes(catalog, row, repo.columns)
                if not changes:
                    continue
                key = str(row.get(repo.key_field) or "")
                try:
                    repo.update(key, changes, author)
                except CmdbError as exc:
                    report["errors"].append(f"{entity} {key}: {exc}")
                    continue
                report["updated"] += 1
                for name in changes:
                    report["fields"][name] = report["fields"].get(name, 0) + 1
                report["rows"].append(
                    {
                        "entity": entity,
                        "inventory_no": key,
                        "model": model_name,
                        "fields": dict(changes),
                    }
                )
        logger.info(
            "Заполнение по моделям: проверено %s, обновлено %s, поля %s",
            report["checked"], report["updated"], report["fields"],
        )
        return report

    # Синонимы для совместимости имён.
    fill_from_models = fill_devices_from_models
    fill_by_models = fill_devices_from_models

    # ------------------------------------------------------------------ #
    #  Связь с принтерами
    # ------------------------------------------------------------------ #
    def sync_printer(self, printer_no: str, model: str,
                     user: str | None = None) -> int:
        """Подтягивает совместимые картриджи модели в картриджи принтера.

        Используется сервисом принтеров при создании и смене модели.
        Дубли не создаются: связь printer_cartridges уникальна.
        """
        number = str(printer_no or "").strip().upper()
        text = str(model or "").strip()
        if not number or not text:
            return 0
        author = user or self.user
        moment = now_utc()
        added = 0
        with self.db.transaction() as conn:
            model_row = conn.execute(
                "SELECT model_id FROM device_models"
                " WHERE deleted = 0 AND device_type = 'printer'"
                " AND cf(model) = ? LIMIT 1",
                (text.casefold(),),
            ).fetchone()
            if model_row is None:
                return 0
            cartridge_ids = [
                int(item[0]) for item in conn.execute(
                    "SELECT dc.cartridge_id FROM device_model_cartridges dc"
                    " JOIN cartridges c ON c.cartridge_id = dc.cartridge_id"
                    " WHERE dc.model_id = ? AND c.deleted = 0",
                    (int(model_row[0]),),
                ).fetchall()
            ]
            if not cartridge_ids:
                return 0
            device = conn.execute(
                "SELECT d.device_id FROM devices_data d"
                " JOIN attr_inv_no inv ON inv.id = d.inventory_no_attr_id"
                " WHERE d.device_type = 'printer' AND d.valid_to IS NULL"
                " AND UPPER(inv.value_text) = ? LIMIT 1",
                (number,),
            ).fetchone()
            if device is None:
                return 0
            device_id = int(device[0])
            for cartridge_id in cartridge_ids:
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO printer_cartridges"
                    " (device_id, cartridge_id, created_at, created_by)"
                    " VALUES (?, ?, ?, ?)",
                    (device_id, cartridge_id, moment, author),
                )
                added += max(0, int(cursor.rowcount or 0))
        return added


__all__ = [
    "FILL_FIELDS",
    "EQUIPMENT_ENTITIES",
    "ModelService",
    "DEVICE_TYPES",
]
