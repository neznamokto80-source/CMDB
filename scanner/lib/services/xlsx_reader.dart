import 'dart:convert';
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:xml/xml.dart';

/// A sheet with text cell values. Rows are sparse: [row] returns an empty
/// list for a missing or blank row. Merged cells are already expanded.
class XlsxTable {
  final String name;
  final Map<int, List<String>> _rows;
  final int maxRows;
  final int maxColumns;

  const XlsxTable({
    required this.name,
    required Map<int, List<String>> rows,
    required this.maxRows,
    required this.maxColumns,
  }) : _rows = rows;

  List<String> row(int index) => _rows[index] ?? const <String>[];
}

/// Robust XLSX reader. It reads the ZIP parts and XML directly instead of using
/// the `excel` package decoder, so empty cells, empty rows, merged cells,
/// mixed cell types and non-standard sheet names or paths do not crash it.
class XlsxReader {
  static const Set<int> _builtinDateFmtIds = {
    14, 15, 16, 17, 18, 19, 20, 21, 22,
    27, 28, 29, 30, 31, 32, 33, 34, 35, 36,
    45, 46, 47,
    50, 51, 52, 53, 54, 55, 56, 57, 58,
  };

  static List<XlsxTable> read(Uint8List bytes) {
    final Archive archive;
    try {
      archive = ZipDecoder().decodeBytes(bytes);
    } catch (_) {
      throw const FormatException(
          'Не удалось открыть файл: архив Excel повреждён или это не XLSX');
    }

    final files = <String, ArchiveFile>{};
    for (final f in archive.files) {
      if (f.name.endsWith('/')) continue;
      files[_normZipPath(f.name)] = f;
    }

    // Main workbook path: root relationships, then the usual location.
    var workbookPath = 'xl/workbook.xml';
    final rootRels = _readText(files, '_rels/.rels');
    if (rootRels != null) {
      try {
        final doc = XmlDocument.parse(rootRels);
        for (final rel in _byLocal(doc, 'Relationship')) {
          final type = (_attr(rel, 'Type') ?? '').toLowerCase();
          final target = _attr(rel, 'Target');
          if (target == null || !type.endsWith('officedocument')) continue;
          final resolved = _normZipPath(_resolve('', target));
          if (files.containsKey(resolved)) {
            workbookPath = resolved;
            break;
          }
        }
      } catch (_) {
        // Fall back to the standard path.
      }
    }
    if (!files.containsKey(_normZipPath(workbookPath))) {
      final alt = files.keys
          .where((k) => k == 'xl/workbook.xml' || k.endsWith('/workbook.xml'))
          .toList();
      if (alt.isNotEmpty) workbookPath = alt.first;
    }

    final workbookText = _readText(files, workbookPath);
    if (workbookText == null) {
      throw const FormatException(
          'В файле не найдена книга Excel (xl/workbook.xml). Файл повреждён или это не XLSX');
    }

    final workbookDir = _dirOf(workbookPath);
    final relsPath = _relsPath(workbookDir, workbookPath);
    final sheetTargets = <String, String>{};
    String? sharedStringsPath;
    String? stylesPath;

    final relsText = _readText(files, relsPath);
    if (relsText != null) {
      try {
        final doc = XmlDocument.parse(relsText);
        for (final rel in _byLocal(doc, 'Relationship')) {
          final id = _attr(rel, 'Id');
          final type = (_attr(rel, 'Type') ?? '').toLowerCase();
          final target = _attr(rel, 'Target');
          final mode = (_attr(rel, 'TargetMode') ?? '').toLowerCase();
          if (target == null || mode == 'external') continue;
          if (target.startsWith('http://') || target.startsWith('https://')) {
            continue;
          }
          final resolved = _normZipPath(_resolve(workbookDir, target));
          if (type.endsWith('/worksheet')) {
            if (id != null) sheetTargets[id] = resolved;
          } else if (type.endsWith('/sharedstrings')) {
            sharedStringsPath = resolved;
          } else if (type.endsWith('/styles')) {
            stylesPath = resolved;
          }
        }
      } catch (_) {
        // A damaged rels file is not fatal: sheets are also found by name.
      }
    }

    // Shared strings (may be missing, for example in files with inline strings).
    final sharedStrings = <String>[];
    if (sharedStringsPath != null) {
      final text = _readText(files, sharedStringsPath);
      if (text != null) {
        try {
          final doc = XmlDocument.parse(text);
          for (final si in _byLocal(doc, 'si')) {
            sharedStrings.add(cleanText(_richText(si)));
          }
        } catch (_) {
          // Keep an empty table: cells with shared strings will fall back to raw text.
        }
      }
    }

    // Cell styles: only number formats are needed (to turn dates into text).
    var xfNumFmtIds = <int>[];
    final customFormats = <int, String>{};
    if (stylesPath != null) {
      final text = _readText(files, stylesPath);
      if (text != null) {
        try {
          final doc = XmlDocument.parse(text);
          for (final nf in _byLocal(doc, 'numFmt')) {
            final id = int.tryParse((_attr(nf, 'numFmtId') ?? '').trim());
            final code = _attr(nf, 'formatCode');
            if (id != null && code != null) customFormats[id] = code;
          }
          for (final cx in _byLocal(doc, 'cellXfs')) {
            final ids = <int>[];
            for (final xf in _children(cx, 'xf')) {
              ids.add(int.tryParse((_attr(xf, 'numFmtId') ?? '').trim()) ?? 0);
            }
            if (ids.isNotEmpty) xfNumFmtIds = ids;
            break;
          }
        } catch (_) {
          // Ignore styles: dates will be shown as numbers, but parsing continues.
        }
      }
    }

    final tables = <XlsxTable>[];
    try {
      final doc = XmlDocument.parse(workbookText);
      var date1904 = false;
      for (final pr in _byLocal(doc, 'workbookPr')) {
        final v = (_attr(pr, 'date1904') ?? '').toLowerCase();
        date1904 = v == '1' || v == 'true';
        break;
      }
      final sheetNodes = _byLocal(doc, 'sheet').toList();
      var index = 0;
      for (final node in sheetNodes) {
        index++;
        final rawName = (_attr(node, 'name') ?? '').trim();
        final name = rawName.isEmpty ? 'Лист$index' : rawName;
        final rid = _attrQualified(node, 'r:id') ?? _attr(node, 'id');
        String? target;
        if (rid != null) target = sheetTargets[rid];
        if (target == null || !files.containsKey(target)) {
          final guess = _normZipPath('$workbookDir/worksheets/sheet$index.xml');
          if (files.containsKey(guess)) target = guess;
        }
        if (target == null || !files.containsKey(target)) continue;
        final sheetText = _readText(files, target);
        if (sheetText == null) continue;
        try {
          tables.add(_parseSheet(
            name,
            sheetText,
            sharedStrings,
            xfNumFmtIds,
            customFormats,
            date1904,
          ));
        } catch (_) {
          // Skip a damaged sheet and try the other sheets.
        }
      }
    } catch (_) {
      throw const FormatException(
          'Не удалось прочитать структуру книги Excel: файл повреждён');
    }

    if (tables.isEmpty) {
      throw const FormatException('В книге Excel нет читаемых листов');
    }
    return tables;
  }

  static XlsxTable _parseSheet(
    String name,
    String xmlText,
    List<String> sharedStrings,
    List<int> xfNumFmtIds,
    Map<int, String> customFormats,
    bool date1904,
  ) {
    final doc = XmlDocument.parse(xmlText);
    final rows = <int, Map<int, String>>{};

    final merges = <List<int>>[];
    for (final m in _byLocal(doc, 'mergeCell')) {
      final ref = _attr(m, 'ref');
      if (ref == null) continue;
      final range = _parseRange(ref);
      if (range != null) merges.add(range);
    }

    final dataNodes = _byLocal(doc, 'sheetData').toList();
    if (dataNodes.isNotEmpty) {
      final sheetData = dataNodes.first;
      var lastRow = -1;
      for (final rowEl in _children(sheetData, 'row')) {
        int rowIdx;
        final r = int.tryParse((_attr(rowEl, 'r') ?? '').trim());
        if (r != null && r > 0) {
          rowIdx = r - 1;
        } else {
          rowIdx = lastRow + 1;
        }
        lastRow = rowIdx;
        if (rowIdx < 0 || rowIdx > 1048575) continue;

        int lastCol = -1;
        for (final cellEl in _children(rowEl, 'c')) {
          int colIdx;
          final ref = _attr(cellEl, 'r');
          final parsedCol = ref != null ? _columnFromRef(ref) : null;
          if (parsedCol != null) {
            colIdx = parsedCol;
          } else {
            colIdx = lastCol + 1;
          }
          lastCol = colIdx;
          if (colIdx < 0 || colIdx > 16383) continue;
          final value = _readCell(
              cellEl, sharedStrings, xfNumFmtIds, customFormats, date1904);
          if (value.isEmpty) continue;
          rows.putIfAbsent(rowIdx, () => <int, String>{})[colIdx] = value;
        }
      }
    }

    // Expand merged cells: the top-left value fills every cell of the range.
    for (final m in merges) {
      final r1 = m[0], c1 = m[1], r2 = m[2], c2 = m[3];
      if (r2 < r1 || c2 < c1) continue;
      final topLeft = rows[r1]?[c1];
      if (topLeft == null || topLeft.isEmpty) continue;
      final area = (r2 - r1 + 1) * (c2 - c1 + 1);
      if (area <= 0 || area > 20000) continue;
      for (var r = r1; r <= r2; r++) {
        final rowMap = rows.putIfAbsent(r, () => <int, String>{});
        for (var c = c1; c <= c2; c++) {
          rowMap.putIfAbsent(c, () => topLeft);
        }
      }
    }

    var maxRow = -1;
    var maxCol = -1;
    rows.forEach((r, cells) {
      cells.forEach((c, v) {
        if (v.isEmpty) return;
        if (r > maxRow) maxRow = r;
        if (c > maxCol) maxCol = c;
      });
    });

    final dense = <int, List<String>>{};
    if (maxRow >= 0 && maxCol >= 0) {
      rows.forEach((r, cells) {
        if (r < 0 || r > maxRow) return;
        final list = List<String>.filled(maxCol + 1, '');
        cells.forEach((c, v) {
          if (c >= 0 && c <= maxCol && v.isNotEmpty) list[c] = v;
        });
        if (list.any((v) => v.isNotEmpty)) dense[r] = list;
      });
    }
    var lastRowWithData = -1;
    dense.forEach((r, _) {
      if (r > lastRowWithData) lastRowWithData = r;
    });
    return XlsxTable(
      name: name,
      rows: dense,
      maxRows: lastRowWithData + 1,
      maxColumns: dense.isEmpty ? 0 : maxCol + 1,
    );
  }

  static String _readCell(
    XmlElement cellEl,
    List<String> sharedStrings,
    List<int> xfNumFmtIds,
    Map<int, String> customFormats,
    bool date1904,
  ) {
    final type = (_attr(cellEl, 't') ?? '').trim().toLowerCase();
    final vEl = _child(cellEl, 'v');
    final vText = vEl?.innerText ?? '';
    final fEl = _child(cellEl, 'f');
    final formula = (fEl?.innerText ?? '').trim();
    final styleIdx = int.tryParse((_attr(cellEl, 's') ?? '').trim()) ?? -1;

    switch (type) {
      case 's':
        final idx = int.tryParse(vText.trim());
        if (idx != null && idx >= 0 && idx < sharedStrings.length) {
          return sharedStrings[idx];
        }
        return cleanText(vText);
      case 'inlinestr':
        final isEl = _child(cellEl, 'is');
        if (isEl == null) return cleanText(vText);
        return cleanText(_richText(isEl));
      case 'str':
        if (vText.isNotEmpty) return cleanText(vText);
        if (formula.isNotEmpty) return cleanText('=$formula');
        return '';
      case 'b':
        final b = vText.trim().toLowerCase();
        if (b == '1' || b == 'true') return 'true';
        if (b == '0' || b == 'false') return 'false';
        return cleanText(vText);
      case 'e':
        return cleanText(vText);
      case 'd':
        return cleanText(vText);
      default:
        final raw = vText.trim();
        if (raw.isEmpty) {
          if (formula.isNotEmpty) return cleanText('=$formula');
          return '';
        }
        final num = double.tryParse(raw);
        if (num == null) return cleanText(vText);
        final numFmtId = (styleIdx >= 0 && styleIdx < xfNumFmtIds.length)
            ? xfNumFmtIds[styleIdx]
            : 0;
        if (_isDateFormat(numFmtId, customFormats[numFmtId])) {
          final date = _formatExcelDate(num, date1904);
          if (date != null) return date;
        }
        if (num.isFinite &&
            num == num.truncateToDouble() &&
            num.abs() < 1e15) {
          return num.toInt().toString();
        }
        return raw;
    }
  }

  static bool _isDateFormat(int id, String? custom) {
    if (_builtinDateFmtIds.contains(id)) return true;
    if (custom == null || custom.isEmpty) return false;
    var code = custom;
    code = code.replaceAll(RegExp(r'"[^"]*"'), '');
    code = code.replaceAll(RegExp(r'\[[^\]]*\]'), '');
    code = code.replaceAll(RegExp(r'\\.'), '');
    return RegExp(r'[ymdhs]', caseSensitive: false).hasMatch(code);
  }

  static String? _formatExcelDate(double serial, bool date1904) {
    if (!serial.isFinite || serial < 0 || serial > 2958466) return null;
    final days = serial.floor();
    final fraction = serial - days;
    final base = date1904
        ? DateTime.utc(1904, 1, 1)
        : DateTime.utc(1899, 12, 30);
    var dt = base.add(Duration(days: days));
    var totalSeconds = (fraction * 86400).round();
    if (totalSeconds >= 86400) {
      dt = dt.add(const Duration(days: 1));
      totalSeconds -= 86400;
    }
    String two(int v) => v.toString().padLeft(2, '0');
    final date =
        '${dt.year.toString().padLeft(4, '0')}-${two(dt.month)}-${two(dt.day)}';
    if (totalSeconds == 0) return date;
    final h = totalSeconds ~/ 3600;
    final m = (totalSeconds % 3600) ~/ 60;
    final s = totalSeconds % 60;
    return '$date ${two(h)}:${two(m)}:${two(s)}';
  }

  static String _richText(XmlElement root) {
    final buffer = StringBuffer();
    for (final t in _byLocal(root, 't')) {
      var inPhonetic = false;
      for (XmlNode? p = t.parent; p != null; p = p.parent) {
        if (p is XmlElement && p.name.local == 'rPh') {
          inPhonetic = true;
          break;
        }
      }
      if (!inPhonetic) buffer.write(t.innerText);
    }
    return buffer.toString();
  }

  /// Removes BOM, zero-width spaces and non-breaking spaces, normalizes line
  /// endings. Leading and trailing spaces are removed by the import service.
  static String cleanText(String input) {
    if (input.isEmpty) return '';
    return input
        .replaceAll('\uFEFF', '')
        .replaceAll('\u200B', '')
        .replaceAll('\u00A0', ' ')
        .replaceAll('\r\n', '\n')
        .replaceAll('\r', '\n');
  }

  static String _sanitizeXml(String input) {
    final withoutBom =
        input.startsWith('\uFEFF') ? input.substring(1) : input;
    // Control characters that are illegal in XML 1.0 (e.g. in export files).
    return withoutBom
        .replaceAll(RegExp(r'[\x00-\x08\x0B\x0C\x0E-\x1F]'), '');
  }

  static String? _readText(Map<String, ArchiveFile> files, String path) {
    final file = files[_normZipPath(path)];
    if (file == null) return null;
    try {
      file.decompress();
    } catch (_) {
      // Stored (uncompressed) entries are already readable.
    }
    final content = file.content;
    if (content is! List<int>) return null;
    try {
      return _sanitizeXml(utf8.decode(content, allowMalformed: true));
    } catch (_) {
      return null;
    }
  }

  static String _normZipPath(String path) {
    var p = path.replaceAll('\\', '/');
    p = p.replaceAll(RegExp(r'^/+'), '');
    final parts = <String>[];
    for (final rawSeg in p.split('/')) {
      var seg = rawSeg;
      try {
        seg = Uri.decodeComponent(seg);
      } catch (_) {}
      seg = seg.replaceAll('\\', '/');
      for (final sub in seg.split('/')) {
        if (sub.isEmpty || sub == '.') continue;
        if (sub == '..') {
          if (parts.isNotEmpty) parts.removeLast();
          continue;
        }
        parts.add(sub);
      }
    }
    return parts.join('/').toLowerCase();
  }

  static String _resolve(String baseDir, String target) {
    var t = target.replaceAll('\\', '/').trim();
    if (t.startsWith('/')) return t.substring(1);
    if (baseDir.isEmpty) return t;
    return '$baseDir/$t';
  }

  static String _dirOf(String path) {
    final p = path.replaceAll('\\', '/');
    final i = p.lastIndexOf('/');
    return i < 0 ? '' : p.substring(0, i);
  }

  static String _relsPath(String dir, String filePath) {
    final base = filePath.replaceAll('\\', '/').split('/').last;
    return dir.isEmpty ? '_rels/$base.rels' : '$dir/_rels/$base.rels';
  }

  static List<int>? _parseRange(String ref) {
    final parts = ref.trim().replaceAll(r'$', '').split(':');
    if (parts.length != 2) return null;
    final a = _parseCellRef(parts[0]);
    final b = _parseCellRef(parts[1]);
    if (a == null || b == null) return null;
    return [
      a[0] < b[0] ? a[0] : b[0],
      a[1] < b[1] ? a[1] : b[1],
      a[0] > b[0] ? a[0] : b[0],
      a[1] > b[1] ? a[1] : b[1],
    ];
  }

  static List<int>? _parseCellRef(String ref) {
    final m = RegExp(r'^\$?([A-Za-z]{1,3})\$?(\d+)$').firstMatch(ref.trim());
    if (m == null) return null;
    final col = _columnFromLetters(m.group(1)!) - 1;
    final row = int.tryParse(m.group(2)!);
    if (row == null || row <= 0 || col < 0) return null;
    return [row - 1, col];
  }

  static int? _columnFromRef(String ref) {
    final m = RegExp(r'^\$?([A-Za-z]{1,3})').firstMatch(ref.trim());
    if (m == null) return null;
    return _columnFromLetters(m.group(1)!) - 1;
  }

  static int _columnFromLetters(String letters) {
    var col = 0;
    for (final c in letters.toUpperCase().codeUnits) {
      col = col * 26 + (c - 64);
    }
    return col;
  }

  static Iterable<XmlElement> _byLocal(XmlNode root, String local) sync* {
    for (final node in root.descendants) {
      if (node is XmlElement && node.name.local == local) yield node;
    }
  }

  static List<XmlElement> _children(XmlElement parent, String local) =>
      parent.childElements.where((c) => c.name.local == local).toList();

  static XmlElement? _child(XmlElement parent, String local) {
    for (final c in parent.childElements) {
      if (c.name.local == local) return c;
    }
    return null;
  }

  static String? _attr(XmlElement el, String local) {
    for (final a in el.attributes) {
      if (a.name.local == local) return a.value;
    }
    return null;
  }

  static String? _attrQualified(XmlElement el, String qualified) {
    for (final a in el.attributes) {
      if (a.name.qualified == qualified) return a.value;
    }
    return null;
  }
}
