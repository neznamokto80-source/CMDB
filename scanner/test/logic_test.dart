import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/entry.dart';
import 'package:cmdb_scanner/utils/validators.dart';
import 'package:cmdb_scanner/services/export_service.dart';

void main() {
  test('duplicate consecutive detection', () {
    expect(Validators.isDuplicateConsecutive(null, 'ABC'), false);
    expect(Validators.isDuplicateConsecutive('ABC', 'ABC'), true);
    expect(Validators.isDuplicateConsecutive('ABC', 'DEF'), false);
    expect(Validators.isDuplicateConsecutive('ABC', ''), false);
  });

  test('ip validation and formatting', () {
    expect(Validators.isValidIp('192.168.0.1'), true);
    expect(Validators.isValidIp('256.1.1.1'), false);
    expect(Validators.isValidIp('abc'), false);
    expect(Validators.formatIp('192.168.1.1'), '192.168.1.1');
    expect(Validators.formatIp('a1b2.3'), '12.3');
  });

  test('distinct hints', () {
    final hints = Validators.distinctNonEmpty(['a', 'b', 'a', '', 'c']);
    expect(hints, ['a', 'b', 'c']);
  });

  test('csv generation has bom and headers', () {
    final entry = Entry(scannedCode: 'CODE1', serialNumber: 'SER1', inventoryNumber: 'INV1', responsible: 'Ivan', room: '101', createdAt: DateTime(2026, 1, 1, 10, 0, 0));
    final csv = ExportService.generateCsv([entry]);
    expect(csv.startsWith('\ufeff'), true);
    expect(csv.contains('Серийный номер'), true);
    expect(csv.contains('Сканированный код'), true);
    expect(csv.contains('CODE1'), true);
  });

  test('xlsx generation returns bytes', () {
    final entry = Entry(scannedCode: 'CODE2', createdAt: DateTime(2026, 1, 1, 10, 0, 0));
    final bytes = ExportService.generateXlsx([entry]);
    expect(bytes.isNotEmpty, true);
  });

  test('inventory number validation and build', () {
    expect(Validators.isValidInventoryNumber('', ''), true);
    expect(Validators.isValidInventoryNumber('PC', '0001'), true);
    expect(Validators.isValidInventoryNumber('PC', ''), false);
    expect(Validators.isValidInventoryNumber('', '0001'), false);
    expect(Validators.isValidInventoryNumber('XX', '0001'), false);
    expect(Validators.isValidInventoryNumber('PC', '12a'), false);
    expect(Validators.buildInventoryNumber('PC', '0001'), 'PC-0001');
    expect(Validators.buildInventoryNumber('', '0001'), '');
  });

  test('entry default serial number equals scanned code', () {
    final e = Entry(scannedCode: 'SCAN');
    expect(e.serialNumber, 'SCAN');
    expect(e.inventoryNumber, '');
    expect(e.isComplete, false);
  });
  test('PRN prefix is supported', () {
    expect(Validators.inventoryPrefixes.contains('PRN'), true);
    expect(Validators.isValidInventoryNumber('PRN', '0010'), true);
    expect(Validators.buildInventoryNumber('PRN', '0010'), 'PRN-0010');
  });

  test('monitor link parsing', () {
    final parsed = Validators.parseCode('https://example.com/monitor/HP24/ABC123?model=HP24&serial=ABC123');
    expect(parsed.serialNumber, 'ABC123');
    expect(parsed.model, 'HP24');
    expect(parsed.suggestedPrefix, 'MON');
  });

  test('plain printer code gets PRN prefix', () {
    final parsed = Validators.parseCode('PRN-0042');
    expect(parsed.suggestedPrefix, 'PRN');
    expect(parsed.serialNumber, 'PRN-0042');
  });

}
