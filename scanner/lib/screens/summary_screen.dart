import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import '../db/database_helper.dart';
import '../models/entry.dart';
import '../services/export_service.dart';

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
    final csv = ExportService.generateCsv(_entries);
    final dir = await getTemporaryDirectory();
    final name = 'cmdb_${_date.toIso8601String().substring(0, 10)}.csv';
    final file = File('${dir.path}/$name');
    await file.writeAsString(csv, encoding: utf8);
    await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], text: 'Экспорт CMDB'));
  }

  Future<void> _exportXlsx() async {
    final bytes = ExportService.generateXlsx(_entries);
    final dir = await getTemporaryDirectory();
    final name = 'cmdb_${_date.toIso8601String().substring(0, 10)}.xlsx';
    final file = File('${dir.path}/$name');
    await file.writeAsBytes(bytes);
    await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], text: 'Экспорт CMDB'));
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
            Row(
              children: [
                FilledButton.icon(
                  onPressed: _entries.isEmpty ? null : _exportCsv,
                  icon: const Icon(Icons.table_chart),
                  label: const Text('Экспорт CSV'),
                ),
                const SizedBox(width: 12),
                FilledButton.icon(
                  onPressed: _entries.isEmpty ? null : _exportXlsx,
                  icon: const Icon(Icons.grid_on),
                  label: const Text('Экспорт XLSX'),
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
