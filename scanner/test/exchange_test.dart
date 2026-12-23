import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/cmdb_exchange.dart';
import 'package:cmdb_scanner/models/entry.dart';
import 'package:cmdb_scanner/services/model_autofill.dart';
import 'package:cmdb_scanner/services/cmdb_export_service.dart';
import 'package:cmdb_scanner/services/cmdb_import_service.dart';

void main() {
  test('parse full cmdb file', () {
    const json = '''
    {
      "format": "cmdb-scanner-exchange",
      "version": 1,
      "exported_at": "2026-01-01T00:00:00Z",
      "dictionaries": {
        "equipment_types": [{"code":"pc","label":"ПК"}],
        "models": [{"id":"m1","model":"HP24","device_type":"monitor","diagonal":"24","cpu":"i5","disk_gb":512,"manufacture_date":"2025-12","warranty_months":12,"cartridges":["C1"],"comment":"x"}],
        "users": ["Ivan"],
        "rooms": ["101"],
        "departments": ["IT"]
      },
      "devices": [{"id":"d1","entity":"monitors","device_type":"monitor","valid_from":"2025-01-01","inventory_no":"MON-0001","name":"host1","model":"HP24","serial_no":"SN1","owner":"Ivan","cabinet":"101","mac":"AA:BB"}]
    }
    ''';
    final f = CmdbExchangeFile.parse(json);
    expect(f.format, 'cmdb-scanner-exchange');
    expect(f.version, 1);
    expect(f.exportedAt, '2026-01-01T00:00:00Z');
    expect(f.dictionaries.equipmentTypes.length, 1);
    expect(f.dictionaries.models.length, 1);
    expect(f.dictionaries.models.first.diagonal, '24');
    expect(f.dictionaries.users, ['Ivan']);
    expect(f.dictionaries.rooms, ['101']);
    expect(f.dictionaries.departments, ['IT']);
    expect(f.devices.length, 1);
    expect(f.devices.first.id, 'd1');
    expect(f.devices.first.mac, 'AA:BB');
  });

  test('parse minimal file', () {
    const json = '{"format":"cmdb-scanner-exchange","version":1,"exported_at":"2026-01-01T00:00:00Z","dictionaries":{},"devices":[]}';
    final f = CmdbExchangeFile.parse(json);
    expect(f.devices, isEmpty);
    expect(f.dictionaries.models, isEmpty);
  });

  test('parse broken json throws', () {
    expect(() => CmdbExchangeFile.parse('{not json'), throwsA(anything));
  });

  test('parse ignores extra fields', () {
    const json = '{"format":"cmdb-scanner-exchange","version":1,"exported_at":"x","dictionaries":{},"devices":[],"extra":123}';
    final f = CmdbExchangeFile.parse(json);
    expect(f.devices, isEmpty);
  });

  test('autofill fills empty fields from model', () {
    final model = CmdbModel(
      id: 'm1',
      model: 'HP24',
      deviceType: 'monitor',
      diagonal: '24',
      cpu: 'i5',
      diskGb: 512,
      manufactureDate: '2025-12',
      warrantyMonths: 12,
    );
    final filled = ModelAutofill.apply(model, {
      'cpu': '',
      'disk_gb': '',
      'manufacture_date': '',
      'warranty_until': '',
      'diagonal': '',
    });
    expect(filled['cpu'], 'i5');
    expect(filled['disk_gb'], '512');
    expect(filled['diagonal'], '24');
    expect(filled['manufacture_date'], '2025-12');
    expect(filled['warranty_until'], '2026-12');
  });

  test('autofill does not overwrite filled fields', () {
    final model = CmdbModel(
      id: 'm1',
      model: 'HP24',
      deviceType: 'monitor',
      cpu: 'i5',
      diskGb: 512,
    );
    final filled = ModelAutofill.apply(model, {
      'cpu': 'i7',
      'disk_gb': '1024',
    });
    expect(filled['cpu'], 'i7');
    expect(filled['disk_gb'], '1024');
  });

  test('export keeps id, valid_from and mac', () {
    final entry = Entry(
      scannedCode: 'CODE',
      serialNumber: 'SER',
      inventoryNumber: 'PC-0001',
      cmdbDeviceId: 'dev1',
      validFrom: '2025-01-01',
      mac: 'AA:BB',
      responsible: 'Ivan',
      room: '101',
    );
    final map = CmdbExportService.buildExportMap([entry], DateTime(2026, 1, 1));
    final dev = (map['devices'] as List).first as Map<String, dynamic>;
    expect(dev['id'], 'dev1');
    expect(dev['valid_from'], '2025-01-01');
    expect(dev['mac'], 'AA:BB');
  });

  test('merge devices by id', () {
    final a = CmdbDevice(id: 'd1', entity: 'computers', deviceType: 'pc', model: 'old');
    final b = CmdbDevice(id: 'd1', entity: 'computers', deviceType: 'pc', model: 'new');
    final c = CmdbDevice(id: 'd2', entity: 'computers', deviceType: 'pc');
    final merged = CmdbImportService.mergeDevices([a, c], [b]);
    expect(merged.length, 2);
    final d1 = merged.firstWhere((d) => d.id == 'd1');
    expect(d1.model, 'new');
  });
}
