import 'dart:convert';
import 'package:archive/archive.dart';
import 'dart:async';
import 'dart:isolate';
import 'dart:typed_data';

import 'package:excel/excel.dart';

import 'xls_biff_parser.dart';
import 'spreadsheet_parsers.dart';
import 'xlsx_reader.dart';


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
    'responsible': ['фио', 'ответственный', 'owner', 'user', 'сотрудник', 'пользователь', 'responsible', 'материальноответственный'],
    'room': ['кабинет', 'комната', 'room', 'cabinet', 'помещение', 'каб'],
    'os': ['ос', 'операционнаясистема', 'os', 'operatingsystem', 'операционка'],
    'ip': ['ip', 'ipадрес', 'ipaddress'],
    'hostname': ['имяхоста', 'hostname', 'host', 'имякомпьютера', 'имяпк', 'имямашины'],
    'comment': ['примечание', 'комментарий', 'comment', 'note', 'заметка', 'прим'],
    'mac': ['mac', 'macадрес', 'macaddress'],
    'manufactureDate': ['датапроизводства', 'manufacturedate', 'годвыпуска'],
  };

  static XlsxHeaderInfo inspect(Uint8List bytes, {SendPort? progressPort}) {
    final tables = _decodeTables(bytes);
    final sheet = _selectSheet(tables);
    if (sheet.maxRows == 0) {
      throw const FormatException('Файл пуст: нет листов с данными');
    }
    progressPort?.send(0);
    final headerRow = _findHeaderRow(sheet);
    final headers = _readHeaderRow(sheet, headerRow);
    progressPort?.send(sheet.maxRows);
    final cleanHeaders = headers.map(_cleanHeader).toList();
    final mapping = _autoMap(cleanHeaders);
    return XlsxHeaderInfo(
      headers: cleanHeaders,
      autoMapping: mapping,
      headerRowIndex: headerRow,
    );
  }

  static XlsxImportData parseBytes(Uint8List bytes, {Map<String, int>? columnMap, SendPort? progressPort}) {
    final tables = _decodeTables(bytes);
    final sheet = _selectSheet(tables);
    if (sheet.maxRows == 0) {
      throw const FormatException('Файл пуст: нет листов с данными');
    }

    final headerRow = _findHeaderRow(sheet);
    final headers = _readHeaderRow(sheet, headerRow);
    final cleanHeaders = headers.map(_cleanHeader).toList();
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

    String getCell(List<String> row, int idx) {
      if (idx < 0 || idx >= row.length) return '';
      return row[idx];
    }

    final devices = <Device>[];
    int skipped = 0;
    for (int r = headerRow + 1; r < sheet.maxRows; r++) {
      final rawRow = sheet.row(r);
      // Normalize row length to the header width: pad missing cells with empty
      // values and ignore cells beyond the header columns. This prevents column
      // shift on jagged rows, blank columns and skipped parser cells.
      final row = List<String>.filled(columnCount > 0 ? columnCount : rawRow.length, '');
      for (int i = 0; i < rawRow.length && i < row.length; i++) {
        row[i] = XlsxReader.cleanText(rawRow[i]).trim();
      }
      final allEmpty = row.every((c) => c.isEmpty);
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

  /// Turns any read error into a short Russian message without Dart exception
  /// class names, so the UI can show a clear reason.
  static String describeError(Object error) {
    var msg = error is FormatException ? error.message : error.toString();
    msg = msg.trim();
    msg = msg.replaceFirst(
      RegExp(r'^(FormatException|Exception|StateError|Error|ArgumentError|UnsupportedError|RangeError|XmlParserException|FileSystemException)\s*:\s*'),
      '',
    );
    final lower = msg.toLowerCase();
    if (lower.contains('null check operator')) {
      return 'в файле есть пустые или повреждённые ячейки, которые не удалось прочитать';
    }
    if (lower.contains('out of memory') || lower.contains('outofmemory')) {
      return 'файл слишком большой для обработки на телефоне';
    }
    if (lower.contains('rangeerror') || lower.contains('index out of')) {
      return 'файл содержит некорректные ссылки на ячейки или стили';
    }
    if (lower.contains('xml') && (lower.contains('parse') || lower.contains('expected'))) {
      return 'файл повреждён: не удалось прочитать внутренние данные Excel';
    }
    if (msg.isEmpty) return 'неизвестная ошибка';
    return msg;
  }

  static String _cleanHeader(String s) => XlsxReader.cleanText(s).trim();

  static List<XlsxTable> _decodeTables(Uint8List bytes) {
    // OLE2 compound file -> legacy .xls (BIFF8).
    if (bytes.length >= 4 &&
        bytes[0] == 0xD0 && bytes[1] == 0xCF && bytes[2] == 0x11 && bytes[3] == 0xE0) {
      try {
        return _tablesFromExcel(XlsBiffParser.parse(bytes));
      } catch (e) {
        throw FormatException('Не удалось прочитать файл .xls: ${describeError(e)}');
      }
    }
    // ZIP container -> xlsx / xlsb / ods
    if (bytes.length >= 4 && bytes[0] == 0x50 && bytes[1] == 0x4B && bytes[2] == 0x03 && bytes[3] == 0x04) {
      var isOds = false;
      var isXlsb = false;
      try {
        final zip = ZipDecoder().decodeBytes(bytes);
        for (final f in zip.files) {
          final lower = f.name.toLowerCase().replaceAll('\\', '/');
          if (lower == 'xl/workbook.bin' || lower.endsWith('/workbook.bin')) {
            isXlsb = true;
          }
          if (lower == 'mimetype') {
            final content = f.content;
            if (content is List<int>) {
              try {
                if (utf8
                    .decode(content, allowMalformed: true)
                    .contains('opendocument.spreadsheet')) {
                  isOds = true;
                }
              } catch (_) {}
            }
          }
        }
      } catch (_) {
        // Not a readable ZIP: the XLSX reader reports a clear error below.
      }
      if (isOds) {
        try {
          return _tablesFromExcel(OdsParser.parse(bytes));
        } catch (e) {
          throw FormatException('Не удалось прочитать файл ODS: ${describeError(e)}');
        }
      }
      if (isXlsb) {
        try {
          return _tablesFromExcel(XlsbParser.parse(bytes));
        } catch (e) {
          throw FormatException('Не удалось прочитать файл XLSB: ${describeError(e)}');
        }
      }
      return XlsxReader.read(bytes);
    }
    // Text -> CSV
    try {
      // Heuristic: treat as text if no NUL bytes in first chunk.
      final sample = bytes.length > 512 ? bytes.sublist(0, 512) : bytes;
      if (!sample.contains(0)) {
        return _tablesFromExcel(CsvTableParser.parse(bytes));
      }
    } catch (e) {
      throw FormatException('Не удалось прочитать текстовую таблицу: ${describeError(e)}');
    }
    throw const FormatException(
        'Файл не похож на таблицу Excel, CSV, XLS, XLSB или ODS');
  }

  /// Converts workbooks created by the legacy parsers (.xls, .xlsb, .ods, .csv)
  /// into the same plain text tables as the XLSX reader.
  static List<XlsxTable> _tablesFromExcel(Excel excel) {
    final tables = <XlsxTable>[];
    Map<String, Sheet> sheets;
    try {
      sheets = excel.tables;
    } catch (_) {
      return tables;
    }
    for (final entry in sheets.entries) {
      final sheet = entry.value;
      final maxRows = sheet.maxRows;
      final maxCols = sheet.maxColumns;
      final rows = <int, List<String>>{};
      for (int r = 0; r < maxRows; r++) {
        List<Data?> raw;
        try {
          raw = sheet.row(r);
        } catch (_) {
          continue;
        }
        final cells = List<String>.filled(maxCols > 0 ? maxCols : raw.length, '');
        var hasValue = false;
        for (int c = 0; c < cells.length && c < raw.length; c++) {
          final text = XlsxReader.cleanText(_cellToString(raw[c]));
          cells[c] = text;
          if (text.trim().isNotEmpty) hasValue = true;
        }
        if (hasValue) rows[r] = cells;
      }
      var last = -1;
      rows.forEach((r, _) {
        if (r > last) last = r;
      });
      tables.add(XlsxTable(
        name: entry.key,
        rows: rows,
        maxRows: last + 1,
        maxColumns: maxCols,
      ));
    }
    return tables;
  }

  static XlsxTable _selectSheet(List<XlsxTable> tables) {
    XlsxTable? best;
    for (final s in tables) {
      if (s.maxRows == 0) continue;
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
      best ??= s;
    }
    if (best == null) {
      throw const FormatException('Файл пуст: нет листов с данными');
    }
    return best;
  }

  static int _findHeaderRow(XlsxTable sheet) {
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

  static List<String> _readHeaderRow(XlsxTable sheet, int rowIndex) {
    List<String> row;
    try {
      row = sheet.row(rowIndex);
    } catch (_) {
      return <String>[];
    }
    return row.map(_cleanHeader).toList();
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
    // Fallback: substring match. Synonyms are checked in their listed order,
    // so «ФИО» wins over the generic «пользователь» in «Описание (пользователь)».
    for (final entry in _synonyms.entries) {
      if (colIndex.containsKey(entry.key)) continue;
      for (final syn in entry.value) {
        var matched = false;
        for (int i = 0; i < headers.length; i++) {
          if (used.contains(i)) continue;
          final n = _norm(headers[i]);
          if (n.isEmpty) continue;
          if (n == syn || n.contains(syn) || syn.contains(n)) {
            colIndex[entry.key] = i;
            used.add(i);
            matched = true;
            break;
          }
        }
        if (matched) break;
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
    String result;
    if (v is IntCellValue) {
      result = v.value.toString();
    } else if (v is DoubleCellValue) {
      final d = v.value;
      result = (d == d.truncateToDouble()) ? d.toInt().toString() : d.toString();
    } else if (v is TextCellValue) {
      result = v.value.toString();
    } else if (v is DateCellValue) {
      result =
          '${v.year.toString().padLeft(4, '0')}-${v.month.toString().padLeft(2, '0')}-${v.day.toString().padLeft(2, '0')}';
    } else if (v is TimeCellValue) {
      result = v.toString();
    } else if (v is BoolCellValue) {
      result = v.value.toString();
    } else if (v is FormulaCellValue) {
      result = v.toString();
    } else {
      result = v.toString();
    }
    return XlsxReader.cleanText(result);
  }
}
void _inspectIsolateEntry(List<Object?> message) {
  final bytes = message[0] as Uint8List;
  final response = message[1] as SendPort;
  try {
    final info = DeviceXlsxImportService.inspect(bytes, progressPort: response);
    response.send(<String, Object?>{'ok': true, 'value': info});
  } catch (e) {
    response.send(<String, Object?>{
      'ok': false,
      'error': DeviceXlsxImportService.describeError(e),
    });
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
    response.send(<String, Object?>{
      'ok': false,
      'error': DeviceXlsxImportService.describeError(e),
    });
  }
}
