import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/services/device_xlsx_import_service.dart';

void main() {
  const files = ['simple.xlsx', 'simple.xlsb', 'simple.ods', 'simple.csv'];
  for (final f in files) {
    test('imports $f into 3 devices', () {
      final path = 'test/fixtures/$f';
      if (!File(path).existsSync()) {
        markTestSkipped('$path missing');
        return;
      }
      final bytes = File(path).readAsBytesSync();
      final data = DeviceXlsxImportService.parseBytes(bytes);
      expect(data.devices.length, 3);
      expect(data.headers, contains('Type'));
    });
  }

  test('imports real.xls', () {
    final bytes = File('test/fixtures/real.xls').readAsBytesSync();
    final data = DeviceXlsxImportService.parseBytes(bytes);
    expect(data.devices.length, greaterThan(0));
  });
}
