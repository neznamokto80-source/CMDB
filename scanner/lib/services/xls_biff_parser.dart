import 'dart:typed_data';

import 'package:excel/excel.dart';

/// Reads legacy Excel 97-2003 (.xls, BIFF8) workbooks into an [Excel] object,
/// so the same import logic as for .xlsx can be reused.
class XlsBiffParser {
  static Excel parse(Uint8List bytes) {
    final wb = _readWorkbookStream(bytes);
    return _parseWorkbook(wb);
  }

  // ---------- OLE2 container ----------

  static Uint8List _readWorkbookStream(Uint8List data) {
    if (data.length < 512) {
      throw const FormatException('Файл слишком мал для OLE2');
    }
    final sectorSize = 1 << _u16(data, 0x1E);
    final miniSectorSize = 1 << _u16(data, 0x20);
    final numFat = _u32(data, 0x2C);
    final firstDir = _u32(data, 0x30);
    final miniCutoff = _u32(data, 0x38);
    final firstMiniFat = _u32(data, 0x3C);
    final numMiniFat = _u32(data, 0x40);
    final firstDifat = _u32(data, 0x44);
    final numDifat = _u32(data, 0x48);

    // DIFAT
    final difat = <int>[];
    for (int i = 0; i < 109; i++) {
      difat.add(_u32(data, 0x4C + i * 4));
    }
    int nextDifat = firstDifat;
    for (int i = 0; i < numDifat; i++) {
      if (nextDifat >= 0xFFFFFFFA) break;
      final off = (nextDifat + 1) * sectorSize;
      for (int j = 0; j < sectorSize ~/ 4; j++) {
        difat.add(_u32(data, off + j * 4));
      }
      nextDifat = _u32(data, off + (sectorSize ~/ 4 - 1) * 4);
    }

    // FAT
    final fat = <int>[];
    for (final sid in difat.take(numFat)) {
      if (sid >= 0xFFFFFFFA) continue;
      final off = (sid + 1) * sectorSize;
      for (int j = 0; j < sectorSize ~/ 4; j++) {
        fat.add(_u32(data, off + j * 4));
      }
    }

    Uint8List readChain(int start, List<int> table, int secSize) {
      final out = BytesBuilder();
      int sid = start;
      final seen = <int>{};
      while (sid < 0xFFFFFFFA && !seen.contains(sid)) {
        seen.add(sid);
        final off = (sid + 1) * secSize;
        out.add(data.sublist(off, off + secSize));
        sid = (sid < table.length) ? table[sid] : 0xFFFFFFFE;
      }
      return out.toBytes();
    }

    final dirData = readChain(firstDir, fat, sectorSize);
    // Parse directory entries
    final entries = <_DirEntry>[];
    for (int i = 0; i + 128 <= dirData.length; i += 128) {
      final e = dirData.sublist(i, i + 128);
      final nameLen = _u16(e, 0x40);
      String name = '';
      if (nameLen > 0) {
        final raw = e.sublist(0, nameLen - (nameLen % 2 == 0 ? 2 : 1));
        // names are UTF-16LE
        final chars = <int>[];
        for (int j = 0; j + 1 < raw.length; j += 2) {
          chars.add(raw[j] | (raw[j + 1] << 8));
        }
        name = String.fromCharCodes(chars);
      }
      final type = e[0x42];
      final start = _u32(e, 0x74);
      final size = _u64(e, 0x78);
      if (type == 1 || type == 2 || type == 5) {
        entries.add(_DirEntry(name, type, start, size));
      }
    }

    final root = entries.firstWhere((e) => e.type == 5, orElse: () => throw const FormatException('OLE2: нет Root Entry'));
    final miniStream = readChain(root.start, fat, sectorSize).sublist(0, root.size.clamp(0, 1 << 30));

    final miniFat = <int>[];
    if (numMiniFat > 0) {
      final mf = readChain(firstMiniFat, fat, sectorSize);
      for (int i = 0; i + 4 <= mf.length; i += 4) {
        miniFat.add(_u32(mf, i));
      }
    }

    Uint8List readStream(int start, int size) {
      if (size < miniCutoff) {
        final out = BytesBuilder();
        int sid = start;
        final seen = <int>{};
        while (sid < 0xFFFFFFFA && !seen.contains(sid)) {
          seen.add(sid);
          final off = sid * miniSectorSize;
          final end = (off + miniSectorSize).clamp(0, miniStream.length);
          out.add(miniStream.sublist(off, end));
          sid = (sid < miniFat.length) ? miniFat[sid] : 0xFFFFFFFE;
        }
        final bytes = out.toBytes();
        return bytes.length > size ? bytes.sublist(0, size) : bytes;
      }
      final bytes = readChain(start, fat, sectorSize);
      return bytes.length > size ? bytes.sublist(0, size) : bytes;
    }

    for (final e in entries) {
      if (e.type == 2 && (e.name.toLowerCase() == 'workbook' || e.name.toLowerCase() == 'book')) {
        return readStream(e.start, e.size);
      }
    }
    throw const FormatException('OLE2: не найден поток Workbook');
  }

  // ---------- BIFF8 workbook ----------

  static Excel _parseWorkbook(Uint8List wb) {
    // Collect logical records.
    final records = <_Rec>[];
    int pos = 0;
    while (pos + 4 <= wb.length) {
      final rid = _u16(wb, pos);
      final rlen = _u16(wb, pos + 2);
      if (pos + 4 + rlen > wb.length) break;
      records.add(_Rec(rid, wb.sublist(pos + 4, pos + 4 + rlen)));
      pos += 4 + rlen;
    }

    // DATEMODE
    int dateMode = 0;
    for (final r in records) {
      if (r.id == 0x0022 && r.payload.length >= 2) {
        dateMode = _u16(r.payload, 0);
        break;
      }
    }

    // FORMAT map: ifmt -> format string
    final formats = <int, String>{};
    for (final r in records) {
      if (r.id == 0x041E && r.payload.length >= 5) {
        final ifmt = _u16(r.payload, 0);
        final cch = _u16(r.payload, 2);
        final grbit = r.payload[4];
        String s;
        if ((grbit & 0x01) != 0) {
          // UTF-16
          final units = <int>[];
          for (int i = 0; i < cch; i++) {
            units.add(_u16(r.payload, 5 + i * 2));
          }
          s = String.fromCharCodes(units);
        } else {
          final bytes = r.payload.sublist(5, 5 + cch);
          s = String.fromCharCodes(bytes);
        }
        formats[ifmt] = s;
      }
    }

    // XF list: index -> format index
    final xfFormat = <int>[];
    for (final r in records) {
      if (r.id == 0x00E0 && r.payload.length >= 4) {
        xfFormat.add(_u16(r.payload, 2));
      }
    }

    // SST
    final sst = <String>[];
    _Rec? sstRec;
    int sstIdx = -1;
    for (int i = 0; i < records.length; i++) {
      if (records[i].id == 0x00FC) {
        sstRec = records[i];
        sstIdx = i;
        break;
      }
    }
    if (sstRec != null) {
      // collect CONTINUE records following
      final datatab = <Uint8List>[sstRec.payload];
      int j = sstIdx + 1;
      while (j < records.length && records[j].id == 0x003C) {
        datatab.add(records[j].payload);
        j++;
      }
      final unique = _u32(sstRec.payload, 4);
      _parseSst(datatab, unique, sst);
    }

    // BOUNDSHEET
    final sheets = <_SheetInfo>[];
    for (final r in records) {
      if (r.id == 0x0085 && r.payload.length >= 7) {
        final off = _u32(r.payload, 0);
        final grbit = _u16(r.payload, 4);
        final type = grbit & 0x000F;
        // name: short unicode string
        int p = 6;
        final cch = r.payload[p];
        p++;
        final flags = r.payload[p];
        p++;
        String name;
        if ((flags & 0x01) != 0) {
          final units = <int>[];
          for (int i = 0; i < cch; i++) {
            units.add(_u16(r.payload, p + i * 2));
          }
          name = String.fromCharCodes(units);
          p += cch * 2;
        } else {
          name = String.fromCharCodes(r.payload.sublist(p, p + cch));
          p += cch;
        }
        if (type == 0x0000) {
          sheets.add(_SheetInfo(name, off));
        }
      }
    }

    final excel = Excel.createExcel();
    // remove default empty sheet if we will add sheets
    if (sheets.isNotEmpty && excel.sheets.containsKey('Sheet1')) {
      excel.delete('Sheet1');
    }

    for (final sh in sheets) {
      final sheet = excel[sh.name];
      // parse records starting at offset
      int p = sh.offset;
      // find BOF
      // read records until EOF
      // We need to walk from offset; ensure within bounds
      while (p + 4 <= wb.length) {
        final rid = _u16(wb, p);
        final rlen = _u16(wb, p + 2);
        if (p + 4 + rlen > wb.length) break;
        final payload = wb.sublist(p + 4, p + 4 + rlen);
        p += 4 + rlen;
        if (rid == 0x0809) {
          // BOF; continue
          continue;
        }
        if (rid == 0x000A) {
          // EOF
          break;
        }
        if (rid == 0x003C) {
          // CONTINUE; skip
          continue;
        }
        _handleSheetRecord(rid, payload, sheet, sst, xfFormat, formats, dateMode);
      }
      if (_sheetHasData(sheet)) break;
    }

    if (excel.sheets.isEmpty) {
      // fallback: create empty sheet
      excel['Sheet1'];
    }
    return excel;
  }

  static void _handleSheetRecord(
    int rid,
    Uint8List payload,
    Sheet sheet,
    List<String> sst,
    List<int> xfFormat,
    Map<int, String> formats,
    int dateMode,
  ) {
    switch (rid) {
      case 0x00FD: // LABELSST
        if (payload.length < 10) return;
        final row = _u16(payload, 0);
        final col = _u16(payload, 2);
        final xf = _u16(payload, 4);
        final idx = _u32(payload, 6);
        String val = '';
        if (idx >= 0 && idx < sst.length) val = sst[idx];
        _setCell(sheet, row, col, TextCellValue(val), xf, xfFormat, formats, dateMode, isText: true);
        break;
      case 0x0203: // NUMBER
        if (payload.length < 14) return;
        final row = _u16(payload, 0);
        final col = _u16(payload, 2);
        final xf = _u16(payload, 4);
        final d = _f64(payload, 6);
        _setNumber(sheet, row, col, xf, d, xfFormat, formats, dateMode);
        break;
      case 0x027E: // RK
        if (payload.length < 10) return;
        final row = _u16(payload, 0);
        final col = _u16(payload, 2);
        final xf = _u16(payload, 4);
        final rk = _u32(payload, 6);
        final d = _rkToNumber(rk);
        _setNumber(sheet, row, col, xf, d, xfFormat, formats, dateMode);
        break;
      case 0x00BD: // MULRK
        if (payload.length < 6) return;
        final row = _u16(payload, 0);
        final firstCol = _u16(payload, 2);
        int p = 4;
        int col = firstCol;
        while (p + 6 <= payload.length - 2) {
          final xf = _u16(payload, p);
          final rk = _u32(payload, p + 2);
          final d = _rkToNumber(rk);
          _setNumber(sheet, row, col, xf, d, xfFormat, formats, dateMode);
          col++;
          p += 6;
        }
        break;
      case 0x0204: // LABEL (BIFF7/8 string inline)
        if (payload.length < 7) return;
        final row = _u16(payload, 0);
        final col = _u16(payload, 2);
        final xf = _u16(payload, 4);
        final cch = _u16(payload, 6);
        int off = 8;
        // grbit at off? In BIFF8 LABEL: cch(2) then grbit(1)? Actually LABEL record: row(2) col(2) xf(2) cch(2) then string bytes (no grbit? BIFF7 has no grbit; BIFF8 LABEL includes grbit?).
        // We'll attempt: if off+1 <= len, check if cch chars fit as ascii
        // Simpler: treat remaining as latin-1 / utf16? Use grbit at off.
        if (off >= payload.length) return;
        final grbit = payload[off];
        off++;
        String val;
        if ((grbit & 0x01) != 0) {
          final units = <int>[];
          for (int i = 0; i < cch; i++) {
            units.add(_u16(payload, off + i * 2));
          }
          val = String.fromCharCodes(units);
        } else {
          val = String.fromCharCodes(payload.sublist(off, off + cch));
        }
        _setCell(sheet, row, col, TextCellValue(val), xf, xfFormat, formats, dateMode, isText: true);
        break;
      case 0x0006: // FORMULA
        if (payload.length < 14) return;
        final row = _u16(payload, 0);
        final col = _u16(payload, 2);
        final xf = _u16(payload, 4);
        // result is 8 bytes at offset 6
        // special if first two bytes 0xFFFF
        final a = _u16(payload, 6);
        final b = _u16(payload, 8);
        if (a == 0xFFFF) {
          // special
          final type = payload[8 + 2]; // ?
          // type: 0 string, 1 bool, 2 error, 3 empty
          if (type == 0) {
            // string result follows in STRING record; we can't access here easily; set empty
            _setCell(sheet, row, col, TextCellValue(''), xf, xfFormat, formats, dateMode, isText: true);
          } else if (type == 1) {
            final v = payload[9];
            _setCell(sheet, row, col, BoolCellValue(v != 0), xf, xfFormat, formats, dateMode, isText: false);
          } else {
            _setCell(sheet, row, col, TextCellValue(''), xf, xfFormat, formats, dateMode, isText: true);
          }
        } else {
          final d = _f64(payload, 6);
          _setNumber(sheet, row, col, xf, d, xfFormat, formats, dateMode);
        }
        break;
      case 0x00E5: // MERGEDCELLS
        // payload: count (2) then ranges (8 bytes each): rowFirst, rowLast, colFirst, colLast
        if (payload.length < 2) return;
        final count = _u16(payload, 0);
        int off = 2;
        for (int i = 0; i < count; i++) {
          if (off + 8 > payload.length) break;
          final r1 = _u16(payload, off);
          final r2 = _u16(payload, off + 2);
          final c1 = _u16(payload, off + 4);
          final c2 = _u16(payload, off + 6);
          off += 8;
          try {
            sheet.merge(
              CellIndex.indexByColumnRow(columnIndex: c1, rowIndex: r1),
              CellIndex.indexByColumnRow(columnIndex: c2, rowIndex: r2),
            );
          } catch (_) {}
        }
        break;
      case 0x0001: // BLANK
        if (payload.length < 6) return;
        final row = _u16(payload, 0);
        final col = _u16(payload, 2);
        // Keep the cell position so blank columns do not shift later data.
        _setCell(sheet, row, col, TextCellValue(''), 0, xfFormat, formats, dateMode, isText: true);
        break;
      case 0x00BE: // MULBLANK
        if (payload.length < 6) return;
        final row = _u16(payload, 0);
        final firstCol = _u16(payload, 2);
        final lastCol = _u16(payload, payload.length - 2);
        int p = 4;
        for (int col = firstCol; col <= lastCol; col++) {
          // xf is stored for each column; advance by 2 bytes.
          if (p + 2 <= payload.length - 2) p += 2;
          _setCell(sheet, row, col, TextCellValue(''), 0, xfFormat, formats, dateMode, isText: true);
        }
        break;
      default:
        break;
    }
  }

  static void _setNumber(
    Sheet sheet,
    int row,
    int col,
    int xf,
    double d,
    List<int> xfFormat,
    Map<int, String> formats,
    int dateMode,
  ) {
    final fmtStr = _formatString(xf, xfFormat, formats);
    if (_isDateFormat(fmtStr)) {
      final s = _excelDateToString(d, dateMode);
      _setCell(sheet, row, col, TextCellValue(s), xf, xfFormat, formats, dateMode, isText: true);
    } else {
      if (d == d.truncateToDouble() && d.abs() < 9007199254740992) {
        _setCell(sheet, row, col, IntCellValue(d.toInt()), xf, xfFormat, formats, dateMode, isText: false);
      } else {
        _setCell(sheet, row, col, DoubleCellValue(d), xf, xfFormat, formats, dateMode, isText: false);
      }
    }
  }

  static bool _sheetHasData(Sheet sheet) {
    final limit = sheet.maxRows < 20 ? sheet.maxRows : 20;
    for (int r = 0; r < limit; r++) {
      final row = sheet.row(r);
      if (row.where((c) {
        final v = c?.value;
        if (v == null) return false;
        final t = v is TextCellValue ? v.value.toString() : v.toString();
        return t.trim().isNotEmpty;
      }).length >= 2) {
        return true;
      }
    }
    return sheet.maxRows > 0;
  }

  static void _setCell(
    Sheet sheet,
    int row,
    int col,
    CellValue value,
    int xf,
    List<int> xfFormat,
    Map<int, String> formats,
    int dateMode, {
    required bool isText,
  }) {
    final cell = sheet.cell(CellIndex.indexByColumnRow(columnIndex: col, rowIndex: row));
    cell.value = value;
  }

  static String _formatString(int xf, List<int> xfFormat, Map<int, String> formats) {
    if (xf < 0 || xf >= xfFormat.length) return '';
    final fi = xfFormat[xf];
    return formats[fi] ?? '';
  }

  static bool _isDateFormat(String fmt) {
    final lower = fmt.toLowerCase();
    // remove quoted strings
    final cleaned = lower.replaceAll(RegExp(r'"[^"]*"'), '');
    return RegExp(r'[ymdhs]').hasMatch(cleaned);
  }

  static String _excelDateToString(double serial, int dateMode) {
    // Excel serial date
    final epoch = dateMode == 1 ? DateTime(1904, 1, 1) : DateTime(1899, 12, 30);
    final days = serial.floor();
    final frac = serial - days;
    var dt = epoch.add(Duration(days: days));
    final ms = (frac * 86400000).round();
    dt = dt.add(Duration(milliseconds: ms));
    final hasTime = frac.abs() > 1e-9;
    if (hasTime) {
      return '${dt.year.toString().padLeft(4, '0')}-${dt.month.toString().padLeft(2, '0')}-${dt.day.toString().padLeft(2, '0')} '
          '${dt.hour.toString().padLeft(2, '0')}:${dt.minute.toString().padLeft(2, '0')}:${dt.second.toString().padLeft(2, '0')}';
    }
    return '${dt.year.toString().padLeft(4, '0')}-${dt.month.toString().padLeft(2, '0')}-${dt.day.toString().padLeft(2, '0')}';
  }

  static double _rkToNumber(int rk) {
    double value;
    if ((rk & 0x02) != 0) {
      int v = rk >> 2;
      // sign extend from 30 bits
      if ((v & 0x20000000) != 0) v = v - 0x40000000;
      value = v.toDouble();
    } else {
      final bytes = Uint8List(8);
      final bd = ByteData.sublistView(bytes);
      // place rk (with flags cleared) into high 4 bytes, little-endian
      final val = rk & 0xFFFFFFFC;
      bytes[4] = val & 0xFF;
      bytes[5] = (val >> 8) & 0xFF;
      bytes[6] = (val >> 16) & 0xFF;
      bytes[7] = (val >> 24) & 0xFF;
      value = bd.getFloat64(0, Endian.little);
    }
    if ((rk & 0x01) != 0) value /= 100.0;
    return value;
  }

  static void _parseSst(List<Uint8List> datatab, int nstrings, List<String> out) {
    int datainx = 0;
    Uint8List data = datatab[0];
    int datalen = data.length;
    int pos = 8;
    for (int i = 0; i < nstrings; i++) {
      if (pos + 2 > datalen) {
        // boundary
        datainx++;
        if (datainx >= datatab.length) break;
        data = datatab[datainx];
        datalen = data.length;
        pos = 0;
      }
      final nchars = _u16(data, pos);
      pos += 2;
      int options = data[pos];
      pos += 1;
      int rtcount = 0;
      int phosz = 0;
      if ((options & 0x08) != 0) {
        if (pos + 2 > datalen) {
          datainx++;
          data = datatab[datainx];
          datalen = data.length;
          pos = 0;
        }
        rtcount = _u16(data, pos);
        pos += 2;
      }
      if ((options & 0x04) != 0) {
        if (pos + 4 > datalen) {
          datainx++;
          data = datatab[datainx];
          datalen = data.length;
          pos = 0;
        }
        phosz = _i32(data, pos);
        pos += 4;
      }
      final buf = StringBuffer();
      int charsgot = 0;
      while (true) {
        final charsneed = nchars - charsgot;
        int charsavail;
        if ((options & 0x01) != 0) {
          charsavail = _min((datalen - pos) ~/ 2, charsneed);
          // read UTF-16LE
          for (int k = 0; k < charsavail; k++) {
            final codeUnit = _u16(data, pos + k * 2);
            buf.writeCharCode(codeUnit);
          }
          pos += 2 * charsavail;
        } else {
          charsavail = _min(datalen - pos, charsneed);
          for (int k = 0; k < charsavail; k++) {
            buf.writeCharCode(data[pos + k]);
          }
          pos += charsavail;
        }
        charsgot += charsavail;
        if (charsgot >= nchars) break;
        // move to next CONTINUE
        datainx++;
        if (datainx >= datatab.length) break;
        data = datatab[datainx];
        datalen = data.length;
        options = data[0];
        pos = 1;
      }
      if (rtcount > 0) {
        for (int r = 0; r < rtcount; r++) {
          if (pos == datalen) {
            pos = 0;
            datainx++;
            if (datainx < datatab.length) {
              data = datatab[datainx];
              datalen = data.length;
            }
          }
          // skip 4 bytes
          pos += 4;
        }
      }
      pos += phosz;
      if (pos >= datalen) {
        pos = pos - datalen;
        datainx++;
        if (datainx < datatab.length) {
          data = datatab[datainx];
          datalen = data.length;
        } else {
          // last string
        }
      }
      out.add(buf.toString());
    }
  }

  // ---------- helpers ----------

  static int _u16(Uint8List d, int off) => d[off] | (d[off + 1] << 8);
  static int _u32(Uint8List d, int off) =>
      d[off] | (d[off + 1] << 8) | (d[off + 2] << 16) | (d[off + 3] << 24);
  static int _i32(Uint8List d, int off) => _u32(d, off).toSigned(32);
  static double _f64(Uint8List d, int off) {
    final bd = ByteData.sublistView(d, off, off + 8);
    return bd.getFloat64(0, Endian.little);
  }
  static int _min(int a, int b) => a < b ? a : b;
  static int _u64(Uint8List d, int off) {
    // Dart int can hold
    int lo = _u32(d, off);
    int hi = _u32(d, off + 4);
    return lo + (hi << 32);
  }
}

class _DirEntry {
  final String name;
  final int type;
  final int start;
  final int size;
  _DirEntry(this.name, this.type, this.start, this.size);
}

class _SheetInfo {
  final String name;
  final int offset;
  _SheetInfo(this.name, this.offset);
}

class _Rec {
  final int id;
  final Uint8List payload;
  _Rec(this.id, this.payload);
}
