import 'dart:convert';
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:csv/csv.dart';
import 'package:excel/excel.dart';
import 'package:xml/xml.dart';

/// Parsers for ODS, XLSB and CSV that convert to an [Excel] workbook,
/// so the common import logic can be reused.
class OdsParser {
  static Excel parse(Uint8List bytes) {
    final zip = ZipDecoder().decodeBytes(bytes);
    ArchiveFile? contentFile;
    for (final f in zip.files) {
      if (f.name == 'content.xml') {
        contentFile = f;
        break;
      }
    }
    if (contentFile == null) {
      throw const FormatException('ODS: не найден content.xml');
    }
    final xmlStr = utf8.decode(contentFile.content as List<int>);
    final doc = XmlDocument.parse(xmlStr);

    final excel = Excel.createExcel();
    if (excel.sheets.containsKey('Sheet1')) excel.delete('Sheet1');

    final nsTable = 'urn:oasis:names:tc:opendocument:xmlns:table:1.0';
    final nsOffice = 'urn:oasis:names:tc:opendocument:xmlns:office:1.0';
    final nsText = 'urn:oasis:names:tc:opendocument:xmlns:text:1.0';

    final tables = doc.findAllElements('table', namespace: nsTable);
    if (tables.isEmpty) {
      throw const FormatException('ODS: не найдены таблицы');
    }

    int sheetIndex = 0;
    for (final table in tables) {
      final name = table.getAttribute('name', namespace: nsTable) ?? 'Sheet${sheetIndex + 1}';
      final sheet = excel[name];
        int rowIdx = 0;
        for (final rowEl in table.findElements('table-row', namespace: nsTable)) {
        final rowRepeat = int.tryParse(rowEl.getAttribute('number-rows-repeated', namespace: nsTable) ?? '1') ?? 1;
        for (int rr = 0; rr < rowRepeat; rr++) {
          int colIdx = 0;
          for (final cellEl in rowEl.findElements('table-cell', namespace: nsTable)) {
            final colRepeat = int.tryParse(cellEl.getAttribute('number-columns-repeated', namespace: nsTable) ?? '1') ?? 1;
            final colSpan = int.tryParse(cellEl.getAttribute('number-columns-spanned', namespace: nsTable) ?? '1') ?? 1;
            final rowSpan = int.tryParse(cellEl.getAttribute('number-rows-spanned', namespace: nsTable) ?? '1') ?? 1;

            final valueType = cellEl.getAttribute('value-type', namespace: nsOffice) ?? '';
            final valueAttr = cellEl.getAttribute('value', namespace: nsOffice);
            final dateAttr = cellEl.getAttribute('date-value', namespace: nsOffice);
            final timeAttr = cellEl.getAttribute('time-value', namespace: nsOffice);
            final boolAttr = cellEl.getAttribute('boolean-value', namespace: nsOffice);

            final textParts = cellEl
                .findAllElements('p', namespace: nsText)
                .map((e) => e.innerText)
                .toList();
            final text = textParts.join('\n');

            CellValue? cellValue;
            if (valueType == 'string') {
              cellValue = TextCellValue(text);
            } else if (valueType == 'float' || valueType == 'percentage' || valueType == 'currency') {
              final d = double.tryParse(valueAttr ?? '');
              if (d != null) {
                if (d == d.truncateToDouble()) {
                  cellValue = IntCellValue(d.toInt());
                } else {
                  cellValue = DoubleCellValue(d);
                }
              } else {
                cellValue = TextCellValue(text);
              }
            } else if (valueType == 'boolean') {
              cellValue = TextCellValue((boolAttr == 'true') ? 'true' : 'false');
            } else if (valueType == 'date') {
              cellValue = TextCellValue(dateAttr ?? text);
            } else if (valueType == 'time') {
              cellValue = TextCellValue(timeAttr ?? text);
            } else {
              if (text.isNotEmpty) {
                cellValue = TextCellValue(text);
              } else if (valueAttr != null) {
                cellValue = TextCellValue(valueAttr);
              }
            }

            final valueToSet = cellValue ?? TextCellValue('');
            for (int cr = 0; cr < colRepeat; cr++) {
              final c = sheet.cell(CellIndex.indexByColumnRow(columnIndex: colIdx + cr, rowIndex: rowIdx));
              c.value = valueToSet;
            }

            if (colSpan > 1 || rowSpan > 1) {
              try {
                sheet.merge(
                  CellIndex.indexByColumnRow(columnIndex: colIdx, rowIndex: rowIdx),
                  CellIndex.indexByColumnRow(columnIndex: colIdx + colSpan - 1, rowIndex: rowIdx + rowSpan - 1),
                );
              } catch (_) {}
            }

            colIdx += colRepeat > 1 ? colRepeat : 1;
            if (colRepeat <= 1) colIdx += 0;
            // advance by colSpan when spanned
            if (colSpan > 1 && colRepeat <= 1) {
              // already advanced? keep simple: advance colIdx by colSpan-1
              colIdx += colSpan - 1;
            }
          }
          rowIdx++;
        }
      }
      // Stop after the first sheet that contains data, so empty/title sheets
      // do not force parsing every table.
      bool hasData = false;
      for (int r = 0; r < sheet.maxRows && r < 20; r++) {
        final row = sheet.row(r);
        if (row.any((c) {
          final v = c?.value;
          if (v == null) return false;
          final t = v is TextCellValue ? v.value.toString() : v.toString();
          return t.trim().isNotEmpty;
        })) {
          hasData = true;
          break;
        }
      }
      if (hasData) {
        sheetIndex++;
        break;
      }
      try {
        excel.delete(name);
      } catch (_) {}
      sheetIndex++;
    }

    if (excel.sheets.isEmpty) {
      excel['Sheet1'];
    }
    return excel;
  }
}

class XlsbParser {
  static Excel parse(Uint8List bytes) {
    final zip = ZipDecoder().decodeBytes(bytes);

    // map rId -> target
    String relsXml = '';
    for (final f in zip.files) {
      if (f.name == 'xl/_rels/workbook.bin.rels') {
        relsXml = utf8.decode(f.content as List<int>);
        break;
      }
    }
    final relMap = <String, String>{};
    if (relsXml.isNotEmpty) {
      final doc = XmlDocument.parse(relsXml);
      for (final rel in doc.findAllElements('Relationship')) {
        final id = rel.getAttribute('Id');
        final target = rel.getAttribute('Target');
        if (id != null && target != null) {
          relMap[id] = target.startsWith('/') ? target.substring(1) : 'xl/$target';
        }
      }
    }

    // read workbook.bin
    Uint8List? wbBytes;
    for (final f in zip.files) {
      if (f.name == 'xl/workbook.bin') {
        wbBytes = f.content as Uint8List;
        break;
      }
    }
    if (wbBytes == null) throw const FormatException('XLSB: нет workbook.bin');

    final sheets = <_XlsbSheet>[];
    // shared strings
    final sst = <String>[];
    Uint8List? ssBytes;
    for (final f in zip.files) {
      if (f.name == 'xl/sharedStrings.bin') {
        ssBytes = f.content as Uint8List;
        break;
      }
    }
    if (ssBytes != null) {
      _parseSharedStrings(ssBytes, sst);
    }

    // parse workbook records
    int pos = 0;
    final data = wbBytes;
    while (pos < data.length) {
      final idRes = _readId(data, pos);
      pos = idRes.$2;
      final lenRes = _readVarInt(data, pos);
      pos = lenRes.$2;
      final recId = idRes.$1;
      final recLen = lenRes.$1;
      final payload = data.sublist(pos, pos + recLen);
      pos += recLen;
      if (recId == 0x019C) {
        // SHEET: skip 4, sheetId int, relId string, name string
        int p = 4;
        p += 4; // sheetId
        // relId string: int len + utf16
        final relLen = _u32(payload, p); p += 4;
        final relId = String.fromCharCodes(_u16list(payload, p, relLen));
        p += relLen * 2;
        final nameLen = _u32(payload, p); p += 4;
        final name = String.fromCharCodes(_u16list(payload, p, nameLen));
        sheets.add(_XlsbSheet(name, relId));
      }
    }

    final excel = Excel.createExcel();
    if (excel.sheets.containsKey('Sheet1') && sheets.isNotEmpty) {
      excel.delete('Sheet1');
    }

    for (final sh in sheets) {
      final target = relMap[sh.relId] ?? 'xl/worksheets/sheet1.bin';
      Uint8List? sheetBytes;
      for (final f in zip.files) {
        if (f.name == target || f.name == target.replaceAll('xl/', '')) {
          sheetBytes = f.content as Uint8List;
          break;
        }
      }
      if (sheetBytes == null) {
        // try by filename
        for (final f in zip.files) {
          if (f.name.endsWith('.bin') && f.name.contains('sheet')) {
            sheetBytes = f.content as Uint8List;
            break;
          }
        }
      }
      if (sheetBytes == null) continue;

      final sheet = excel[sh.name];
      _parseSheet(sheetBytes, sheet, sst);
      bool hasData = false;
      for (int r = 0; r < sheet.maxRows && r < 20; r++) {
        final row = sheet.row(r);
        if (row.any((c) {
          final v = c?.value;
          if (v == null) return false;
          final t = v is TextCellValue ? v.value.toString() : v.toString();
          return t.trim().isNotEmpty;
        })) {
          hasData = true;
          break;
        }
      }
      if (hasData) break;
      try {
        excel.delete(sh.name);
      } catch (_) {}
    }

    if (excel.sheets.isEmpty) excel['Sheet1'];
    return excel;
  }

  static void _parseSharedStrings(Uint8List data, List<String> out) {
    int pos = 0;
    while (pos < data.length) {
      final idRes = _readId(data, pos);
      pos = idRes.$2;
      final lenRes = _readVarInt(data, pos);
      pos = lenRes.$2;
      final payload = data.sublist(pos, pos + lenRes.$1);
      pos += lenRes.$1;
      if (idRes.$1 == 0x019F) {
        // SST: count, unique
        // ignore
      } else if (idRes.$1 == 0x0013) {
        // SI: skip 1, read string
        int p = 1;
        if (p + 4 > payload.length) continue;
        final slen = _u32(payload, p); p += 4;
        if (p + slen * 2 > payload.length) continue;
        final s = String.fromCharCodes(_u16list(payload, p, slen));
        out.add(s);
      }
    }
  }

  static void _parseSheet(Uint8List data, Sheet sheet, List<String> sst) {
    int dataOffset = -1;
    // first pass: find SHEETDATA
    int pos = 0;
    while (pos < data.length) {
      final idRes = _readId(data, pos);
      pos = idRes.$2;
      final lenRes = _readVarInt(data, pos);
      pos = lenRes.$2;
      final payload = data.sublist(pos, pos + lenRes.$1);
      pos += lenRes.$1;
      if (idRes.$1 == 0x0191) {
        dataOffset = pos;
        break;
      }
    }
    if (dataOffset < 0) dataOffset = 0;

    int? currentRow;
    pos = dataOffset;
    while (pos < data.length) {
      final idRes = _readId(data, pos);
      if (idRes.$2 > data.length) break;
      pos = idRes.$2;
      final lenRes = _readVarInt(data, pos);
      if (lenRes.$2 > data.length) break;
      pos = lenRes.$2;
      final recId = idRes.$1;
      final recLen = lenRes.$1;
      if (pos + recLen > data.length) break;
      final payload = data.sublist(pos, pos + recLen);
      pos += recLen;

      if (recId == 0x0192) {
        // SHEETDATA_END
        break;
      } else if (recId == 0x0000) {
        // ROW
        if (payload.length >= 4) {
          currentRow = _u32(payload, 0);
          // row index stored in currentRow
        }
      } else if (recId >= 0x0001 && recId <= 0x000B) {
        if (payload.length < 8) continue;
        final col = _u32(payload, 0);
        // style = _u32(payload, 4)
        CellValue? cv;
        if (recId == 0x0001) {
          cv = TextCellValue(''); // blank, but keep the column position
        } else if (recId == 0x0002) {
          // NUM (rk)
          if (payload.length >= 12) {
            final rk = _u32(payload, 8);
            final d = _rkToNumber(rk);
            cv = _numberToCell(d);
          }
        } else if (recId == 0x0003) {
          // BOOLERR
          if (payload.length >= 9) {
            cv = TextCellValue(payload[8].toString());
          }
        } else if (recId == 0x0004) {
          // BOOL
          if (payload.length >= 9) {
            cv = TextCellValue((payload[8] != 0).toString());
          }
        } else if (recId == 0x0005) {
          // FLOAT
          if (payload.length >= 16) {
            final d = _f64(payload, 8);
            cv = _numberToCell(d);
          }
        } else if (recId == 0x0006) {
          // shared string index
          if (payload.length >= 12) {
            final idx = _u32(payload, 8);
            if (idx >= 0 && idx < sst.length) {
              cv = TextCellValue(sst[idx]);
            }
          }
        } else if (recId == 0x0007) {
          // shared string index
          if (payload.length >= 12) {
            final idx = _u32(payload, 8);
            if (idx >= 0 && idx < sst.length) {
              cv = TextCellValue(sst[idx]);
            }
          }
        } else if (recId == 0x0008) {
          // FORMULA_STRING
          if (payload.length >= 12) {
            final cch = _u32(payload, 8);
            if (12 + cch * 2 <= payload.length) {
              cv = TextCellValue(String.fromCharCodes(_u16list(payload, 12, cch)));
            }
          }
        } else if (recId == 0x0009) {
          if (payload.length >= 16) {
            cv = _numberToCell(_f64(payload, 8));
          }
        } else if (recId == 0x000A) {
          if (payload.length >= 9) {
            cv = TextCellValue((payload[8] != 0).toString());
          }
        } else if (recId == 0x000B) {
          if (payload.length >= 9) {
            cv = TextCellValue(payload[8].toString());
          }
        }

        if (cv != null && currentRow != null) {
          final cell = sheet.cell(CellIndex.indexByColumnRow(columnIndex: col, rowIndex: currentRow));
          cell.value = cv;
        }
      }
    }
  }

  static (int, int) _readId(Uint8List data, int pos) {
    int v = 0;
    int i = pos;
    int shiftBytes = 0;
    for (int k = 0; k < 4; k++) {
      if (i >= data.length) break;
      final b = data[i];
      i++;
      v += b << (8 * k);
      if ((b & 0x80) == 0) break;
    }
    return (v, i);
  }

  static (int, int) _readVarInt(Uint8List data, int pos) {
    int v = 0;
    int i = pos;
    for (int k = 0; k < 4; k++) {
      if (i >= data.length) break;
      final b = data[i];
      i++;
      v += (b & 0x7F) << (7 * k);
      if ((b & 0x80) == 0) break;
    }
    return (v, i);
  }

  static int _u32(Uint8List d, int off) =>
      d[off] | (d[off + 1] << 8) | (d[off + 2] << 16) | (d[off + 3] << 24);

  static List<int> _u16list(Uint8List d, int off, int count) {
    final out = <int>[];
    for (int i = 0; i < count; i++) {
      out.add(d[off + i * 2] | (d[off + i * 2 + 1] << 8));
    }
    return out;
  }

  static double _f64(Uint8List d, int off) {
    final bd = ByteData.sublistView(d, off, off + 8);
    return bd.getFloat64(0, Endian.little);
  }

  static double _rkToNumber(int rk) {
    double value;
    if ((rk & 0x02) != 0) {
      int v = rk >> 2;
      if ((v & 0x20000000) != 0) v = v - 0x40000000;
      value = v.toDouble();
    } else {
      final bytes = Uint8List(8);
      final val = rk & 0xFFFFFFFC;
      bytes[4] = val & 0xFF;
      bytes[5] = (val >> 8) & 0xFF;
      bytes[6] = (val >> 16) & 0xFF;
      bytes[7] = (val >> 24) & 0xFF;
      value = ByteData.sublistView(bytes).getFloat64(0, Endian.little);
    }
    if ((rk & 0x01) != 0) value /= 100.0;
    return value;
  }

  static CellValue _numberToCell(double d) {
    if (d == d.truncateToDouble()) {
      return IntCellValue(d.toInt());
    }
    return DoubleCellValue(d);
  }
}

class _XlsbSheet {
  final String name;
  final String relId;
  _XlsbSheet(this.name, this.relId);
}

class CsvTableParser {
  static Excel parse(Uint8List bytes) {
    // Decode bytes: try UTF-8 (with/without BOM), then CP1251.
    String text;
    if (bytes.length >= 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF) {
      text = utf8.decode(bytes.sublist(3));
    } else {
      try {
        text = utf8.decode(bytes);
      } catch (_) {
        text = _cp1251Decode(bytes);
      }
    }

    // Detect delimiter from first non-empty line.
    String firstLine = '';
    for (final line in text.split(RegExp(r'\r?\n'))) {
      if (line.trim().isNotEmpty) {
        firstLine = line;
        break;
      }
    }
    String delim = ',';
    final counts = <String, int>{};
    for (final d in [',', ';', '\t']) {
      counts[d] = _countDelimiter(firstLine, d);
    }
    int best = -1;
    for (final e in counts.entries) {
      if (e.value > best) {
        best = e.value;
        delim = e.key;
      }
    }
    if (best <= 0) delim = ',';

    List<List<dynamic>> rows;
    try {
      rows = Csv(fieldDelimiter: delim).decode(text);
    } catch (_) {
      rows = text.split(RegExp(r'\r?\n')).map((l) => [l]).toList();
    }

    final excel = Excel.createExcel();
    if (excel.sheets.containsKey('Sheet1')) excel.delete('Sheet1');
    final sheet = excel['Sheet1'];
    for (int r = 0; r < rows.length; r++) {
      for (int c = 0; c < rows[r].length; c++) {
        final v = rows[r][c];
        final cell = sheet.cell(CellIndex.indexByColumnRow(columnIndex: c, rowIndex: r));
        if (v == null) {
          cell.value = TextCellValue('');
        } else {
          cell.value = TextCellValue(v.toString());
        }
      }
    }
    if (excel.sheets.isEmpty) excel['Sheet1'];
    return excel;
  }

  static int _countDelimiter(String line, String delim) {
    // naive count outside quotes
    int count = 0;
    bool inQuotes = false;
    for (int i = 0; i < line.length; i++) {
      final ch = line[i];
      if (ch == '"') {
        inQuotes = !inQuotes;
      } else if (!inQuotes && ch == delim) {
        count++;
      }
    }
    return count;
  }

  static String _cp1251Decode(List<int> bytes) {
    // CP1251 codepage table for 0x80-0xFF.
    const table = [
      0x0402,0x0403,0x201A,0x0453,0x201E,0x2026,0x2020,0x2021,
      0x0409,0x2030,0x040A,0x2039,0x040C,0x040B,0x040F,0x0452,
      0x2018,0x2019,0x201C,0x201D,0x2022,0x2013,0x2014,0x007F,
      0x2116,0x0459,0x203A,0x045C,0x045B,0x045F,0x045E,0x040E,
      0x00A0,0x0401,0x0402,0x0403,0x0404,0x0405,0x0406,0x0407,
      0x0408,0x0409,0x040A,0x040B,0x040C,0x00AD,0x040E,0x040F,
      0x0410,0x0411,0x0412,0x0413,0x0414,0x0415,0x0416,0x0417,
      0x0418,0x0419,0x041A,0x041B,0x041C,0x041D,0x041E,0x041F,
      0x0420,0x0421,0x0422,0x0423,0x0424,0x0425,0x0426,0x0427,
      0x0428,0x0429,0x042A,0x042B,0x042C,0x042D,0x042E,0x042F,
      0x0430,0x0431,0x0432,0x0433,0x0434,0x0435,0x0436,0x0437,
      0x0438,0x0439,0x043A,0x043B,0x043C,0x043D,0x043E,0x043F,
      0x0440,0x0441,0x0442,0x0443,0x0444,0x0445,0x0446,0x0447,
      0x0448,0x0449,0x044A,0x044B,0x044C,0x044D,0x044E,0x044F,
    ];
    final out = StringBuffer();
    for (final b in bytes) {
      if (b < 0x80) {
        out.writeCharCode(b);
      } else {
        final idx = b - 0x80;
        if (idx < table.length) {
          out.writeCharCode(table[idx]);
        } else {
          out.writeCharCode(0xFFFD);
        }
      }
    }
    return out.toString();
  }
}
