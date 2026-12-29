import 'package:excel/excel.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/entry.dart';
import 'package:cmdb_scanner/services/export_service.dart';

Entry _fullEntry() => Entry(
      id: 7,
      scannedCode: 'SCAN-001',
      serialNumber: 'SER-001',
      model: 'HP ProDesk 400',
      inventoryNumber: 'PC-0001',
      responsible: 'Иванов',
      room: '101',
      os: 'Astra Linux',
      ip: '10.0.0.5',
      hostname: 'pc-101',
      createdAt: DateTime(2026, 1, 2, 10, 3, 4),
      mac: 'AA:BB:CC:DD:EE:FF',
      cpu: 'Intel i5',
      ramGb: 16,
      diskGb: 512,
      location: 'Москва',
      department: 'ИТ',
      status: 'В работе',
      comment: 'Тестовый комментарий',
      manufactureDate: '2025-05-01',
      warrantyUntil: '2028-05-01',
      cmdbDeviceId: 'dev-42',
      validFrom: '2025-06-01',
      exported: true,
    );

void main() {
  test('entry export headers include model and every Entry field', () {
    const expectedColumns = [
      'Дата',
      'Время',
      'Сканированный код',
      'Серийный номер',
      'Модель',
      'Инвентарный номер',
      'Ответственный',
      'Кабинет',
      'ОС',
      'IP',
      'Имя хоста',
      'MAC',
      'CPU',
      'ОЗУ (ГБ)',
      'Диск (ГБ)',
      'Расположение',
      'Подразделение',
      'Статус',
      'Примечание',
      'Дата производства',
      'Гарантия до',
      'ID в CMDB',
      'Действует с',
      'Выгружено',
    ];
    expect(ExportService.headers, expectedColumns);
    final rows = ExportService.toRows([_fullEntry()]);
    expect(rows.first.length, ExportService.headers.length);
  });

  test('CSV export contains all values of a full Entry', () {
    final csv = ExportService.generateCsv([_fullEntry()]);
    for (final value in [
      '02.01.2026',
      '10:03:04',
      'SCAN-001',
      'SER-001',
      'HP ProDesk 400',
      'PC-0001',
      'Иванов',
      '101',
      'Astra Linux',
      '10.0.0.5',
      'pc-101',
      'AA:BB:CC:DD:EE:FF',
      'Intel i5',
      '16',
      '512',
      'Москва',
      'ИТ',
      'В работе',
      'Тестовый комментарий',
      '2025-05-01',
      '2028-05-01',
      'dev-42',
      '2025-06-01',
      'да',
    ]) {
      expect(csv, contains(value), reason: 'CSV must contain "$value"');
    }
  });

  test('XLSX export contains model and all values of a full Entry', () {
    final bytes = ExportService.generateXlsx([_fullEntry()]);
    final excel = Excel.decodeBytes(bytes);
    final sheet = excel.sheets.values.first;
    final headerRow =
        sheet.rows.first.map((c) => c?.value?.toString() ?? '').toList();
    expect(headerRow, ExportService.headers);
    expect(headerRow, contains('Модель'));
    final dataRow =
        sheet.rows[1].map((c) => c?.value?.toString() ?? '').toList();
    for (final value in [
      'HP ProDesk 400',
      'SCAN-001',
      'SER-001',
      'PC-0001',
      'AA:BB:CC:DD:EE:FF',
      'Intel i5',
      '16',
      '512',
      'Москва',
      'ИТ',
      'В работе',
      'Тестовый комментарий',
      'dev-42',
    ]) {
      expect(dataRow, contains(value), reason: 'XLSX must contain "$value"');
    }
    expect(dataRow.length, ExportService.headers.length);
  });
}
