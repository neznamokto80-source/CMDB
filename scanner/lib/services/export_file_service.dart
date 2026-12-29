import 'dart:io';
import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

enum ExportFileStatus { saved, shared, cancelled, failed }

class ExportFileResult {
  final ExportFileStatus status;
  final String fileName;
  final String? location;
  final String? error;

  const ExportFileResult({
    required this.status,
    required this.fileName,
    this.location,
    this.error,
  });

  bool get isSuccess =>
      status == ExportFileStatus.saved || status == ExportFileStatus.shared;
  bool get isCancelled => status == ExportFileStatus.cancelled;
  bool get isFailed => status == ExportFileStatus.failed;

  String get userMessage {
    switch (status) {
      case ExportFileStatus.saved:
        return 'Файл сохранён: ${location ?? fileName}';
      case ExportFileStatus.shared:
        return 'Файл передан через «Поделиться»: ${location ?? fileName}';
      case ExportFileStatus.cancelled:
        return 'Сохранение отменено — файл не создан';
      case ExportFileStatus.failed:
        return 'Не удалось сохранить файл: ${error ?? 'неизвестная ошибка'}';
    }
  }
}

typedef SaveFileCallback = Future<Uri?> Function({
  required String fileName,
  required Uint8List bytes,
  required String mimeType,
  String? dialogTitle,
  String? initialDirectory,
});

typedef ShareFileCallback = Future<void> Function(String path, String text);
typedef CacheDirCallback = Future<Directory> Function();

/// Saves export files through the Android Storage Access Framework dialog
/// (the user picks the folder and file name, for example «Загрузки»).
/// If the system save dialog is not available or fails, the file is written
/// to the app cache and offered through the system share sheet.
class ExportFileService {
  static const String mimeCsv = 'text/csv';
  static const String mimeXlsx =
      'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
  static const String mimeJson = 'application/json';

  static String _two(int v) => v.toString().padLeft(2, '0');

  static String _stampDate(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}${_two(d.month)}${_two(d.day)}';

  static String _stampMinutes(DateTime d) =>
      '${_stampDate(d)}_${_two(d.hour)}${_two(d.minute)}';

  /// devices_ГГГГММДД.csv / devices_ГГГГММДД.xlsx
  static String deviceFileName(DateTime now, String extension) =>
      'devices_${_stampDate(now)}.$extension';

  /// cmdb_ГГГГ-ММ-ДД.csv / cmdb_ГГГГ-ММ-ДД.xlsx (day summary)
  static String dayFileName(DateTime day, String extension) =>
      'cmdb_${day.year.toString().padLeft(4, '0')}-${_two(day.month)}-${_two(day.day)}.$extension';

  /// cmdb_ГГГГММДД_ЧЧММ.cmdb.json
  static String cmdbFileName(DateTime now) =>
      'cmdb_${_stampMinutes(now)}.cmdb.json';

  /// Turns the saved document URI into a short readable location,
  /// for example `Download/devices_20261229.xlsx`.
  static String locationFromUri(Uri uri, String fileName) {
    if (uri.scheme == 'file' && uri.toFilePath().isNotEmpty) {
      return uri.toFilePath();
    }
    var path = uri.path;
    try {
      path = Uri.decodeComponent(path);
    } catch (_) {
      // Keep the raw path if it cannot be decoded.
    }
    final docIdx = path.indexOf('/document/');
    if (docIdx >= 0) {
      path = path.substring(docIdx + '/document/'.length);
    }
    final colon = path.indexOf(':');
    if (colon >= 0) {
      path = path.substring(colon + 1);
    }
    path = path.replaceFirst(RegExp(r'^/+'), '');
    if (path.isEmpty) return fileName;
    return path;
  }

  static Future<ExportFileResult> saveBytes({
    required String fileName,
    required Uint8List bytes,
    required String mimeType,
    String dialogTitle = 'Сохранить файл',
    SaveFileCallback? saveFile,
    ShareFileCallback? shareFile,
    CacheDirCallback? cacheDir,
  }) async {
    final save = saveFile ?? _pickAndSave;
    try {
      final uri = await save(
        fileName: fileName,
        bytes: bytes,
        mimeType: mimeType,
        dialogTitle: dialogTitle,
      );
      if (uri == null) {
        return ExportFileResult(
          status: ExportFileStatus.cancelled,
          fileName: fileName,
        );
      }
      return ExportFileResult(
        status: ExportFileStatus.saved,
        fileName: fileName,
        location: locationFromUri(uri, fileName),
      );
    } catch (e) {
      try {
        return await _shareFromCache(
          fileName: fileName,
          bytes: bytes,
          shareFile: shareFile,
          cacheDir: cacheDir,
        );
      } catch (e2) {
        return ExportFileResult(
          status: ExportFileStatus.failed,
          fileName: fileName,
          error: '$e',
        );
      }
    }
  }

  static Future<Uri?> _pickAndSave({
    required String fileName,
    required Uint8List bytes,
    required String mimeType,
    String? dialogTitle,
    String? initialDirectory,
  }) {
    return FilePicker.saveFile(
      fileName: fileName,
      bytes: bytes,
      mimeType: mimeType,
      dialogTitle: dialogTitle,
      initialDirectory: initialDirectory,
    );
  }

  static Future<ExportFileResult> _shareFromCache({
    required String fileName,
    required Uint8List bytes,
    ShareFileCallback? shareFile,
    CacheDirCallback? cacheDir,
  }) async {
    final dir = await (cacheDir ?? getTemporaryDirectory)();
    final outDir = Directory('${dir.path}/export');
    await outDir.create(recursive: true);
    final file = File('${outDir.path}/$fileName');
    await file.writeAsBytes(bytes, flush: true);
    final share = shareFile ?? _shareWithSystem;
    await share(file.path, 'Экспорт CMDB');
    return ExportFileResult(
      status: ExportFileStatus.shared,
      fileName: fileName,
      location: file.path,
    );
  }

  static Future<void> _shareWithSystem(String path, String text) async {
    await SharePlus.instance.share(
      ShareParams(files: [XFile(path)], text: text),
    );
  }
}
