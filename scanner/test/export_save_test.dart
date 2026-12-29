import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:csv/csv.dart';
import 'package:excel/excel.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/db/database_helper.dart';
import 'package:cmdb_scanner/services/device_export_service.dart';
import 'package:cmdb_scanner/services/device_xlsx_import_service.dart';
import 'package:cmdb_scanner/services/export_file_service.dart';
import 'package:cmdb_scanner/services/export_service.dart';

void main() {
  test('large Excel import exports CSV, XLSX and .cmdb.json to chosen folder',
      () async {
    const rowCount = 1500;
    final book = Excel.createExcel();
    final sheet = book['Sheet1'];
    sheet.appendRow(
      ['код', 'серийный номер', 'описание', 'примечание', 'ФИО', 'логин', 'email']
          .map((e) => TextCellValue(e))
          .toList(),
    );
    for (var i = 0; i < rowCount; i++) {
      sheet.appendRow([
        TextCellValue('PC-${10000 + i}'),
        TextCellValue('SN-$i-XYZ'),
        TextCellValue('Системный блок Dell OptiPlex 7090, i7, 16 ГБ, SSD 512 ГБ'),
        TextCellValue('Примечание с переносом\nи кавычками "тест"'),
        TextCellValue('Иванов Иван Иванович'),
        TextCellValue('ivanov'),
        TextCellValue('ivanov@example.ru'),
      ]);
    }
    final sourceBytes = Uint8List.fromList(book.save()!);
    final imported = DeviceXlsxImportService.parseBytes(sourceBytes);
    expect(imported.devices.length, rowCount);

    final devices = [
      for (var i = 0; i < imported.devices.length; i++)
        imported.devices[i].copyWith(
          id: i + 1,
          createdAt: DateTime(2026, 12, 29, 10, i % 60, i % 60),
        ),
    ];
    final now = DateTime(2026, 12, 29, 14, 5);

    final dir = Directory.systemTemp.createTempSync('cmdb_big_export_');
    try {
      Future<Uri?> saveToDir({
        required String fileName,
        required Uint8List bytes,
        required String mimeType,
        String? dialogTitle,
        String? initialDirectory,
      }) async {
        final file = File('${dir.path}/$fileName');
        await file.writeAsBytes(bytes, flush: true);
        // Same shape as the Android SAF result for a file in Download.
        return Uri.parse(
          'content://com.android.providers.downloads.documents/document/'
          'primary%3ADownload%2F$fileName',
        );
      }

      // CSV
      final csvText = ExportService.generateCsvDevices(devices);
      expect(csvText.codeUnitAt(0), 0xFEFF, reason: 'CSV must start with BOM');
      final csvResult = await ExportFileService.saveBytes(
        fileName: ExportFileService.deviceFileName(now, 'csv'),
        bytes: Uint8List.fromList(utf8.encode(csvText)),
        mimeType: ExportFileService.mimeCsv,
        saveFile: saveToDir,
      );
      expect(csvResult.status, ExportFileStatus.saved);
      expect(csvResult.location, 'Download/devices_20261229.csv');
      expect(csvResult.userMessage, contains('devices_20261229.csv'));
      final csvFile = File('${dir.path}/devices_20261229.csv');
      expect(csvFile.existsSync(), isTrue);
      final csvRows =
          Csv(autoDetect: false, dynamicTyping: false).decode(csvText.substring(1));
      expect(csvRows.length, rowCount + 1);
      expect(csvRows.first, ExportService.deviceHeaders);
      expect(csvRows.last.contains('SN-${rowCount - 1}-XYZ'), isTrue);

      // XLSX
      final raw = ExportService.generateXlsxDevices(devices);
      final xlsxResult = await ExportFileService.saveBytes(
        fileName: ExportFileService.deviceFileName(now, 'xlsx'),
        bytes: Uint8List.fromList(raw),
        mimeType: ExportFileService.mimeXlsx,
        saveFile: saveToDir,
      );
      expect(xlsxResult.status, ExportFileStatus.saved);
      expect(xlsxResult.location, 'Download/devices_20261229.xlsx');
      final xlsxFile = File('${dir.path}/devices_20261229.xlsx');
      expect(xlsxFile.existsSync(), isTrue);
      final decoded = Excel.decodeBytes(xlsxFile.readAsBytesSync());
      final exportSheet = decoded.sheets.values.first;
      expect(exportSheet.maxRows, rowCount + 1);
      final header = exportSheet.rows.first
          .map((c) => c?.value?.toString() ?? '')
          .toList();
      expect(header, ExportService.deviceHeaders);

      // .cmdb.json
      final jsonText = DeviceExportService.buildExportJson(devices, now);
      final jsonResult = await ExportFileService.saveBytes(
        fileName: ExportFileService.cmdbFileName(now),
        bytes: Uint8List.fromList(utf8.encode(jsonText)),
        mimeType: ExportFileService.mimeJson,
        saveFile: saveToDir,
      );
      expect(jsonResult.status, ExportFileStatus.saved);
      expect(jsonResult.location, 'Download/cmdb_20261229_1405.cmdb.json');
      final map = jsonDecode(
        File('${dir.path}/cmdb_20261229_1405.cmdb.json').readAsStringSync(),
      ) as Map<String, dynamic>;
      expect((map['devices'] as List).length, rowCount);
    } finally {
      dir.deleteSync(recursive: true);
    }
  });

  test('cancelled save dialog reports cancellation and creates no file',
      () async {
    final result = await ExportFileService.saveBytes(
      fileName: 'devices_20261229.csv',
      bytes: Uint8List.fromList(utf8.encode('a,b')),
      mimeType: ExportFileService.mimeCsv,
      saveFile: ({
        required String fileName,
        required Uint8List bytes,
        required String mimeType,
        String? dialogTitle,
        String? initialDirectory,
      }) async =>
          null,
    );
    expect(result.status, ExportFileStatus.cancelled);
    expect(result.isCancelled, isTrue);
    expect(result.userMessage, contains('отменено'));
  });

  test('failed save dialog falls back to cache file and share sheet', () async {
    final cache = Directory.systemTemp.createTempSync('cmdb_export_cache_');
    String? sharedPath;
    String? sharedText;
    try {
      final bytes = Uint8List.fromList(utf8.encode('column\nvalue'));
      final result = await ExportFileService.saveBytes(
        fileName: 'devices_20261229.csv',
        bytes: bytes,
        mimeType: ExportFileService.mimeCsv,
        saveFile: ({
          required String fileName,
          required Uint8List bytes,
          required String mimeType,
          String? dialogTitle,
          String? initialDirectory,
        }) async {
          throw StateError('SAF unavailable');
        },
        shareFile: (path, text) async {
          sharedPath = path;
          sharedText = text;
        },
        cacheDir: () async => cache,
      );
      expect(result.status, ExportFileStatus.shared);
      expect(result.location, sharedPath);
      expect(sharedText, isNotEmpty);
      final file = File(sharedPath!);
      expect(file.existsSync(), isTrue);
      expect(file.readAsBytesSync(), bytes);
    } finally {
      cache.deleteSync(recursive: true);
    }
  });

  test('failed save and failed share returns failed result', () async {
    final cache = Directory.systemTemp.createTempSync('cmdb_export_fail_');
    try {
      final result = await ExportFileService.saveBytes(
        fileName: 'devices_20261229.csv',
        bytes: Uint8List.fromList([1, 2, 3]),
        mimeType: ExportFileService.mimeCsv,
        saveFile: ({
          required String fileName,
          required Uint8List bytes,
          required String mimeType,
          String? dialogTitle,
          String? initialDirectory,
        }) async {
          throw StateError('SAF unavailable');
        },
        shareFile: (path, text) async {
          throw StateError('share unavailable');
        },
        cacheDir: () async => cache,
      );
      expect(result.status, ExportFileStatus.failed);
      expect(result.isFailed, isTrue);
      expect(result.userMessage, contains('Не удалось сохранить файл'));
    } finally {
      cache.deleteSync(recursive: true);
    }
  });

  test('locationFromUri shows folder and file name for SAF results', () {
    expect(
      ExportFileService.locationFromUri(
        Uri.parse(
          'content://com.android.providers.downloads.documents/document/'
          'primary%3ADownload%2Fcmdb_20261229.cmdb.json',
        ),
        'cmdb_20261229.cmdb.json',
      ),
      'Download/cmdb_20261229.cmdb.json',
    );
    final fileUri =
        Uri.parse('file:///storage/emulated/0/Download/devices_20261229.csv');
    expect(
      ExportFileService.locationFromUri(fileUri, 'devices_20261229.csv'),
      fileUri.toFilePath(),
    );
    expect(
      ExportFileService.locationFromUri(Uri.parse(''), 'fallback.csv'),
      'fallback.csv',
    );
  });

  test('export file names carry date and time', () {
    final now = DateTime(2026, 12, 29, 14, 5);
    expect(ExportFileService.deviceFileName(now, 'csv'), 'devices_20261229.csv');
    expect(
      ExportFileService.dayFileName(now, 'xlsx'),
      'cmdb_2026-12-29.xlsx',
    );
    expect(
      ExportFileService.cmdbFileName(now),
      'cmdb_20261229_1405.cmdb.json',
    );
  });

  test('exported id lists are split into batches under SQLite variable limit',
      () {
    final ids = List<int>.generate(1500, (i) => i + 1);
    final chunks = DatabaseHelper.chunkIds(ids);
    expect(chunks.length, 3);
    expect(chunks.every((c) => c.length <= DatabaseHelper.exportChunkSize), isTrue);
    expect(chunks.expand((c) => c).toList(), ids);
    expect(DatabaseHelper.chunkIds([1, 2, 3]).single, [1, 2, 3]);
    expect(DatabaseHelper.chunkIds([]), isEmpty);
  });
}
