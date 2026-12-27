import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import '../db/database_helper.dart';
import '../models/device.dart';
import '../models/cmdb_exchange.dart';
import '../services/device_cmdb_mapper.dart';
import '../services/device_import_service.dart';
import '../services/device_export_service.dart';
import '../services/device_xlsx_import_service.dart';
import '../services/export_service.dart';
import 'device_scan_screen.dart';
import 'device_detail_screen.dart';

class TechScreen extends StatefulWidget {
  const TechScreen({super.key});

  @override
  State<TechScreen> createState() => _TechScreenState();
}

class _TechScreenState extends State<TechScreen> {
  List<Device> _devices = [];
  String _query = '';
  String _type = 'ALL';
  final TextEditingController _searchCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final list = await DatabaseHelper.instance.getDevices(query: _query, type: _type);
    if (!mounted) return;
    setState(() => _devices = list);
  }

  Future<void> _scan() async {
    final code = await Navigator.push<String?>(
      context,
      MaterialPageRoute(builder: (_) => const DeviceScanScreen()),
    );
    if (code == null || code.trim().isEmpty) return;
    final found = await DatabaseHelper.instance.findDeviceBySerialOrInventoryOrMac(code.trim());
    if (!mounted) return;
    if (found != null) {
      await Navigator.push(
        context,
        MaterialPageRoute(builder: (_) => DeviceDetailScreen(device: found)),
      );
    } else {
      final create = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Устройство не найдено'),
          content: Text('Создать новое устройство с номером $code?'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Отмена')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Создать')),
          ],
        ),
      );
      if (create == true && mounted) {
        await Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => DeviceDetailScreen(initialSerial: code.trim())),
        );
      }
    }
    _load();
  }

  Future<void> _add() async {
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const DeviceDetailScreen()),
    );
    _load();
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
      final existing = await DatabaseHelper.instance.getDevices();
      final incoming = parsed.devices.map(DeviceCmdbMapper.fromCmdbDevice).toList();
      final merged = DeviceImportService.mergeDevices(existing, incoming);
      for (final d in merged) {
        if (d.id == null) {
          await DatabaseHelper.instance.insertDevice(d);
        } else {
          final cur = await DatabaseHelper.instance.getDevice(d.id!);
          if (cur != null) {
            await DatabaseHelper.instance.updateDevice(d);
          } else {
            await DatabaseHelper.instance.insertDevice(d.copyWith(id: null));
          }
        }
      }
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Загружено из CMDB: ${parsed.devices.length} записей')),
      );
      _load();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Ошибка разбора файла: $e')),
      );
    }
  }

  Future<void> _importXlsx() async {
    List<PlatformFile> picked;
    try {
      picked = await FilePicker.pickFiles(type: FileType.any);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось открыть выбор файла: $e')),
      );
      return;
    }
    if (picked.isEmpty) return;
    final pf = picked.first;
    final name = pf.name.toLowerCase();
    if (name.endsWith('.xls') || name.endsWith('.xlsb') || name.endsWith('.xlsm')) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Формат .xls не поддерживается. Откройте файл в Excel и сохраните как .xlsx, затем повторите.')),
      );
      return;
    }
    if (!name.endsWith('.xlsx')) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Выберите файл Excel (.xlsx)')),
      );
      return;
    }
    Uint8List bytes;
    try {
      bytes = await pf.readAsBytes();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось прочитать файл: $e')),
      );
      return;
    }

    if (bytes.length < 4 || bytes[0] != 0x50 || bytes[1] != 0x4B) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Это не файл .xlsx (старый формат .xls или другой файл). Откройте его в Excel и сохраните как .xlsx.')),
      );
      return;
    }

    XlsxHeaderInfo info;
    try {
      info = DeviceXlsxImportService.inspect(bytes);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Ошибка разбора Excel: $e')),
      );
      return;
    }

    XlsxImportData data;
    try {
      data = DeviceXlsxImportService.parseBytes(bytes);
    } catch (e) {
      if (!mounted) return;
      final mapping = await _showXlsxColumnMapping(info.headers, info.autoMapping);
      if (mapping == null || !mounted) return;
      try {
        data = DeviceXlsxImportService.parseBytes(bytes, columnMap: mapping);
      } catch (e2) {
        if (!mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Ошибка разбора Excel: $e2')),
        );
        return;
      }
    }
    if (!mounted) return;

    final existing = await DatabaseHelper.instance.getDevices();
    int added = 0;
    int updated = 0;
    for (final inc in data.devices) {
      final match = existing.any((d) {
        final serialMatch = inc.serialNumber.trim().isNotEmpty &&
            d.serialNumber.trim() == inc.serialNumber.trim();
        final invMatch = inc.inventoryNumber.trim().isNotEmpty &&
            d.inventoryNumber.trim() == inc.inventoryNumber.trim();
        return serialMatch || invMatch;
      });
      if (match) {
        updated++;
      } else {
        added++;
      }
    }

    if (!mounted) return;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Импорт из Excel'),
        content: Text(
          'Найдено записей: ${data.devices.length}\n'
          'Добавится: $added\n'
          'Обновится: $updated\n'
          'Пропущено строк: ${data.skippedRows}\n\n'
          'Загрузить эти устройства в «Технику»?',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Загрузить')),
        ],
      ),
    );
    if (ok != true || !mounted) return;

    try {
      final merged = DeviceImportService.mergeDevices(existing, data.devices);
      for (final d in merged) {
        if (d.id == null) {
          await DatabaseHelper.instance.insertDevice(d);
        } else {
          final cur = await DatabaseHelper.instance.getDevice(d.id!);
          if (cur != null) {
            await DatabaseHelper.instance.updateDevice(d);
          } else {
            await DatabaseHelper.instance.insertDevice(d.copyWith(id: null));
          }
        }
      }
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Загружено из Excel: добавлено $added, обновлено $updated, пропущено ${data.skippedRows}',
          ),
        ),
      );
      _load();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось загрузить из Excel: $e')),
      );
    }
  }

  Future<Map<String, int>?> _showXlsxColumnMapping(
    List<String> headers,
    Map<String, int> autoMapping,
  ) async {
    final selected = <String, int?>{};
    for (final f in DeviceXlsxImportService.fields) {
      selected[f] = autoMapping[f];
    }
    return showDialog<Map<String, int>>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setState) => AlertDialog(
          title: const Text('Сопоставление колонок Excel'),
          content: SizedBox(
            width: double.maxFinite,
            child: SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Text('Заголовки файла:'),
                  const SizedBox(height: 4),
                  for (int i = 0; i < headers.length; i++)
                    Text('${i + 1}. ${headers[i].isEmpty ? '(пусто)' : headers[i]}'),
                  const Divider(),
                  for (final f in DeviceXlsxImportService.fields)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: DropdownButtonFormField<int?>(
                        value: selected[f],
                        decoration: InputDecoration(
                          labelText: DeviceXlsxImportService.fieldLabels[f],
                          border: const OutlineInputBorder(),
                        ),
                        items: [
                          const DropdownMenuItem<int?>(value: null, child: Text('— не использовать —')),
                          for (int i = 0; i < headers.length; i++)
                            DropdownMenuItem<int?>(
                              value: i,
                              child: Text('${i + 1}. ${headers[i].isEmpty ? '(пусто)' : headers[i]}'),
                            ),
                        ],
                        onChanged: (v) => setState(() => selected[f] = v),
                      ),
                    ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Отмена'),
            ),
            FilledButton(
              onPressed: () {
                if (selected['serialNumber'] == null && selected['inventoryNumber'] == null) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(content: Text('Выберите колонку серийного или инвентарного номера')),
                  );
                  return;
                }
                final map = <String, int>{};
                selected.forEach((k, v) {
                  if (v != null) map[k] = v;
                });
                Navigator.pop(ctx, map);
              },
              child: const Text('Загрузить'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _exportCmdb() async {
    final devices = await DatabaseHelper.instance.getDevices();
    if (devices.isEmpty) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Нет устройств для выгрузки')));
      return;
    }
    try {
      final now = DateTime.now();
      final json = DeviceExportService.buildExportJson(devices, now);
      // Пишем во временную папку приложения: она всегда доступна для записи
      // на Android (scoped storage), в отличие от папки «Загрузки».
      final dir = await getTemporaryDirectory();
      await dir.create(recursive: true);
      final name =
          'cmdb_${now.year.toString().padLeft(4, '0')}${now.month.toString().padLeft(2, '0')}${now.day.toString().padLeft(2, '0')}_${now.hour.toString().padLeft(2, '0')}${now.minute.toString().padLeft(2, '0')}.cmdb.json';
      final file = File('${dir.path}/$name');
      await file.writeAsString(json, encoding: utf8, flush: true);
      await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], text: 'Выгрузка для CMDB'));
      await DatabaseHelper.instance.markDevicesExported(devices.where((d) => d.id != null).map((d) => d.id!).toList());
      if (!mounted) return;
      _load();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось выгрузить для CMDB: $e')),
      );
    }
  }

  Future<void> _exportCsv() async {
    final devices = await DatabaseHelper.instance.getDevices();
    if (devices.isEmpty) return;
    try {
      final csv = ExportService.generateCsvDevices(devices);
      final dir = await getTemporaryDirectory();
      await dir.create(recursive: true);
      final now = DateTime.now();
      final name = 'devices_${now.year}${now.month}${now.day}.csv';
      final file = File('${dir.path}/$name');
      await file.writeAsString(csv, encoding: utf8, flush: true);
      await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], text: 'Экспорт устройств'));
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось экспортировать CSV: $e')),
      );
    }
  }

  Future<void> _exportXlsx() async {
    final devices = await DatabaseHelper.instance.getDevices();
    if (devices.isEmpty) return;
    try {
      final bytes = ExportService.generateXlsxDevices(devices);
      final dir = await getTemporaryDirectory();
      await dir.create(recursive: true);
      final now = DateTime.now();
      final name = 'devices_${now.year}${now.month}${now.day}.xlsx';
      final file = File('${dir.path}/$name');
      await file.writeAsBytes(bytes, flush: true);
      await SharePlus.instance.share(ShareParams(files: [XFile(file.path)], text: 'Экспорт устройств'));
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось экспортировать XLSX: $e')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Техника'),
        actions: [
          IconButton(icon: const Icon(Icons.qr_code_scanner), onPressed: _scan, tooltip: 'Сканировать'),
          IconButton(icon: const Icon(Icons.add), onPressed: _add, tooltip: 'Добавить'),
          PopupMenuButton<String>(
            onSelected: (v) {
              if (v == 'import') _importCmdb();
              if (v == 'import_xlsx') _importXlsx();
              if (v == 'export_cmdb') _exportCmdb();
              if (v == 'export_csv') _exportCsv();
              if (v == 'export_xlsx') _exportXlsx();
            },
            itemBuilder: (ctx) => const [
              PopupMenuItem(value: 'import', child: Text('Загрузить из CMDB')),
              PopupMenuItem(value: 'import_xlsx', child: Text('Загрузить из Excel')),
              PopupMenuItem(value: 'export_cmdb', child: Text('Выгрузить для CMDB')),
              PopupMenuItem(value: 'export_csv', child: Text('Экспорт CSV')),
              PopupMenuItem(value: 'export_xlsx', child: Text('Экспорт XLSX')),
            ],
          ),
        ],
      ),
      body: Column(
        children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
            child: Row(
              children: [
                for (final t in const ['ALL', 'PC', 'LT', 'MON', 'PH', 'PRN'])
                  Padding(
                    padding: const EdgeInsets.only(right: 6),
                    child: ChoiceChip(
                      label: Text(_typeLabel(t)),
                      selected: _type == t,
                      onSelected: (_) {
                        setState(() => _type = t);
                        _load();
                      },
                    ),
                  ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(8),
            child: TextField(
              controller: _searchCtrl,
              decoration: const InputDecoration(
                labelText: 'Поиск',
                prefixIcon: Icon(Icons.search),
                border: OutlineInputBorder(),
              ),
              onChanged: (v) {
                _query = v;
                _load();
              },
            ),
          ),
          Expanded(
            child: _devices.isEmpty
                ? const Center(child: Text('Нет устройств'))
                : ListView.builder(
                    itemCount: _devices.length,
                    itemBuilder: (ctx, i) {
                      final d = _devices[i];
                      return ListTile(
                        title: Text(d.model.isNotEmpty ? d.model : (d.serialNumber.isNotEmpty ? d.serialNumber : 'Устройство')),
                        subtitle: Text(
                          [d.inventoryNumber, d.serialNumber, d.responsible, d.room, d.hostname, d.ip]
                              .where((s) => s.trim().isNotEmpty)
                              .join(' • '),
                        ),
                        leading: CircleAvatar(child: Text(d.type)),
                        onTap: () async {
                          await Navigator.push(
                            context,
                            MaterialPageRoute(builder: (_) => DeviceDetailScreen(device: d)),
                          );
                          _load();
                        },
                      );
                    },
                  ),
          ),
        ],
      ),
    );
  }

  String _typeLabel(String t) {
    switch (t) {
      case 'ALL':
        return 'Все';
      case 'PC':
        return 'ПК';
      case 'LT':
        return 'Ноутбук';
      case 'MON':
        return 'Монитор';
      case 'PH':
        return 'Телефон';
      case 'PRN':
        return 'Принтер';
      default:
        return t;
    }
  }
}