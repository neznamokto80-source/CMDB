import 'dart:typed_data';

import 'package:excel/excel.dart';
import 'package:flutter_test/flutter_test.dart';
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
  return Uint8List.fromList(excel.save()!);
}

void main() {
  test('jagged rows do not shift columns', () {
    final bytes = makeXlsx([
      ['Тип', 'Модель', 'Серийный номер', 'Инвентарный номер'],
      ['PC', 'Dell', 'SN-1', 'PC-001'],
      ['MON', 'HP'], // missing serial and inventory values
      ['PC', 'Lenovo', 'SN-2', 'PC-002', 'extra value'], // extra trailing value
    ]);
    final data = DeviceXlsxImportService.parseBytes(bytes);
    expect(data.devices, hasLength(3));
    expect(data.devices[1].type, 'MON');
    expect(data.devices[1].model, 'HP');
    expect(data.devices[1].serialNumber, '');
    expect(data.devices[1].inventoryNumber, '');
    expect(data.devices[2].model, 'Lenovo');
    expect(data.devices[2].serialNumber, 'SN-2');
    expect(data.devices[2].inventoryNumber, 'PC-002');
  });
}
