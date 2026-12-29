import 'package:csv/csv.dart';
import 'package:excel/excel.dart';
import '../models/entry.dart';
import '../models/device.dart';

class ExportService {
  // Day list export (Entry). Contains every Entry field:
  // createdAt is split into "Дата" and "Время", id is the database key.
  static const List<String> headers = [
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

  // Local device list export (Device).
  static const List<String> deviceHeaders = [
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
              e.model,
              e.inventoryNumber,
              e.responsible,
              e.room,
              e.os,
              e.ip,
              e.hostname,
              e.mac,
              e.cpu,
              e.ramGb?.toString() ?? '',
              e.diskGb?.toString() ?? '',
              e.location,
              e.department,
              e.status,
              e.comment,
              e.manufactureDate,
              e.warrantyUntil,
              e.cmdbDeviceId ?? '',
              e.validFrom ?? '',
              e.exported ? 'да' : 'нет',
            ])
        .toList();
  }

  static String generateCsv(List<Entry> entries) {
    final rows = <List<dynamic>>[headers, ...toRows(entries)];
    final csvText = csv.encode(rows);
    return '\ufeff$csvText';
  }

  static List<int> generateXlsx(List<Entry> entries) {
    return _buildXlsx(headers, toRows(entries));
  }

  // --- devices ---

  static List<List<dynamic>> deviceToRows(List<Device> devices) {
    return devices
        .map((d) => [
              formatDate(d.createdAt),
              formatTime(d.createdAt),
              d.serialNumber,
              d.serialNumber,
              d.model,
              d.inventoryNumber,
              d.responsible,
              d.room,
              d.os,
              d.ip,
              d.hostname,
              d.mac,
            ])
        .toList();
  }

  static String generateCsvDevices(List<Device> devices) {
    final rows = <List<dynamic>>[deviceHeaders, ...deviceToRows(devices)];
    final csvText = csv.encode(rows);
    return '\ufeff$csvText';
  }

  static List<int> generateXlsxDevices(List<Device> devices) {
    return _buildXlsx(deviceHeaders, deviceToRows(devices));
  }

  static List<int> _buildXlsx(List<String> headers, List<List<dynamic>> rows) {
    final excel = Excel.createExcel();
    final sheet = excel['CMDB'];
    // Remove default sheet if present
    if (excel.sheets.containsKey('Sheet1')) {
      excel.delete('Sheet1');
    }
    sheet.appendRow(headers.map((h) => TextCellValue(h)).toList());
    for (final row in rows) {
      sheet.appendRow(row.map((v) => TextCellValue(v.toString())).toList());
    }
    final bytes = excel.save();
    if (bytes == null) {
      throw Exception('Failed to generate XLSX');
    }
    return bytes;
  }
}
