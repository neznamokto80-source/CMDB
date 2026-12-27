import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/cmdb_exchange.dart';
import 'package:cmdb_scanner/services/device_cmdb_mapper.dart';

void main() {
  test('parses a real CMDB exchange file with integer ids', () {
    const json = '''
    {
      "format": "cmdb-scanner-exchange",
      "version": 1,
      "exported_at": "2026-12-23T10:00:00.000000Z",
      "dictionaries": {
        "equipment_types": [{"code":"pc","label":"ПК"}],
        "models": [{"id":1,"model":"Dell","device_type":"pc","disk_gb":512,"cartridges":["HP 58A"]}],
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
    ''';
    final f = CmdbExchangeFile.parse(json);
    expect(f.devices, hasLength(1));
    final d = DeviceCmdbMapper.fromCmdbDevice(f.devices.first);
    expect(d.cmdbDeviceId, '1');
    expect(d.serialNumber, 'SN-1');
  });
}
