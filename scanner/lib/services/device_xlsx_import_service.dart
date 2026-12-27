import 'dart:typed_data';

import 'package:excel/excel.dart';


import '../models/device.dart';
import '../utils/validators.dart';

class XlsxImportData {
  final List<Device> devices;
  final int skippedRows;
  final List<String> headers;

  const XlsxImportData({
    required this.devices,
    required this.skippedRows,
    required this.headers,
  });
}

class DeviceXlsxImportService {
  static const Map<String, List<String>> _synonyms = {
    'type': ['тип', 'type', 'вид', 'видтехники', 'equipmenttype', 'категория'],
    'model': ['модель', 'model'],
    'serialNumber': ['серийныйномер', 'серийный', 'serial', 'serialnumber', 'sn', 's/n', 'серийник'],
    'inventoryNumber': ['инвентарныйномер', 'инвентарный', 'inventory', 'inventorynumber', 'инвномер', 'инв'],
    'responsible': ['ответственный', 'фио', 'owner', 'user', 'сотрудник', 'пользователь'],
    'room': ['кабинет', 'комната', 'room', 'cabinet', 'помещение'],
    'os': ['ос', 'операционнаясистема', 'os', 'operatingsystem'],
    'ip': ['ip', 'ipадрес', 'ipaddress'],
    'hostname': ['имяхоста', 'hostname', 'host', 'имякомпьютера', 'имяпк'],
    'comment': ['примечание', 'комментарий', 'comment', 'note', 'заметка'],
    'mac': ['mac', 'macадрес'],
    'manufactureDate': ['датапроизводства', 'manufacturedate'],
  };

  static XlsxImportData parseBytes(Uint8List bytes) {
    Excel excel;
    try {
      excel = Excel.decodeBytes(bytes);
    } catch (e) {
      throw FormatException('Не удалось прочитать Excel-файл: $e');
    }

    Sheet? sheet;
    for (final name in excel.tables.keys) {
      final s = excel.tables[name];
      if (s != null && s.maxRows > 0) {
        sheet = s;
        break;
      }
    }
    if (sheet == null) {
      throw const FormatException('Файл пуст: нет листов с данными');
    }

    // Ищем строку заголовков среди первых 5 строк.
    int headerRow = -1;
    List<String> headers = <String>[];
    final maxScan = sheet.maxRows < 5 ? sheet.maxRows : 5;
    for (int r = 0; r < maxScan; r++) {
      final row = sheet.row(r);
      final cells = row.map(_cellToString).toList();
      final nonEmpty = cells.where((c) => c.trim().isNotEmpty).length;
      if (nonEmpty < 2) continue;
      final matched = cells
          .map(_norm)
          .where((h) => _synonyms.values.expand((x) => x).contains(h))
          .length;
      if (matched >= 1 || headerRow == -1) {
        headerRow = r;
        headers = cells;
        if (matched >= 1) break;
      }
    }
    if (headerRow < 0) {
      throw const FormatException('Не найдена строка заголовков');
    }

    // Сопоставление колонок.
    final colIndex = <String, int>{};
    for (int i = 0; i < headers.length; i++) {
      final n = _norm(headers[i]);
      for (final entry in _synonyms.entries) {
        if (entry.value.contains(n)) {
          colIndex.putIfAbsent(entry.key, () => i);
        }
      }
    }
    // Запасной вариант: поиск по вхождению.
    if (!colIndex.containsKey('serialNumber') || !colIndex.containsKey('inventoryNumber')) {
      for (int i = 0; i < headers.length; i++) {
        final n = _norm(headers[i]);
        for (final entry in _synonyms.entries) {
          if (colIndex.containsKey(entry.key)) continue;
          if (entry.value.any((s) => n.contains(s) || s.contains(n))) {
            colIndex[entry.key] = i;
          }
        }
      }
    }

    if (!colIndex.containsKey('serialNumber') && !colIndex.containsKey('inventoryNumber')) {
      throw FormatException(
        'Не найдены колонки серийного или инвентарного номера. '
        'Найденные заголовки: ${headers.where((h) => h.trim().isNotEmpty).join(', ')}',
      );
    }

    String getCell(List<Data?> row, int idx) {
      if (idx < 0 || idx >= row.length) return '';
      return _cellToString(row[idx]);
    }

    final devices = <Device>[];
    int skipped = 0;
    for (int r = headerRow + 1; r < sheet.maxRows; r++) {
      final row = sheet.row(r);
      final allEmpty = row.every((c) => _cellToString(c).trim().isEmpty);
      if (allEmpty) continue;

      final serial = colIndex.containsKey('serialNumber')
          ? getCell(row, colIndex['serialNumber']!)
          : '';
      final inv = colIndex.containsKey('inventoryNumber')
          ? getCell(row, colIndex['inventoryNumber']!)
          : '';

      if (serial.trim().isEmpty && inv.trim().isEmpty) {
        skipped++;
        continue;
      }

      final model = colIndex.containsKey('model') ? getCell(row, colIndex['model']!) : '';
      final typeRaw = colIndex.containsKey('type') ? getCell(row, colIndex['type']!) : '';
      final responsible = colIndex.containsKey('responsible') ? getCell(row, colIndex['responsible']!) : '';
      final room = colIndex.containsKey('room') ? getCell(row, colIndex['room']!) : '';
      final os = colIndex.containsKey('os') ? getCell(row, colIndex['os']!) : '';
      final ip = colIndex.containsKey('ip') ? getCell(row, colIndex['ip']!) : '';
      final hostname = colIndex.containsKey('hostname') ? getCell(row, colIndex['hostname']!) : '';
      final comment = colIndex.containsKey('comment') ? getCell(row, colIndex['comment']!) : '';
      final mac = colIndex.containsKey('mac') ? getCell(row, colIndex['mac']!) : '';
      final mdate = colIndex.containsKey('manufactureDate')
          ? getCell(row, colIndex['manufactureDate']!)
          : '';

      final type = _normalizeType(typeRaw, inv);

      devices.add(Device(
        type: type,
        model: model.trim(),
        serialNumber: serial.trim(),
        inventoryNumber: inv.trim(),
        responsible: responsible.trim(),
        room: room.trim(),
        os: os.trim(),
        ip: ip.trim(),
        hostname: hostname.trim(),
        mac: mac.trim(),
        manufactureDate: mdate.trim(),
        comment: comment.trim(),
      ));
    }

    if (devices.isEmpty) {
      throw const FormatException('В файле нет строк с данными устройств');
    }

    return XlsxImportData(
      devices: devices,
      skippedRows: skipped,
      headers: headers.where((h) => h.trim().isNotEmpty).toList(),
    );
  }

  static String _normalizeType(String raw, String inventory) {
    final t = raw.trim().toLowerCase();
    if (t.isEmpty) {
      if (inventory.contains('-')) {
        final p = inventory.split('-').first.toUpperCase();
        if (Validators.inventoryPrefixes.contains(p)) return p;
      }
      return 'PC';
    }
    if (t == 'pc' || t == 'пк' || t.contains('комп') || t.contains('pc')) return 'PC';
    if (t == 'lt' || t.contains('ноут') || t.contains('laptop')) return 'LT';
    if (t == 'mon' || t.contains('монит') || t.contains('monitor')) return 'MON';
    if (t == 'ph' || t.contains('телеф') || t.contains('phone') || t.contains('смарт')) return 'PH';
    if (t == 'prn' || t.contains('принтер') || t.contains('printer')) return 'PRN';
    final up = raw.trim().toUpperCase();
    if (Validators.inventoryPrefixes.contains(up)) return up;
    return 'PC';
  }

  static String _norm(String s) => s.toLowerCase().replaceAll(RegExp(r'\s+'), '');

  static String _cellToString(Data? cell) {
    if (cell == null) return '';
    final v = cell.value;
    if (v == null) return '';
    return v.toString();
  }

}
