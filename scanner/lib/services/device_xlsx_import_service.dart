import 'dart:convert';
import 'package:archive/archive.dart';
import 'dart:async';
import 'dart:isolate';
import 'dart:typed_data';

import 'package:excel/excel.dart';

import 'xls_biff_parser.dart';
import 'spreadsheet_parsers.dart';


import '../models/device.dart';
import '../utils/validators.dart';

class XlsxImportData {
  final List<Device> devices;
  final int skippedRows;
  final List<String> headers;
  final int headerRowIndex;

  const XlsxImportData({
    required this.devices,
    required this.skippedRows,
    required this.headers,
    this.headerRowIndex = 0,
  });
}

class XlsxHeaderInfo {
  final List<String> headers;
  final Map<String, int> autoMapping;
  final int headerRowIndex;

  const XlsxHeaderInfo({
    required this.headers,
    required this.autoMapping,
    required this.headerRowIndex,
  });
}

class DeviceXlsxImportService {
  static const List<String> fields = <String>[
    'type',
    'model',
    'serialNumber',
    'inventoryNumber',
    'responsible',
    'room',
    'os',
    'ip',
    'hostname',
    'mac',
    'manufactureDate',
    'comment',
  ];

  static const Map<String, String> fieldLabels = <String, String>{
    'type': 'Тип',
    'model': 'Модель',
    'serialNumber': 'Серийный номер',
    'inventoryNumber': 'Инвентарный номер',
    'responsible': 'Ответственный',
    'room': 'Кабинет/комната',
    'os': 'ОС',
    'ip': 'IP',
    'hostname': 'Имя хоста',
    'mac': 'MAC',
    'manufactureDate': 'Дата производства',
    'comment': 'Примечание',
  };

  static const Map<String, List<String>> _synonyms = {
    'type': ['тип', 'type', 'вид', 'видтехники', 'equipmenttype', 'категория', 'typeequipment'],
    'model': ['модель', 'model', 'мод'],
    'serialNumber': ['серийныйномер', 'серийный', 'serial', 'serialnumber', 'sn', 'серийник', 'serialno', 'серийныйномер'],
    'inventoryNumber': ['инвентарныйномер', 'инвентарный', 'inventory', 'inventorynumber', 'инвномер', 'инв', 'инвентарныйномер'],
    'responsible': ['ответственный', 'фио', 'owner', 'user', 'сотрудник', 'пользователь', 'responsible', 'материальноответственный'],
    'room': ['кабинет', 'комната', 'room', 'cabinet', 'помещение', 'каб'],
    'os': ['ос', 'операционнаясистема', 'os', 'operatingsystem', 'операционка'],
    'ip': ['ip', 'ipадрес', 'ipaddress'],
    'hostname': ['имяхоста', 'hostname', 'host', 'имякомпьютера', 'имяпк', 'имямашины'],
    'comment': ['примечание', 'комментарий', 'comment', 'note', 'заметка', 'прим'],
    'mac': ['mac', 'macадрес', 'macaddress'],
    'manufactureDate': ['датапроизводства', 'manufacturedate', 'годвыпуска'],
  };

  static XlsxHeaderInfo inspect(Uint8List bytes, {SendPort? progressPort}) {
    final excel = _decode(bytes);
    final sheet = _selectSheet(excel);
    if (sheet.maxRows == 0) {
      throw const FormatException('Файл пуст: нет листов с данными');
    }
    progressPort?.send(0);
    final headerRow = _findHeaderRow(sheet);
    final headers = _readHeaderRow(sheet, headerRow);
    progressPort?.send(sheet.maxRows);
    final cleanHeaders = headers.map((h) => h.trim()).toList();
    final mapping = _autoMap(cleanHeaders);
    return XlsxHeaderInfo(
      headers: cleanHeaders,
      autoMapping: mapping,
      headerRowIndex: headerRow,
    );
  }

  static XlsxImportData parseBytes(Uint8List bytes, {Map<String, int>? columnMap, SendPort? progressPort}) {
    final excel = _decode(bytes);
    final sheet = _selectSheet(excel);
    if (sheet.maxRows == 0) {
      throw const FormatException('Файл пуст: нет листов с данными');
    }

    final headerRow = _findHeaderRow(sheet);
    final headers = _readHeaderRow(sheet, headerRow);
    final cleanHeaders = headers.map((h) => h.trim()).toList();
    final columnCount = cleanHeaders.length;
    final totalRows = sheet.maxRows - headerRow - 1;
    progressPort?.send(0);

    final colIndex = columnMap != null
        ? Map<String, int>.from(columnMap)
        : _autoMap(cleanHeaders);

    if (colIndex.isEmpty) {
      throw FormatException(
        'Не найдены распознанные колонки. '
        'Найденные заголовки: ${cleanHeaders.where((h) => h.trim().isNotEmpty).join(', ')}',
      );
    }

    String getCell(List<Data?> row, int idx) {
      if (idx < 0 || idx >= row.length) return '';
      return _cellToString(row[idx]);
    }

    final devices = <Device>[];
    int skipped = 0;
    for (int r = headerRow + 1; r < sheet.maxRows; r++) {
      final rawRow = sheet.row(r);
      // Normalize row length to the header width: pad missing cells with empty
      // values and ignore cells beyond the header columns. This prevents column
      // shift on jagged rows, blank columns and skipped parser cells.
      final row = List<Data?>.filled(columnCount > 0 ? columnCount : rawRow.length, null);
      for (int i = 0; i < rawRow.length && i < row.length; i++) {
        row[i] = rawRow[i];
      }
      final allEmpty = row.every((c) => _cellToString(c).trim().isEmpty);
      if (allEmpty) continue;
      progressPort?.send(r - headerRow);

      final serial = colIndex.containsKey('serialNumber')
          ? getCell(row, colIndex['serialNumber']!)
          : '';
      final inv = colIndex.containsKey('inventoryNumber')
          ? getCell(row, colIndex['inventoryNumber']!)
          : '';

      // A row is imported if it has at least one non-empty mapped value.
      final anyValue = colIndex.values.any((idx) => getCell(row, idx).trim().isNotEmpty);
      if (!anyValue) {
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

    progressPort?.send(totalRows);
    return XlsxImportData(
      devices: devices,
      skippedRows: skipped,
      headers: cleanHeaders.where((h) => h.trim().isNotEmpty).toList(),
      headerRowIndex: headerRow,
    );
  }

  static Future<XlsxHeaderInfo> inspectAsync(
    Uint8List bytes, {
    void Function(int rows)? onProgress,
  }) async {
    final rp = ReceivePort();
    final completer = Completer<XlsxHeaderInfo>();
    Isolate? isolate;
    try {
      isolate = await Isolate.spawn(
        _inspectIsolateEntry,
        <Object?>[bytes, rp.sendPort],
        errorsAreFatal: true,
      );
      await for (final message in rp) {
        if (message is int) {
          onProgress?.call(message);
        } else if (message is Map) {
          final ok = message['ok'] == true;
          if (ok) {
            completer.complete(message['value'] as XlsxHeaderInfo);
          } else {
            completer.completeError(
              FormatException((message['error'] ?? 'Ошибка чтения').toString()),
            );
          }
          rp.close();
          isolate.kill(priority: Isolate.immediate);
          break;
        }
      }
    } catch (e) {
      rp.close();
      isolate?.kill(priority: Isolate.immediate);
      if (!completer.isCompleted) {
        completer.completeError(e);
      }
    }
    return completer.future;
  }

  static Future<XlsxImportData> parseBytesAsync(
    Uint8List bytes, {
    Map<String, int>? columnMap,
    void Function(int rows)? onProgress,
  }) async {
    final rp = ReceivePort();
    final completer = Completer<XlsxImportData>();
    Isolate? isolate;
    try {
      isolate = await Isolate.spawn(
        _parseBytesIsolateEntry,
        <Object?>[bytes, columnMap, rp.sendPort],
        errorsAreFatal: true,
      );
      await for (final message in rp) {
        if (message is int) {
          onProgress?.call(message);
        } else if (message is Map) {
          final ok = message['ok'] == true;
          if (ok) {
            completer.complete(message['value'] as XlsxImportData);
          } else {
            completer.completeError(
              FormatException((message['error'] ?? 'Ошибка чтения').toString()),
            );
          }
          rp.close();
          isolate.kill(priority: Isolate.immediate);
          break;
        }
      }
    } catch (e) {
      rp.close();
      isolate?.kill(priority: Isolate.immediate);
      if (!completer.isCompleted) {
        completer.completeError(e);
      }
    }
    return completer.future;
  }

  static Excel _decode(Uint8List bytes) {
    // OLE2 compound file -> legacy .xls (BIFF8).
    if (bytes.length >= 4 &&
        bytes[0] == 0xD0 && bytes[1] == 0xCF && bytes[2] == 0x11 && bytes[3] == 0xE0) {
      try {
        return XlsBiffParser.parse(bytes);
      } catch (e) {
        throw FormatException('Не удалось прочитать файл .xls: $e');
      }
    }
    // ZIP container -> xlsx / xlsb / ods
    if (bytes.length >= 4 && bytes[0] == 0x50 && bytes[1] == 0x4B && bytes[2] == 0x03 && bytes[3] == 0x04) {
      try {
        final zip = ZipDecoder().decodeBytes(bytes);
        final names = zip.files.map((f) => f.name).toList();
        final isOds = names.contains('mimetype') &&
            zip.files.firstWhere((f) => f.name == 'mimetype', orElse: () => throw Exception()).content != null &&
            utf8.decode(zip.files.firstWhere((f) => f.name == 'mimetype').content as List<int>).contains('opendocument.spreadsheet');
        final isXlsb = names.contains('xl/workbook.bin');
        if (isOds) {
          return OdsParser.parse(bytes);
        }
        if (isXlsb) {
          return XlsbParser.parse(bytes);
        }
        return Excel.decodeBytes(bytes);
      } catch (e) {
        throw FormatException('Не удалось прочитать Excel-файл: $e');
      }
    }
    // Text -> CSV
    try {
      // Heuristic: treat as text if no NUL bytes in first chunk.
      final sample = bytes.length > 512 ? bytes.sublist(0, 512) : bytes;
      if (!sample.contains(0)) {
        return CsvTableParser.parse(bytes);
      }
    } catch (_) {}
    // Fallback
    try {
      return Excel.decodeBytes(bytes);
    } catch (e) {
      throw FormatException('Не удалось прочитать файл: $e');
    }
  }

  static Sheet _selectSheet(Excel excel) {
    Sheet? best;
    int bestScore = -1;
    int bestRows = -1;
    for (final name in excel.tables.keys) {
      final s = excel.tables[name];
      if (s == null || s.maxRows == 0) continue;
      int hr;
      try {
        hr = _findHeaderRow(s);
      } catch (_) {
        hr = 0;
      }
      final headers = _readHeaderRow(s, hr);
      final nonEmpty = headers.where((h) => h.trim().isNotEmpty).length;
      // Prefer the first sheet that already has a recognizable table, instead
      // of scoring and parsing every sheet.
      if (nonEmpty >= 2) {
        best = s;
        break;
      }
      if (best == null) {
        best = s;
        bestRows = s.maxRows;
      }
    }
    if (best == null) {
      throw const FormatException('Файл пуст: нет листов с данными');
    }
    return best;
  }

  static int _findHeaderRow(Sheet sheet) {
    int bestRow = -1;
    int bestMatch = -1;
    int bestNonEmpty = -1;
    final limit = sheet.maxRows < 20 ? sheet.maxRows : 20;
    for (int r = 0; r < limit; r++) {
      final headers = _readHeaderRow(sheet, r);
      final nonEmpty = headers.where((c) => c.trim().isNotEmpty).length;
      if (nonEmpty < 2) continue;
      final matched = _matchedCount(headers);
      if (matched > bestMatch || (matched == bestMatch && nonEmpty > bestNonEmpty)) {
        bestRow = r;
        bestMatch = matched;
        bestNonEmpty = nonEmpty;
      }
    }
    if (bestRow < 0) {
      for (int r = 0; r < limit; r++) {
        final headers = _readHeaderRow(sheet, r);
        final nonEmpty = headers.where((c) => c.trim().isNotEmpty).length;
        if (nonEmpty >= 1) {
          bestRow = r;
          break;
        }
      }
    }
    if (bestRow < 0) bestRow = 0;
    return bestRow;
  }

  static List<String> _readHeaderRow(Sheet sheet, int rowIndex) {
    List<Data?> row;
    try {
      row = sheet.row(rowIndex);
    } catch (_) {
      return <String>[];
    }
    final cells = row.map(_cellToString).toList();
    // Expand merged cells so a merged header fills all its columns.
    for (final span in sheet.spannedItems) {
      final parts = span.split(':');
      if (parts.length != 2) continue;
      CellIndex start;
      CellIndex end;
      try {
        start = CellIndex.indexByString(parts[0]);
        end = CellIndex.indexByString(parts[1]);
      } catch (_) {
        continue;
      }
      if (rowIndex < start.rowIndex || rowIndex > end.rowIndex) continue;
      Data? topLeft;
      try {
        topLeft = sheet.cell(start);
      } catch (_) {
        topLeft = null;
      }
      final val = _cellToString(topLeft);
      if (val.trim().isEmpty) continue;
      for (int c = start.columnIndex; c <= end.columnIndex; c++) {
        if (c >= 0 && c < cells.length && cells[c].trim().isEmpty) {
          cells[c] = val;
        }
      }
    }
    return cells;
  }

  static int _matchedCount(List<String> headers) {
    return headers
        .map(_norm)
        .where((h) => _synonyms.values.expand((x) => x).contains(h))
        .length;
  }

  static Map<String, int> _autoMap(List<String> headers) {
    final colIndex = <String, int>{};
    final used = <int>{};
    // Exact match.
    for (int i = 0; i < headers.length; i++) {
      final n = _norm(headers[i]);
      if (n.isEmpty) continue;
      for (final entry in _synonyms.entries) {
        if (colIndex.containsKey(entry.key)) continue;
        if (used.contains(i)) continue;
        if (entry.value.contains(n)) {
          colIndex[entry.key] = i;
          used.add(i);
        }
      }
    }
    // Fallback: substring match.
    for (final entry in _synonyms.entries) {
      if (colIndex.containsKey(entry.key)) continue;
      for (int i = 0; i < headers.length; i++) {
        if (used.contains(i)) continue;
        final n = _norm(headers[i]);
        if (n.isEmpty) continue;
        if (entry.value.any((s) => n.contains(s) || s.contains(n))) {
          colIndex[entry.key] = i;
          used.add(i);
          break;
        }
      }
    }
    return colIndex;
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

  static String _norm(String s) => s.toLowerCase().replaceAll(RegExp(r'[^a-zа-яё0-9]'), '');

  static String _cellToString(Data? cell) {
    if (cell == null) return '';
    final v = cell.value;
    if (v == null) return '';
    if (v is IntCellValue) return v.value.toString();
    if (v is DoubleCellValue) {
      final d = v.value;
      if (d == d.truncateToDouble()) return d.toInt().toString();
      return d.toString();
    }
    if (v is TextCellValue) {
      return v.value.toString();
    }
    if (v is DateCellValue) {
      return '${v.year.toString().padLeft(4, '0')}-${v.month.toString().padLeft(2, '0')}-${v.day.toString().padLeft(2, '0')}';
    }
    if (v is TimeCellValue) return v.toString();
    if (v is BoolCellValue) return v.value.toString();
    if (v is FormulaCellValue) return v.toString();
    return v.toString();
  }
}
void _inspectIsolateEntry(List<Object?> message) {
  final bytes = message[0] as Uint8List;
  final response = message[1] as SendPort;
  try {
    final info = DeviceXlsxImportService.inspect(bytes, progressPort: response);
    response.send(<String, Object?>{'ok': true, 'value': info});
  } catch (e) {
    response.send(<String, Object?>{'ok': false, 'error': e.toString()});
  }
}

void _parseBytesIsolateEntry(List<Object?> message) {
  final bytes = message[0] as Uint8List;
  final columnMap = message[1] as Map<String, int>?;
  final response = message[2] as SendPort;
  try {
    final data = DeviceXlsxImportService.parseBytes(
      bytes,
      columnMap: columnMap,
      progressPort: response,
    );
    response.send(<String, Object?>{'ok': true, 'value': data});
  } catch (e) {
    response.send(<String, Object?>{'ok': false, 'error': e.toString()});
  }
}
