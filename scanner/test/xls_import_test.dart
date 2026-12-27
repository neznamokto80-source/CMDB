import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/services/device_xlsx_import_service.dart';

void main() {
  test('reads real xls fixture', () {
    final bytes = File('test/fixtures/real.xls').readAsBytesSync();
    final info = DeviceXlsxImportService.inspect(bytes);
    print('headers: ${info.headers}');
    print('autoMapping: ${info.autoMapping}');
    print('headerRow: ${info.headerRowIndex}');
    final data = DeviceXlsxImportService.parseBytes(bytes);
    print('devices: ${data.devices.length}');
    print('skipped: ${data.skippedRows}');
    expect(data.devices.isNotEmpty, true);
    expect(data.devices.length, 238);
  });
}
