import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/entry.dart';
import 'package:cmdb_scanner/models/device.dart';
import 'package:cmdb_scanner/services/export_service.dart';
import 'package:cmdb_scanner/services/device_export_service.dart';
import 'package:cmdb_scanner/services/cmdb_export_service.dart';

void main() {
  test('exported CSV can be written to a temp file', () async {
    final entry = Entry(scannedCode: 'CODE1', createdAt: DateTime(2026, 1, 1, 10, 0, 0));
    final csv = ExportService.generateCsv([entry]);
    final dir = Directory.systemTemp.createTempSync('cmdb_test_');
    try {
      final file = File('${dir.path}/out.csv');
      await file.writeAsString(csv, encoding: utf8, flush: true);
      final read = await file.readAsString(encoding: utf8);
      expect(read, contains('CODE1'));
      expect(read.length, greaterThan(0));
    } finally {
      dir.deleteSync(recursive: true);
    }
  });

  test('exported XLSX can be written to a temp file', () async {
    final entry = Entry(scannedCode: 'CODE2', createdAt: DateTime(2026, 1, 1, 10, 0, 0));
    final bytes = ExportService.generateXlsx([entry]);
    final dir = Directory.systemTemp.createTempSync('cmdb_test_');
    try {
      final file = File('${dir.path}/out.xlsx');
      await file.writeAsBytes(bytes, flush: true);
      final read = await file.readAsBytes();
      expect(read, bytes);
      expect(read.isNotEmpty, true);
    } finally {
      dir.deleteSync(recursive: true);
    }
  });

  test('exported CMDB JSON for devices can be written to a temp file', () async {
    final devices = [Device(id: 1, serialNumber: 'SN1', model: 'HP')];
    final json = DeviceExportService.buildExportJson(devices, DateTime(2026, 1, 1));
    final dir = Directory.systemTemp.createTempSync('cmdb_test_');
    try {
      final file = File('${dir.path}/out.cmdb.json');
      await file.writeAsString(json, encoding: utf8, flush: true);
      final read = await file.readAsString(encoding: utf8);
      expect(read, contains('SN1'));
    } finally {
      dir.deleteSync(recursive: true);
    }
  });

  test('exported CMDB JSON for entries can be written to a temp file', () async {
    final entry = Entry(scannedCode: 'CODE', serialNumber: 'SER', cmdbDeviceId: 'dev1');
    final json = CmdbExportService.buildExportJson([entry], DateTime(2026, 1, 1));
    final dir = Directory.systemTemp.createTempSync('cmdb_test_');
    try {
      final file = File('${dir.path}/out.cmdb.json');
      await file.writeAsString(json, encoding: utf8, flush: true);
      final read = await file.readAsString(encoding: utf8);
      expect(read, contains('dev1'));
    } finally {
      dir.deleteSync(recursive: true);
    }
  });
}
