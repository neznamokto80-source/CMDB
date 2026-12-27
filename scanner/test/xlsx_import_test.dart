import 'dart:typed_data';

import 'package:excel/excel.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/device.dart';
import 'package:cmdb_scanner/services/device_import_service.dart';
import 'package:cmdb_scanner/services/device_xlsx_import_service.dart';

Uint8List makeXlsx(List<List<dynamic>> rows) {
  final excel = Excel.createExcel();
  final sheet = excel['Devices'];
  if (excel.sheets.containsKey('Sheet1')) {
    excel.delete('Sheet1');
  }
  for (final r in rows) {
    sheet.appendRow(r.map((v) => TextCellValue(v.toString())).toList());
  }
  final bytes = excel.save();
  return Uint8List.fromList(bytes!);
}

void main() {
  test('parses xlsx with recognized headers', () {
    final bytes = makeXlsx([
      ['Тип', 'Модель', 'Серийный номер', 'Инвентарный номер', 'Ответственный', 'Кабинет', 'ОС', 'IP', 'Имя хоста', 'Примечание'],
      ['PC', 'Dell', 'SN-1', 'PC-0001', 'Иванов', '101', 'Windows 10', '10.0.0.1', 'host1', 'note'],
      ['MON', 'HP24', 'SN-2', 'MON-0002', 'Петров', '102', '', '', '', ''],
    ]);
    final data = DeviceXlsxImportService.parseBytes(bytes);
    expect(data.devices, hasLength(2));
    expect(data.devices.first.type, 'PC');
    expect(data.devices.first.model, 'Dell');
    expect(data.devices.first.serialNumber, 'SN-1');
    expect(data.devices.first.inventoryNumber, 'PC-0001');
    expect(data.devices.first.responsible, 'Иванов');
    expect(data.devices.first.room, '101');
    expect(data.devices[1].type, 'MON');
  });

  test('skips rows without serial or inventory', () {
    final bytes = makeXlsx([
      ['Модель', 'Серийный номер'],
      ['Dell', 'SN-1'],
      ['HP', ''],
      ['', ''],
    ]);
    final data = DeviceXlsxImportService.parseBytes(bytes);
    expect(data.devices, hasLength(1));
    expect(data.skippedRows, 1);
  });

  test('throws on missing key columns', () {
    final bytes = makeXlsx([
      ['Модель', 'Ответственный'],
      ['Dell', 'Иванов'],
    ]);
    expect(() => DeviceXlsxImportService.parseBytes(bytes), throwsA(isA<FormatException>()));
  });

  test('throws on empty file', () {
    final bytes = makeXlsx([]);
    expect(() => DeviceXlsxImportService.parseBytes(bytes), throwsA(isA<FormatException>()));
  });

  test('merge updates existing device by serial', () {
    final existing = [Device(id: 1, serialNumber: 'SN-1', model: 'old')];
    final incoming = [Device(serialNumber: 'SN-1', model: 'new')];
    final merged = DeviceImportService.mergeDevices(existing, incoming);
    expect(merged.length, 1);
    expect(merged.first.model, 'new');
    expect(merged.first.id, 1);
  });
}
