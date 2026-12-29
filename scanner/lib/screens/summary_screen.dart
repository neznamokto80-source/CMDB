import 'dart:convert';
import 'dart:isolate';
import 'dart:typed_data';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import '../db/database_helper.dart';
import '../models/entry.dart';
import '../models/cmdb_exchange.dart';
import '../services/export_file_service.dart';
import '../services/export_service.dart';
import '../services/cmdb_export_service.dart';

class SummaryScreen extends StatefulWidget {
  const SummaryScreen({super.key});

  @override
  State<SummaryScreen> createState() => _SummaryScreenState();
}

class _SummaryScreenState extends State<SummaryScreen> {
  DateTime _date = DateTime.now();
  List<Entry> _entries = [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final entries = await DatabaseHelper.instance.getEntriesForDay(_date);
    if (!mounted) return;
    setState(() => _entries = entries);
  }

  Future<void> _pickDate() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: _date,
      firstDate: DateTime(2020),
      lastDate: DateTime(2100),
    );
    if (picked != null) {
      setState(() => _date = picked);
      _load();
    }
  }

  int get _filled => _entries.where((e) => e.isComplete).length;

  void _snack(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message), duration: const Duration(seconds: 5)),
    );
  }

  Future<T> _runWithProgress<T>(String message, Future<T> Function() task) async {
    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (_) => AlertDialog(
        content: Row(
          children: [
            const CircularProgressIndicator(),
            const SizedBox(width: 16),
            Expanded(child: Text(message)),
          ],
        ),
      ),
    );
    try {
      return await task();
    } finally {
      if (mounted) Navigator.of(context, rootNavigator: true).pop();
    }
  }

  Future<void> _exportCsv() async {
    final entries = _entries;
    if (entries.isEmpty) {
      _snack('Нет записей для экспорта');
      return;
    }
    try {
      final csv = await _runWithProgress(
        'Формирование файла…',
        () => Isolate.run(() => ExportService.generateCsv(entries)),
      );
      final result = await ExportFileService.saveBytes(
        fileName: ExportFileService.dayFileName(_date, 'csv'),
        bytes: Uint8List.fromList(utf8.encode(csv)),
        mimeType: ExportFileService.mimeCsv,
        dialogTitle: 'Сохранить CSV',
      );
      _snack(result.userMessage);
    } catch (e) {
      _snack('Не удалось экспортировать CSV: $e');
    }
  }

  Future<void> _exportXlsx() async {
    final entries = _entries;
    if (entries.isEmpty) {
      _snack('Нет записей для экспорта');
      return;
    }
    try {
      final raw = await _runWithProgress(
        'Формирование файла…',
        () => Isolate.run(() => ExportService.generateXlsx(entries)),
      );
      final result = await ExportFileService.saveBytes(
        fileName: ExportFileService.dayFileName(_date, 'xlsx'),
        bytes: Uint8List.fromList(raw),
        mimeType: ExportFileService.mimeXlsx,
        dialogTitle: 'Сохранить XLSX',
      );
      _snack(result.userMessage);
    } catch (e) {
      _snack('Не удалось экспортировать XLSX: $e');
    }
  }

  Future<void> _importCmdb() async {
    final files = await FilePicker.pickFiles(type: FileType.any);
    if (files.isEmpty) return;
    final pf = files.first;
    String text;
    try {
      final bytes = await pf.readAsBytes();
      text = utf8.decode(bytes);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось прочитать файл: $e')),
      );
      return;
    }
    try {
      final parsed = CmdbExchangeFile.parse(text);
      await DatabaseHelper.instance.replaceCmdbBase(parsed.dictionaries, parsed.devices);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Загружено из CMDB: ${parsed.devices.length} записей')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Ошибка разбора файла: $e')),
      );
    }
  }

  Future<void> _exportCmdb() async {
    final toExport = _entries.where((e) => !e.exported).toList();
    if (toExport.isEmpty) {
      _snack('Нет новых или изменённых записей для выгрузки');
      return;
    }
    final now = DateTime.now();
    try {
      final json = await _runWithProgress(
        'Формирование файла…',
        () => Isolate.run(() => CmdbExportService.buildExportJson(toExport, now)),
      );
      final result = await ExportFileService.saveBytes(
        fileName: ExportFileService.cmdbFileName(now),
        bytes: Uint8List.fromList(utf8.encode(json)),
        mimeType: ExportFileService.mimeJson,
        dialogTitle: 'Сохранить выгрузку для CMDB',
      );
      _snack(result.userMessage);
      if (result.isSuccess) {
        await DatabaseHelper.instance.markEntriesExported(
          toExport.where((e) => e.id != null).map((e) => e.id!).toList(),
        );
        if (!mounted) return;
        _load();
      }
    } catch (e) {
      _snack('Не удалось выгрузить для CMDB: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Итог за день')),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Text(
                  'Дата: ${_date.day.toString().padLeft(2, '0')}.${_date.month.toString().padLeft(2, '0')}.${_date.year}',
                  style: const TextStyle(fontSize: 18),
                ),
                const SizedBox(width: 12),
                FilledButton(onPressed: _pickDate, child: const Text('Выбрать')),
              ],
            ),
            const SizedBox(height: 12),
            Text('Всего: ${_entries.length}   Заполнено: $_filled', style: const TextStyle(fontSize: 18)),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                FilledButton.icon(
                  onPressed: _entries.isEmpty ? null : _exportCsv,
                  icon: const Icon(Icons.table_chart),
                  label: const Text('Экспорт CSV'),
                ),
                FilledButton.icon(
                  onPressed: _entries.isEmpty ? null : _exportXlsx,
                  icon: const Icon(Icons.grid_on),
                  label: const Text('Экспорт XLSX'),
                ),
                FilledButton.icon(
                  onPressed: _importCmdb,
                  icon: const Icon(Icons.download),
                  label: const Text('Загрузить из CMDB'),
                ),
                FilledButton.icon(
                  onPressed: _exportCmdb,
                  icon: const Icon(Icons.upload),
                  label: const Text('Выгрузить для CMDB'),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Expanded(
              child: ListView.builder(
                itemCount: _entries.length,
                itemBuilder: (ctx, i) {
                  final e = _entries[i];
                  return ListTile(
                    title: Text(e.scannedCode),
                    subtitle: Text([e.responsible, e.room].where((s) => s.isNotEmpty).join(' • ')),
                    trailing: e.isComplete
                        ? const Icon(Icons.check, color: Colors.green)
                        : const Icon(Icons.warning_amber, color: Colors.orange),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}
