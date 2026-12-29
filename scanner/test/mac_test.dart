import 'package:excel/excel.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/device.dart';
import 'package:cmdb_scanner/models/entry.dart';
import 'package:cmdb_scanner/services/cmdb_export_service.dart';
import 'package:cmdb_scanner/services/device_cmdb_mapper.dart';
import 'package:cmdb_scanner/services/device_export_service.dart';
import 'package:cmdb_scanner/services/export_service.dart';
import 'package:cmdb_scanner/utils/validators.dart';

void main() {
  test('MAC formatting normalizes to AA:BB:CC:DD:EE:FF', () {
    expect(Validators.formatMac('aabbccddeeff'), 'AA:BB:CC:DD:EE:FF');
    expect(Validators.formatMac('aa-bb-cc-dd-ee-ff'), 'AA:BB:CC:DD:EE:FF');
    expect(Validators.formatMac('AA:BB:CC:DD:EE:FF'), 'AA:BB:CC:DD:EE:FF');
    expect(Validators.formatMac('aabb.ccdd.eeff'), 'AA:BB:CC:DD:EE:FF');
    expect(Validators.formatMac(' aabbccddeeff00 '), 'AA:BB:CC:DD:EE:FF');
    expect(Validators.formatMac(''), '');
  });

  test('MAC validation accepts empty and full address only', () {
    expect(Validators.isValidMac(''), true);
    expect(Validators.isValidMac('AA:BB:CC:DD:EE:FF'), true);
    expect(Validators.isValidMac('aabbccddeeff'), true);
    expect(Validators.isValidMac('AA:BB:CC:DD:EE'), false);
    expect(Validators.isValidMac('GG:BB:CC:DD:EE:FF'), false);
    expect(Validators.isValidMac('AA:BB:CC:DD:EE:FF:00'), false);
  });

  test('device MAC is saved in CSV and XLSX device export', () {
    final device = Device(
      serialNumber: 'SN-1',
      model: 'HP',
      mac: 'AA:BB:CC:DD:EE:FF',
      createdAt: DateTime(2026, 1, 1, 10, 0, 0),
    );
    expect(ExportService.deviceHeaders, contains('MAC'));
    final csv = ExportService.generateCsvDevices([device]);
    expect(csv, contains('AA:BB:CC:DD:EE:FF'));
    final excel = Excel.decodeBytes(ExportService.generateXlsxDevices([device]));
    final sheet = excel.sheets.values.first;
    expect(sheet.rows.first.last?.value?.toString(), 'MAC');
    expect(sheet.rows[1].last?.value?.toString(), 'AA:BB:CC:DD:EE:FF');
  });

  test('device MAC gets normalized in .cmdb.json export', () {
    final device = Device(
      id: 1,
      serialNumber: 'SN-1',
      inventoryNumber: 'PC-0001',
      mac: 'aa-bb-cc-dd-ee-ff',
    );
    final map =
        DeviceExportService.buildExportMap([device], DateTime(2026, 1, 1));
    final dev = (map['devices'] as List).first as Map<String, dynamic>;
    expect(dev['mac'], 'AA:BB:CC:DD:EE:FF');
    final back = DeviceCmdbMapper.fromCmdbDevice(
      DeviceCmdbMapper.toCmdbDevice(device),
    );
    expect(back.mac, 'AA:BB:CC:DD:EE:FF');
  });

  test('entry MAC gets normalized in .cmdb.json export', () {
    final entry = Entry(
      scannedCode: 'CODE',
      serialNumber: 'SN-1',
      inventoryNumber: 'PC-0001',
      cmdbDeviceId: 'dev1',
      mac: 'aa-bb-cc-dd-ee-ff',
    );
    final map =
        CmdbExportService.buildExportMap([entry], DateTime(2026, 1, 1));
    final dev = (map['devices'] as List).first as Map<String, dynamic>;
    expect(dev['mac'], 'AA:BB:CC:DD:EE:FF');
  });
}
