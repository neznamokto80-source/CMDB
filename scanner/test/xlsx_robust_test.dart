import 'dart:convert';
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/services/device_xlsx_import_service.dart';
import 'package:cmdb_scanner/services/xlsx_reader.dart';

String _esc(String s) => s
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');

Uint8List _zip(Map<String, String> parts) {
  final archive = Archive();
  parts.forEach((name, text) {
    final bytes = utf8.encode(text);
    archive.addFile(ArchiveFile(name, bytes.length, bytes));
  });
  return Uint8List.fromList(ZipEncoder().encode(archive)!);
}

String _expectedDate(int serial, {bool time = false}) {
  final d = DateTime.utc(1899, 12, 30).add(Duration(days: serial));
  String two(int v) => v.toString().padLeft(2, '0');
  final date =
      '${d.year.toString().padLeft(4, '0')}-${two(d.month)}-${two(d.day)}';
  return time ? '$date 12:00:00' : date;
}

Uint8List _buildTrickyXlsx() {
  // Shared strings: BOM, NBSP, rich text, phonetic run.
  final shared = <String>[
    '<si><t>№</t></si>',
    '<si><t>\uFEFF Код </t></si>',
    '<si><t>Серийный\u00A0номер</t></si>',
    '<si><t>Описание (пользователь)</t></si>',
    '<si><t>Примечание</t><rPh sb="0" eb="1"><t>Примечание</t></rPh></si>',
    '<si><t>Латинское имя</t></si>',
    '<si><r><rPr><b/></rPr><t>ФИО </t></r><r><t>(полное)</t></r></si>',
    '<si><t>Логин</t></si>',
    '<si><t>Email</t></si>',
    '<si><t>Пометка сопоставления</t></si>',
    '<si><t>Примечание 1</t></si>',
    '<si><t>Иванов Иван</t></si>',
    '<si><t>Сидоров Сидор</t></si>',
    '<si><t>Петров Пётр</t></si>',
    '<si><r><t>Рич </t></r><r><t>Текст</t></r></si>',
    '<si><t>SN-0009</t></si>',
    '<si><t>Примечание 9</t></si>',
    '<si><t>Кэш Кэш</t></si>',
  ];
  final sharedStringsXml =
      '\uFEFF<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
      'count="${shared.length}" uniqueCount="${shared.length}">'
      '${shared.join()}</sst>';

  String sharedCell(String ref, int idx) =>
      '<c r="$ref" t="s"><v>$idx</v></c>';

  final rows = <String>[];
  // Title row: merged A1:C1.
  rows.add('<row r="1"><c r="A1" t="inlineStr"><is><t>'
      'Выгрузка учётной системы</t></is></c></row>');

  // Header row 2: BOM, NBSP, rich text, extra spaces.
  rows.add('<row r="2">'
      '${sharedCell('A2', 0)}'
      '${sharedCell('B2', 1)}'
      '${sharedCell('C2', 2)}'
      '${sharedCell('D2', 3)}'
      '${sharedCell('E2', 4)}'
      '${sharedCell('F2', 5)}'
      '${sharedCell('G2', 6)}'
      '${sharedCell('H2', 7)}'
      '${sharedCell('I2', 8)}'
      '${sharedCell('J2', 9)}'
      '</row>');

  // Row 3: numeric serial, shared strings.
  rows.add('<row r="3">'
      '<c r="A3"><v>1</v></c>'
      '<c r="B3" t="inlineStr"><is><t>CODE-3</t></is></c>'
      '<c r="C3"><v>12345</v></c>'
      '${sharedCell('E3', 10)}'
      '${sharedCell('G3', 11)}'
      '</row>');

  // Row 4: date cell (built-in date format 14), empty cell in E.
  rows.add('<row r="4">'
      '<c r="A4"><v>2</v></c>'
      '<c r="C4" s="1"><v>46000</v></c>'
      '<c r="E4"/>'
      '${sharedCell('G4', 12)}'
      '</row>');

  // Row 5: date-time (custom format 164), merged G5:H5 with no H5 cell.
  rows.add('<row r="5">'
      '<c r="A5"><v>3</v></c>'
      '<c r="C5" s="2"><v>45000.5</v></c>'
      '${sharedCell('G5', 13)}'
      '</row>');

  // Row 6: boolean serial.
  rows.add('<row r="6">'
      '<c r="C6" t="b"><v>1</v></c>'
      '${sharedCell('G6', 12)}'
      '</row>');

  // Row 7: formula without cached value, inline comment with extra spaces.
  rows.add('<row r="7">'
      '<c r="B7" t="inlineStr"><is><t>CODE-7</t></is></c>'
      '<c r="C7"><f>CONCAT(&quot;SN-&quot;,B7)</f></c>'
      '<c r="E7" t="inlineStr"><is><t>  Комментарий 7  </t></is></c>'
      '</row>');

  // Row 8: inline string with spaces, rich text shared string.
  rows.add('<row r="8">'
      '<c r="C8" t="inlineStr"><is><t> SN-INLINE-8 </t></is></c>'
      '${sharedCell('G8', 14)}'
      '</row>');

  // Row 9: broken shared string index in an unmapped column (Email).
  rows.add('<row r="9">'
      '${sharedCell('C9', 15)}'
      '${sharedCell('E9', 16)}'
      '<c r="I9" t="s"><v>99999</v></c>'
      '</row>');

  // Row 10: completely empty row.
  rows.add('<row r="10"/>');

  // Row 11: cells without r attributes (sequential columns).
  rows.add('<row r="11">'
      '<c t="inlineStr"><is><t>11</t></is></c>'
      '<c t="inlineStr"><is><t>CODE-11</t></is></c>'
      '<c t="inlineStr"><is><t>SN-SEQ-11</t></is></c>'
      '<c t="inlineStr"><is><t>Описание 11</t></is></c>'
      '</row>');

  // Row 12: formula with cached string result.
  rows.add('<row r="12">'
      '<c r="C12" t="str"><f>B12</f><v>SN-CACHED-12</v></c>'
      '${sharedCell('G12', 17)}'
      '</row>');

  // Row 13: only a comment in a mapped column.
  rows.add('<row r="13">'
      '<c r="E13" t="inlineStr"><is><t>Только примечание</t></is></c>'
      '</row>');

  // Filler rows to reach 220 data rows (rows 14..222). Every 30th row is empty.
  for (var r = 14; r <= 222; r++) {
    if (r % 30 == 0) {
      rows.add('<row r="$r"/>');
      continue;
    }
    final comment = r % 5 == 0
        ? ''
        : '<c r="E$r" t="inlineStr"><is><t>${_esc('Примечание $r')}</t></is></c>';
    rows.add('<row r="$r">'
        '<c r="A$r"><v>$r</v></c>'
        '<c r="C$r" t="inlineStr"><is><t>SN-$r</t></is></c>'
        '$comment'
        '<c r="G$r" t="inlineStr"><is><t>${_esc('Сотрудник $r')}</t></is></c>'
        '</row>');
  }

  final sheetXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
      '<sheetData>${rows.join()}</sheetData>'
      '<mergeCells count="2">'
      '<mergeCell ref="A1:C1"/>'
      '<mergeCell ref="G5:H5"/>'
      '</mergeCells>'
      '</worksheet>';

  final workbookXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
      '<sheets>'
      '<sheet name="Выгрузка 1С (учёт)" sheetId="1" r:id="rId1"/>'
      '<sheet name="Диаграмма" sheetId="2" r:id="rId9"/>'
      '</sheets>'
      '</workbook>';

  // Absolute targets and a chart sheet with no worksheet file: the old
  // excel-package decoder crashed with "Null check operator used on a null value".
  final relsXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
      '<Relationship Id="rId1" '
      'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
      'Target="/xl/worksheets/sheet1.xml"/>'
      '<Relationship Id="rId2" '
      'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
      'Target="sharedStrings.xml"/>'
      '<Relationship Id="rId3" '
      'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
      'Target="styles.xml"/>'
      '<Relationship Id="rId9" '
      'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chartsheet" '
      'Target="chartsheets/sheet1.xml"/>'
      '</Relationships>';

  final stylesXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
      '<numFmts count="1">'
      '<numFmt numFmtId="164" formatCode="dd.mm.yyyy"/>'
      '</numFmts>'
      '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
      '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
      '<borders count="1"><border/></borders>'
      '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
      '<cellXfs count="3">'
      '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
      '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
      '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
      '</cellXfs>'
      '</styleSheet>';

  final contentTypes = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/>'
      '</Types>';

  final rootRels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
      '<Relationship Id="rId1" '
      'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
      'Target="/xl/workbook.xml"/>'
      '</Relationships>';

  return _zip({
    '[Content_Types].xml': contentTypes,
    '_rels/.rels': rootRels,
    'xl/workbook.xml': workbookXml,
    'xl/_rels/workbook.xml.rels': relsXml,
    'xl/sharedStrings.xml': sharedStringsXml,
    'xl/styles.xml': stylesXml,
    'xl/worksheets/sheet1.xml': sheetXml,
  });
}

Uint8List _minimalInlineXlsx() {
  final workbook = '<?xml version="1.0" encoding="UTF-8"?>'
      '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
      '<sheets><sheet name="Отчёт 2026 (1С)" sheetId="1" r:id="rId1"/></sheets>'
      '</workbook>';
  // No workbook rels: the reader falls back to xl/worksheets/sheet1.xml.
  // No sharedStrings and no styles files.
  final sheet = '<?xml version="1.0" encoding="UTF-8"?>'
      '<x:worksheet xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
      '<x:sheetData>'
      '<x:row r="1">'
      '<x:c t="inlineStr"><x:is><x:t>Модель</x:t></x:is></x:c>'
      '<x:c t="inlineStr"><x:is><x:t>Серийный номер</x:t></x:is></x:c>'
      '</x:row>'
      '<x:row r="2">'
      '<x:c t="inlineStr"><x:is><x:t>Dell</x:t></x:is></x:c>'
      '<x:c t="inlineStr"><x:is><x:t>SN-MIN-1</x:t></x:is></x:c>'
      '</x:row>'
      '<x:row r="4">'
      '<x:c t="inlineStr"><x:is><x:t>HP</x:t></x:is></x:c>'
      '<x:c t="inlineStr"><x:is><x:t>SN-MIN-2</x:t></x:is></x:c>'
      '</x:row>'
      '</x:sheetData>'
      '</x:worksheet>';
  return _zip({
    'xl/workbook.xml': workbook,
    'xl/worksheets/sheet1.xml': sheet,
  });
}

void main() {
  test('parses export-like xlsx with empty cells, merges and mixed types',
      () {
    final bytes = _buildTrickyXlsx();
    final info = DeviceXlsxImportService.inspect(bytes);
    expect(info.headerRowIndex, 1);
    expect(info.headers[1], 'Код');
    expect(info.headers[2], 'Серийный номер');
    expect(info.headers[6], 'ФИО (полное)');
    expect(info.autoMapping['serialNumber'], 2);
    expect(info.autoMapping['comment'], 4);
    expect(info.autoMapping['responsible'], 6);

    final parsed = DeviceXlsxImportService.parseBytes(bytes);
    // 10 non-empty rows in 3..13 (row 10 is empty) + rows 14..222 minus 7 empty rows.
    expect(parsed.devices, hasLength(10 + (222 - 14 + 1) - 7));

    final bySerial = <String, List<String>>{};
    for (final d in parsed.devices) {
      bySerial[d.serialNumber] = [d.responsible, d.comment];
    }

    // Numeric cell and shared strings.
    expect(bySerial['12345'], ['Иванов Иван', 'Примечание 1']);

    // Date cells become text.
    final dateSerial = _expectedDate(46000);
    expect(bySerial[dateSerial], ['Сидоров Сидор', '']);
    final dateTimeSerial = _expectedDate(45000, time: true);
    // Merged cell G5:H5 fills the responsible field.
    expect(bySerial[dateTimeSerial], ['Петров Пётр', '']);

    // Boolean, formula without cache, formula with cache, inline string.
    expect(bySerial['true'], ['Сидоров Сидор', '']);
    expect(bySerial['=CONCAT("SN-",B7)'], ['', 'Комментарий 7']);
    expect(parsed.devices.any((d) => d.comment == 'Комментарий 7'), isTrue);
    expect(bySerial['SN-INLINE-8'], ['Рич Текст', '']);
    expect(bySerial['SN-CACHED-12'], ['Кэш Кэш', '']);
    expect(bySerial['SN-0009'], ['', 'Примечание 9']);
    // Row with cells without r attributes.
    expect(parsed.devices.any((d) => d.serialNumber == 'SN-SEQ-11'), isTrue);
    // Row with only a comment.
    expect(parsed.devices.any((d) => d.comment == 'Только примечание'), isTrue);
    // Filler row with trimmed inline values.
    expect(bySerial['SN-100'], ['Сотрудник 100', '']);
    // Empty rows are skipped.
    expect(parsed.devices.where((d) => d.serialNumber.isEmpty), hasLength(1));
  });

  test('reads inline strings without rels, styles and sharedStrings', () {
    final parsed = DeviceXlsxImportService.parseBytes(_minimalInlineXlsx());
    expect(parsed.devices, hasLength(2));
    expect(parsed.devices.first.serialNumber, 'SN-MIN-1');
    expect(parsed.devices.first.model, 'Dell');
    expect(parsed.devices[1].serialNumber, 'SN-MIN-2');
  });

  test('broken workbook XML gives a clear Russian error, not a null crash', () {
    final bytes = _zip({
      'xl/workbook.xml': '<workbook><sheets><sheet name="X"',
      'xl/_rels/workbook.xml.rels': '',
    });
    Object? caught;
    try {
      DeviceXlsxImportService.parseBytes(bytes);
    } catch (e) {
      caught = e;
    }
    expect(caught, isA<FormatException>());
    final message = DeviceXlsxImportService.describeError(caught!);
    expect(message, isNotEmpty);
    expect(message.toLowerCase(), isNot(contains('null check')));
    expect(message.toLowerCase(), isNot(contains('formatexception')));
  });

  test('describeError hides raw Dart errors behind clear reasons', () {
    expect(
      DeviceXlsxImportService.describeError(
        const FormatException(
          'Не удалось прочитать Excel-файл: Null check operator used on a null value',
        ),
      ),
      contains('пустые или повреждённые ячейки'),
    );
    expect(
      DeviceXlsxImportService.describeError(StateError('Out of Memory')),
      contains('слишком большой'),
    );
    expect(
      DeviceXlsxImportService.describeError(
        const FormatException('В книге Excel нет читаемых листов'),
      ),
      'В книге Excel нет читаемых листов',
    );
  });

  test('cleanText strips BOM, NBSP and zero-width spaces', () {
    expect(XlsxReader.cleanText('\uFEFF Код\u00A0'), ' Код ');
    expect(XlsxReader.cleanText('a\u200Bb'), 'ab');
  });
}
