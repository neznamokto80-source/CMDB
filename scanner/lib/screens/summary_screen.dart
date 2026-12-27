import 'dart:convert';
import 'dart:io';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import '../db/database_helper.dart';
import '../models/entry.dart';
import '../models/cmdb_exchange.dart';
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

  Future<void> _exportCsv() async {
    try {
      final csv = ExportService.generateCsv(_entries);
      final dir = await getTemporaryDirectory();
      await dir.create(recursive: true);
      final name = 'cmdb_${_date.toIso8601String().substring(0, 10)}.csv';
      final file = File('${dir.path}/$name');
      await file.writeAsString(csv, encoding: utf8, flush: true);
      await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], text: 'Экспорт CMDB'));
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось экспортировать CSV: $e')),
      );
    }
  }

  Future<void> _exportXlsx() async {
    try {
      final bytes = ExportService.generateXlsx(_entries);
      final dir = await getTemporaryDirectory();
      await dir.create(recursive: true);
      final name = 'cmdb_${_date.toIso8601String().substring(0, 10)}.xlsx';
      final file = File('${dir.path}/$name');
      await file.writeAsBytes(bytes, flush: true);
      await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], text: 'Экспорт CMDB'));
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось экспортировать XLSX: $e')),
      );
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
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Нет новых или изменённых записей для выгрузки')),
      );
      return;
    }
    try {
      final now = DateTime.now();
      final json = CmdbExportService.buildExportJson(toExport, now);
      // Пишем во временную папку приложения: она всегда доступна для записи
      // на Android (scoped storage), в отличие от папки «Загрузки».
      final dir = await getTemporaryDirectory();
      await dir.create(recursive: true);
      final name =
          'cmdb_${now.year.toString().padLeft(4, '0')}${now.month.toString().padLeft(2, '0')}${now.day.toString().padLeft(2, '0')}_${now.hour.toString().padLeft(2, '0')}${now.minute.toString().padLeft(2, '0')}.cmdb.json';
      final file = File('${dir.path}/$name');
      await file.writeAsString(json, encoding: utf8, flush: true);
      await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], text: 'Выгрузка для CMDB'));
      await DatabaseHelper.instance.markEntriesExported(toExport.where((e) => e.id != null).map((e) => e.id!).toList());
      if (!mounted) return;
      _load();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось выгрузить для CMDB: $e')),
      );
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
