"""Обмен данными с Android-сканером в формате JSON (.cmdb.json).

Формат описан в docs/SCANNER_EXCHANGE_FORMAT.md. Модуль не пишет SQL
напрямую: создание и обновление идут через сервисы сущностей, поэтому
сохраняются история версий (SCD2) и журнал действий.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from utils.errors import NotFoundError, ValidationError
from utils.fields import ENTITY_EQUIPMENT_TYPE, FIELDS
from utils.importer import scanner_entity_for_inventory
from utils.timeutil import now_utc
from utils.validators import EQUIPMENT_LABELS, EQUIPMENT_TYPES


FORMAT_NAME = "cmdb-scanner-exchange"
FORMAT_VERSION = 1


def _safe(value: Any) -> Any:
    """Приводит значение к виду, пригодному для JSON."""
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _entity_for_device(dev: dict) -> str:
    """Определяет раздел техники по данным записи."""
    entity = str(dev.get("entity") or "").strip()
    if entity in FIELDS:
        return entity
    device_type = str(dev.get("device_type") or "").strip()
    for ent, code in ENTITY_EQUIPMENT_TYPE.items():
        if code == device_type:
            return ent
    # Тип может прийти подписью («ПК»).
    for code, label in EQUIPMENT_LABELS.items():
        if label == device_type:
            for ent, ent_code in ENTITY_EQUIPMENT_TYPE.items():
                if ent_code == code:
                    return ent
    inventory_no = str(dev.get("inventory_no") or "").strip()
    ent = scanner_entity_for_inventory(inventory_no)
    if ent:
        return ent
    raise ValueError(
        f"Не удалось определить раздел техники для записи {dev.get('id')}"
    )


def build_export(services) -> dict:
    """Собирает словарь обмена со всеми справочниками и техникой."""
    exported_at = now_utc()

    devices: list[dict] = []
    for entity in ("computers", "laptops", "printers", "monitors", "phones"):
        service = services.entity_service(entity)
        for row in service.list_current():
            item: dict[str, Any] = {
                "id": _safe(row.get("device_id")),
                "entity": entity,
                "device_type": _safe(row.get("device_type")),
                "valid_from": _safe(row.get("valid_from")),
            }
            for field in FIELDS[entity]:
                item[field.name] = _safe(row.get(field.name))
            devices.append(item)

    models: list[dict] = []
    try:
        for model in services.models.list_models():
            models.append(
                {
                    "id": _safe(model.get("model_id")),
                    "model": _safe(model.get("model")),
                    "device_type": _safe(model.get("device_type")),
                    "diagonal": _safe(model.get("diagonal")),
                    "cpu": _safe(model.get("cpu")),
                    "disk_gb": _safe(model.get("disk_gb")),
                    "manufacture_date": _safe(model.get("manufacture_date")),
                    "warranty_months": _safe(model.get("warranty_months")),
                    "warranty_until": _safe(model.get("warranty_until")),
                    "cartridges": [
                        str(item).strip()
                        for item in (model.get("cartridges") or [])
                        if str(item).strip()
                    ],
                    "comment": _safe(model.get("comment")),
                }
            )
    except Exception:  # noqa: BLE001
        pass

    user_names: list[str] = []
    try:
        for row in services.users.list_current():
            fio = str(row.get("fio") or "").strip()
            if fio and fio not in user_names:
                user_names.append(fio)
    except Exception:  # noqa: BLE001
        pass

    room_names: list[str] = []
    try:
        for location in services.organization.list_locations():
            name = str(location.get("name") or "").strip()
            if name and name not in room_names:
                room_names.append(name)
    except Exception:  # noqa: BLE001
        pass

    department_names: list[str] = []
    try:
        for department in services.organization.list_departments():
            name = str(department.get("name") or "").strip()
            if name and name not in department_names:
                department_names.append(name)
    except Exception:  # noqa: BLE001
        pass

    equipment_types = [
        {"code": code, "label": EQUIPMENT_LABELS.get(code, code)}
        for code in EQUIPMENT_TYPES
    ]

    return {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "exported_at": exported_at,
        "dictionaries": {
            "equipment_types": equipment_types,
            "models": models,
            "users": sorted(user_names),
            "rooms": sorted(room_names),
            "departments": sorted(department_names),
        },
        "devices": devices,
    }


def export_to_file(services, path) -> dict:
    """Записывает экспорт в файл и возвращает сведения о нём."""
    payload = build_export(services)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "path": str(target),
        "devices": len(payload["devices"]),
        "models": len(payload["dictionaries"]["models"]),
        "exported_at": payload["exported_at"],
    }


def _resolution_for(dev: dict, current: dict, resolutions: dict) -> str | None:
    """Ищет выбранное пользователем решение конфликта по разным ключам."""
    if not resolutions:
        return None
    keys = [
        str(dev.get("id") or ""),
        str(current.get("device_id") or ""),
        str(dev.get("inventory_no") or ""),
        str(current.get("inventory_no") or ""),
        str(dev.get("serial_no") or ""),
        str(current.get("serial_no") or ""),
    ]
    for key in keys:
        if key and key in resolutions:
            return str(resolutions[key])
    return None


def _incoming_changes(entity: str, dev: dict, current: dict) -> dict:
    """Поля, которые отличаются в пришедшей записи от текущей."""
    changes: dict[str, Any] = {}
    for field in FIELDS[entity]:
        name = field.name
        if name not in dev:
            continue
        incoming = dev.get(name)
        if isinstance(incoming, str):
            incoming = incoming.strip()
        if incoming is None or incoming == "":
            continue
        current_value = current.get(name)
        if isinstance(current_value, str):
            current_value = current_value.strip()
        if str(incoming) != str(current_value):
            changes[name] = incoming
    return changes


def _find_current(services, entity: str, dev: dict):
    service = services.entity_service(entity)
    current = None
    dev_id = dev.get("id")
    if dev_id is not None:
        try:
            for row in service.list_current():
                if str(row.get("device_id")) == str(dev_id):
                    current = row
                    break
        except Exception:  # noqa: BLE001
            current = None
    if current is None:
        serial = str(dev.get("serial_no") or "").strip()
        if serial:
            try:
                current = service.get_current_by_serial(serial)
            except Exception:  # noqa: BLE001
                current = None
    if current is None:
        inventory = str(dev.get("inventory_no") or "").strip()
        if inventory:
            try:
                current = service.get_current(inventory)
            except Exception:  # noqa: BLE001
                current = None
    return service, current


def import_from_data(
    services,
    data: dict,
    *,
    resolutions: dict | None = None,
    update_existing: bool = True,
    conflict_policy: str = "skip",
) -> dict:
    """Импортирует записи из словаря обмена.

    Возвращает счётчики и список конфликтов. По умолчанию конфликтные
    записи не применяются.
    """
    resolutions = resolutions or {}
    result = {
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "skipped": 0,
        "errors": [],
        "conflicts": [],
    }

    devices = data.get("devices") if isinstance(data, dict) else None
    if not isinstance(devices, list):
        result["errors"].append("В файле нет списка записей техники")
        return result

    for dev in devices:
        if not isinstance(dev, dict):
            result["skipped"] += 1
            continue
        try:
            _process_device(
                services, dev, result, resolutions, update_existing, conflict_policy
            )
        except Exception as exc:  # noqa: BLE001
            result["errors"].append(str(exc))
            result["skipped"] += 1
    return result


def _process_device(
    services,
    dev: dict,
    result: dict,
    resolutions: dict,
    update_existing: bool,
    conflict_policy: str,
) -> None:
    entity = _entity_for_device(dev)
    service, current = _find_current(services, entity, dev)

    if current is None:
        # Новая запись: берём все непустые поля.
        values: dict[str, Any] = {}
        for field in FIELDS[entity]:
            name = field.name
            if name not in dev:
                continue
            value = dev.get(name)
            if isinstance(value, str):
                value = value.strip()
            if value is None or value == "":
                continue
            values[name] = value
        if not str(values.get("inventory_no") or "").strip():
            raise ValueError(
                f"Запись {dev.get('id')}: нет инвентарного номера"
            )
        service.create(values)
        result["created"] += 1
        return

    if not update_existing:
        result["skipped"] += 1
        return

    changed_fields = _incoming_changes(entity, dev, current)
    if not changed_fields:
        result["unchanged"] += 1
        return

    resolution = _resolution_for(dev, current, resolutions)
    base_valid_from = dev.get("valid_from")
    if base_valid_from is not None:
        base_valid_from = str(base_valid_from).strip() or None
    changed_in_ours = (
        base_valid_from is not None
        and str(base_valid_from) != str(current.get("valid_from"))
    )

    conflict_item = {
        "id": dev.get("id"),
        "entity": entity,
        "inventory_no": current.get("inventory_no"),
        "serial_no": current.get("serial_no"),
        "fields": sorted(changed_fields),
        "ours": {name: current.get(name) for name in changed_fields},
        "theirs": {name: changed_fields[name] for name in changed_fields},
    }

    if changed_in_ours and resolution not in ("theirs", "ours"):
        # По умолчанию ничего не затираем: показываем конфликт.
        result["conflicts"].append(conflict_item)
        result["skipped"] += 1
        return

    if resolution == "ours" or (
        changed_in_ours and conflict_policy == "ours"
    ):
        result["skipped"] += 1
        return

    key = str(current.get(service.repo.key_field))
    # При явном выборе «взять с телефона» проверка устаревшей версии
    # не блокирует применение правок.
    expected_valid_from = None if resolution == "theirs" else base_valid_from
    try:
        service.update(
            key,
            changed_fields,
            expected_valid_from=expected_valid_from,
        )
        result["updated"] += 1
    except Exception as exc:  # noqa: BLE001
        name = type(exc).__name__
        if "StaleVersion" in name or "изменена другим" in str(exc):
            result["conflicts"].append(conflict_item)
            result["skipped"] += 1
        else:
            raise


def import_from_file(
    services,
    path,
    *,
    resolutions: dict | None = None,
    update_existing: bool = True,
    conflict_policy: str = "skip",
) -> dict:
    """Читает JSON-файл и импортирует его."""
    target = Path(path)
    data = json.loads(target.read_text(encoding="utf-8"))
    return import_from_data(
        services,
        data,
        resolutions=resolutions,
        update_existing=update_existing,
        conflict_policy=conflict_policy,
    )


# Синонимы для совместимости имён.
export_data = build_export
export_scanner_data = build_export
import_scanner_data = import_from_data
import_scanner_file = import_from_file
build_export_payload = build_export
parse_import = import_from_data


__all__ = [
    "FORMAT_NAME",
    "FORMAT_VERSION",
    "build_export",
    "export_data",
    "export_scanner_data",
    "export_to_file",
    "import_from_data",
    "import_from_file",
    "import_scanner_data",
    "import_scanner_file",
]
