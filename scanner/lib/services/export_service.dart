import 'package:csv/csv.dart';
import 'package:excel/excel.dart';
import '../models/entry.dart';
import '../models/device.dart';

class ExportService {
  static const List<String> headers = [
    'Дата',
    'Время',
    'Сканированный код',
    'Серийный номер',
    'Инвентарный номер',
    'Ответственный',
    'Кабинет',
    'ОС',
    'IP',
    'Имя хоста',
  ];

  static String formatDate(DateTime d) =>
      '${d.day.toString().padLeft(2, '0')}.${d.month.toString().padLeft(2, '0')}.${d.year}';

  static String formatTime(DateTime d) =>
      '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}:${d.second.toString().padLeft(2, '0')}';

  static List<List<dynamic>> toRows(List<Entry> entries) {
    return entries
        .map((e) => [
              formatDate(e.createdAt),
              formatTime(e.createdAt),
              e.scannedCode,
              e.serialNumber,
              e.inventoryNumber,
              e.responsible,
              e.room,
              e.os,
              e.ip,
              e.hostname,
            ])
        .toList();
  }

  static String generateCsv(List<Entry> entries) {
    final rows = <List<dynamic>>[headers, ...toRows(entries)];
    final csvText = csv.encode(rows);
    return '\ufeff$csvText';
  }

  static List<int> generateXlsx(List<Entry> entries) {
    final excel = Excel.createExcel();
    final sheet = excel['CMDB'];
    // Remove default sheet if present
    if (excel.sheets.containsKey('Sheet1')) {
      excel.delete('Sheet1');
    }
    sheet.appendRow(headers.map((h) => TextCellValue(h)).toList());
    for (final row in toRows(entries)) {
      sheet.appendRow(row.map((v) => TextCellValue(v.toString())).toList());
    }
    final bytes = excel.save();
    if (bytes == null) {
      throw Exception('Failed to generate XLSX');
    }
    return bytes;
  }

  // --- devices ---

  static List<List<dynamic>> deviceToRows(List<Device> devices) {
    return devices
        .map((d) => [
              formatDate(d.createdAt),
              formatTime(d.createdAt),
              d.serialNumber,
              d.serialNumber,
              d.inventoryNumber,
              d.responsible,
              d.room,
              d.os,
              d.ip,
              d.hostname,
            ])
        .toList();
  }

  static String generateCsvDevices(List<Device> devices) {
    final rows = <List<dynamic>>[headers, ...deviceToRows(devices)];
    final csvText = csv.encode(rows);
    return '\ufeff$csvText';
  }

  static List<int> generateXlsxDevices(List<Device> devices) {
    final excel = Excel.createExcel();
    final sheet = excel['CMDB'];
    if (excel.sheets.containsKey('Sheet1')) {
      excel.delete('Sheet1');
    }
    sheet.appendRow(headers.map((h) => TextCellValue(h)).toList());
    for (final row in deviceToRows(devices)) {
      sheet.appendRow(row.map((v) => TextCellValue(v.toString())).toList());
    }
    final bytes = excel.save();
    if (bytes == null) {
      throw Exception('Failed to generate XLSX');
    }
    return bytes;
  }
}