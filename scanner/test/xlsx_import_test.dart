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

  test('skips completely empty rows', () {
    final bytes = makeXlsx([
      ['Модель', 'Серийный номер'],
      ['Dell', 'SN-1'],
      ['HP', ''],
      ['', ''],
    ]);
    final data = DeviceXlsxImportService.parseBytes(bytes);
    // Rows with any mapped value (model) are imported; only fully empty rows are skipped.
    expect(data.devices, hasLength(2));
    expect(data.skippedRows, 0);
  });

  test('throws when no columns recognized', () {
    final bytes = makeXlsx([
      ['Код', 'Железо'],
      ['A-1', 'Dell'],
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

  test('finds data sheet among several sheets', () {
    final excel = Excel.createExcel();
    if (excel.sheets.containsKey('Sheet1')) excel.delete('Sheet1');
    final empty = excel['Empty'];
    empty.appendRow([TextCellValue('')]);
    final notes = excel['Notes'];
    notes.appendRow([TextCellValue('Служебный лист')]);
    final data = excel['Data'];
    data.appendRow([TextCellValue('Модель'), TextCellValue('Серийный номер')]);
    data.appendRow([TextCellValue('Dell'), TextCellValue('SN-9')]);
    final bytes = Uint8List.fromList(excel.save()!);

    final parsed = DeviceXlsxImportService.parseBytes(bytes);
    expect(parsed.devices, hasLength(1));
    expect(parsed.devices.first.serialNumber, 'SN-9');
  });

  test('finds header below title rows and merged title', () {
    final excel = Excel.createExcel();
    if (excel.sheets.containsKey('Sheet1')) excel.delete('Sheet1');
    final sheet = excel['Devices'];
    sheet.merge(CellIndex.indexByString('A1'), CellIndex.indexByString('C1'));
    sheet.cell(CellIndex.indexByString('A1')).value = TextCellValue('Отчёт по технике');
    final headers = ['Тип', 'Модель', 'Серийный номер'];
    for (int i = 0; i < headers.length; i++) {
      sheet.cell(CellIndex.indexByColumnRow(columnIndex: i, rowIndex: 1)).value = TextCellValue(headers[i]);
    }
    sheet.cell(CellIndex.indexByColumnRow(columnIndex: 0, rowIndex: 2)).value = TextCellValue('PC');
    sheet.cell(CellIndex.indexByColumnRow(columnIndex: 1, rowIndex: 2)).value = TextCellValue('Dell');
    sheet.cell(CellIndex.indexByColumnRow(columnIndex: 2, rowIndex: 2)).value = IntCellValue(12345);
    final bytes = Uint8List.fromList(excel.save()!);

    final info = DeviceXlsxImportService.inspect(bytes);
    expect(info.headerRowIndex, 1);
    expect(info.headers, ['Тип', 'Модель', 'Серийный номер']);

    final parsed = DeviceXlsxImportService.parseBytes(bytes);
    expect(parsed.devices, hasLength(1));
    expect(parsed.devices.first.serialNumber, '12345');
  });

  test('keeps leading zeros and matches headers with case and spaces', () {
    final bytes = makeXlsx([
      ['  СЕРИЙНЫЙ   НОМЕР ', 'Инвентарный  номер', 'МОДЕЛЬ'],
      ['00123', 'PC-0007', 'HP'],
    ]);
    final parsed = DeviceXlsxImportService.parseBytes(bytes);
    expect(parsed.devices, hasLength(1));
    expect(parsed.devices.first.serialNumber, '00123');
    expect(parsed.devices.first.inventoryNumber, 'PC-0007');
    expect(parsed.devices.first.model, 'HP');
  });

  test('skips empty rows between data', () {
    final bytes = makeXlsx([
      ['Модель', 'Серийный номер'],
      ['Dell', 'SN-1'],
      ['', ''],
      ['HP', 'SN-2'],
    ]);
    final parsed = DeviceXlsxImportService.parseBytes(bytes);
    expect(parsed.devices, hasLength(2));
    expect(parsed.skippedRows, 0);
  });

  test('manual column mapping loads file with unknown headers', () {
    final bytes = makeXlsx([
      ['Код', 'Железо', 'Кто'],
      ['A-1', 'Dell', 'Иванов'],
    ]);
    final info = DeviceXlsxImportService.inspect(bytes);
    expect(info.headers, ['Код', 'Железо', 'Кто']);
    expect(() => DeviceXlsxImportService.parseBytes(bytes), throwsA(isA<FormatException>()));

    final parsed = DeviceXlsxImportService.parseBytes(
      bytes,
      columnMap: {'inventoryNumber': 0, 'model': 1, 'responsible': 2},
    );
    expect(parsed.devices, hasLength(1));
    expect(parsed.devices.first.inventoryNumber, 'A-1');
    expect(parsed.devices.first.model, 'Dell');
    expect(parsed.devices.first.responsible, 'Иванов');
  });

  test('rejects non-xlsx bytes with a clear error', () {
    final bytes = Uint8List.fromList([0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1]);
    expect(() => DeviceXlsxImportService.parseBytes(bytes), throwsA(isA<FormatException>()));
  });
}
