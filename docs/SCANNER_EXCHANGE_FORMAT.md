# Формат обмена с Android-сканером

Файл обмена — один JSON-документ с расширением `.cmdb.json`, кодировка UTF-8.
Имя файла может быть любым, расширение `.cmdb.json` рекомендуется.

## Версия формата

```json
{
  "format": "cmdb-scanner-exchange",
  "version": 1,
  "exported_at": "2026-12-23T10:00:00.000000Z",
  "dictionaries": { ... },
  "devices": [ ... ]
}
```

- `format` — константа `cmdb-scanner-exchange`.
- `version` — номер версии формата (сейчас `1`).
- `exported_at` — дата и время выгрузки в UTC, ISO-8601.
- `dictionaries` — справочники для сканера.
- `devices` — записи техники.

## Справочники (`dictionaries`)

- `equipment_types` — список объектов `{ "code": "pc", "label": "ПК" }`.
  Коды: `pc`, `laptop`, `printer`, `monitor`, `phone`.
- `models` — список моделей:
  ```json
  {
    "id": 1,
    "model": "Dell OptiPlex 7010",
    "device_type": "pc",
    "diagonal": 23.8,
    "cpu": "Intel Core i5",
    "disk_gb": 512,
    "manufacture_date": "2025-12",
    "warranty_months": 12,
    "warranty_until": "2026-12-01",
    "cartridges": ["HP 58A"],
    "comment": ""
  }
  ```
- `users` — список ФИО ответственных (строки).
- `rooms` — список названий кабинетов/помещений (строки).
- `departments` — список названий подразделений (строки).

## Записи техники (`devices`)

Каждая запись содержит:

- `id` — постоянный идентификатор записи в CMDB (`device_id`). При импорте
  обновление идёт по этому идентификатору. Если его нет, используется
  серийный номер.
- `entity` — раздел: `computers`, `laptops`, `printers`, `monitors`, `phones`.
- `device_type` — тип оборудования: `pc`, `laptop`, `printer`, `monitor`, `phone`.
- `valid_from` — момент версии записи на момент выгрузки. Используется для
  обнаружения конфликтов.
- все поля раздела из карточки устройства: `inventory_no`, `name`, `model`,
  `cpu`, `ram_gb`, `disk_gb`, `os`, `ip`, `mac`, `serial_no`, `owner`,
  `former_owner`, `cabinet`, `profile_url`, `manufacture_date`,
  `inventory_date`, `ke`, `decommissioned_on`, `location`, `web_url`,
  `page_count`, `cartridge_model`, `diagonal`, `phone_number`, `imei`,
  `warranty_until`, `storage_place`, `reserved_for`, `status`, `comment` и
  другие поля этого раздела.
- Пустые значения передаются как `null` или отсутствуют.

## Импорт

- Запись с `id`, который есть в CMDB, обновляется.
- Если `id` нет, ищется запись по серийному номеру.
- Если запись не найдена, создаётся новая (нужен `inventory_no`).
- Дубли по серийному номеру и инвентарному номеру не создаются.
- Пустые поля в импортируемой записи не затирают существующие значения.
- Конфликт возникает, если запись изменилась в CMDB после выгрузки и при
  этом изменилась в импортируемом файле. Такие записи возвращаются списком
  конфликтов с вариантами «оставить наше» и «взять с телефона»; по
  умолчанию они не применяются.
- Все изменения проходят через историю версий и журнал действий.

## Пример минимального файла

```json
{
  "format": "cmdb-scanner-exchange",
  "version": 1,
  "exported_at": "2026-12-23T10:00:00.000000Z",
  "dictionaries": {
    "equipment_types": [{"code": "pc", "label": "ПК"}],
    "models": [],
    "users": ["Иванов Иван"],
    "rooms": ["101"],
    "departments": ["IT"]
  },
  "devices": [
    {
      "id": 1,
      "entity": "computers",
      "device_type": "pc",
      "inventory_no": "PC-0001",
      "serial_no": "SN-1",
      "mac": "AA:BB:CC:DD:EE:FF",
      "manufacture_date": "2025-12",
      "valid_from": "2026-12-23T09:00:00.000000Z"
    }
  ]
}
```